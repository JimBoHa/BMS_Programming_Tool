"""Owned confirmed-service dispatch for the pinned BACpypes3 application.

Application.request creates an independent dispatch task. Cancelling its returned
future does not stop that task or retire the native ClientSSM. Keep dispatch in
the caller's task and track the exact peer/invoke ID through every exit path.
"""

import asyncio
import math

from bacpypes3.apdu import AtomicWriteFileRequest, ConfirmedRequestPDU, ReinitializeDeviceRequest
from bacpypes3.appservice import COMPLETED, ClientSSM
from bacpypes3.basetypes import Segmentation
from bacpypes3.comm import ApplicationServiceElement

from .read_phase_trace import handoff, observe


class _OwnedResponseFuture(asyncio.Future):
    """Preserve the first outcome while native completion cleanup is queued.

    The pinned Application.confirmation does not check whether this registered
    future was cancelled/completed before its scheduled done callback runs.
    Only our owned exchanges use these idempotent completion setters.
    """

    def set_result(self, result):
        if not self.done():
            super().set_result(result)

    def set_exception(self, exception):
        if not self.done():
            super().set_exception(exception)


def validate_block_reply_timeout(value):
    if type(value) not in (int, float) or not 0 < value <= 15:
        raise ValueError("The File 3 block reply window must be positive and at most 15 seconds.")


def validate_restore_reply_timeout(value):
    if type(value) not in (int, float) or not 0 < value <= 15:
        raise ValueError("The restore reply window must be positive and at most 15 seconds.")


async def confirmed_exchange(
    app,
    request,
    *,
    single_attempt=False,
    before_send=None,
    response_timeout=None,
    observer=None,
    block_reply_timeout=None,
    restore_reply_timeout=None,
):
    # This opt-in budget measures the reply interval, not synchronous durable
    # preparation. Its caller must retain a finite overall operation deadline.
    if restore_reply_timeout is not None:
        validate_restore_reply_timeout(restore_reply_timeout)
        if (
            response_timeout is not None
            or block_reply_timeout is not None
            or not single_attempt
            or not callable(before_send)
            or not isinstance(request, ReinitializeDeviceRequest)
            or str(request.reinitializedStateOfDevice) not in ("start-restore", "end-restore")
        ):
            raise ValueError("A restore reply window requires a single guarded restore boundary.")
        response_timeout = restore_reply_timeout
    if block_reply_timeout is not None:
        validate_block_reply_timeout(block_reply_timeout)
        if (
            response_timeout is not None
            or not single_attempt
            or not callable(before_send)
            or not isinstance(request, AtomicWriteFileRequest)
            or str(request.fileIdentifier) != "file,3"
            or request.accessMethod is None
            or request.accessMethod.streamAccess is None
        ):
            raise ValueError("A block reply window requires one reviewed File 3 stream write.")
        response_timeout = block_reply_timeout
    if response_timeout is not None:
        if not single_attempt or type(response_timeout) not in (int, float):
            raise ValueError(
                "A response timeout requires single_attempt and a finite positive number."
            )
        try:
            response_timeout = float(response_timeout)
        except OverflowError as exc:
            raise ValueError("Response timeout must be finite and positive.") from exc
        if not math.isfinite(response_timeout) or response_timeout <= 0:
            raise ValueError("Response timeout must be finite and positive.")
    target = request.pduDestination
    # Mirror BACpypes3 0.0.110 Application.request registration, with a bounded
    # identifier search and no detached create_task to transmit after return.
    used = {pdu.apduInvokeID for pdu, _ in app._requests.get(target, ())}
    for _ in range(256):
        invoke_id = app.next_invoke_id
        app.next_invoke_id = (invoke_id + 1) % 256
        if invoke_id not in used:
            request.apduInvokeID = invoke_id
            break
    else:
        raise ValueError("BACnet destination has no available transaction identifiers.")
    serial_layer = getattr(app, "mstp_link", None)
    serial_owner = serial_layer.own_confirmed_request(request) if serial_layer is not None else None
    future = _OwnedResponseFuture(loop=asyncio.get_running_loop())
    owner = asyncio.current_task()
    retiring = False

    def done(result):
        observe(
            observer, "owned_future_done_callback", cancelled=result.cancelled(), retiring=retiring
        )
        app._request_done(request, result)
        # Interface shutdown may cancel the application future while dispatch
        # is awaiting a native cache lookup, before it reaches `await future`.
        if (
            not retiring
            and result.cancelled()
            and owner is not None
            and not owner.done()
            and not owner.cancelling()
        ):
            owner.cancel()

    app._requests.setdefault(target, []).append((request, future))
    future.add_done_callback(done)
    observe(observer, "exchange_registered", invoke_id=request.apduInvokeID)
    try:
        async with asyncio.timeout(None) as response_clock:
            if single_attempt:
                # Pin retries/segmentation on this transaction before its first
                # dispatch. Mutating Device/SAP defaults would affect other callers.
                # This mirrors the pinned ASAP's confirmed-request branch only.
                if app.asap.dccEnableDisable != "enable":
                    raise ValueError(
                        "Single-attempt BACnet dispatch requires enabled communication."
                    )
                encoded = request.encode()
                if not isinstance(encoded, ConfirmedRequestPDU):
                    raise ValueError("Single-attempt dispatch requires a confirmed request.")
                transaction = ClientSSM(app.asap, target)
                transaction.numberOfApduRetries = 0
                if block_reply_timeout is not None or restore_reply_timeout is not None:
                    # The native timer otherwise wins the race even if the caller
                    # is prepared to wait longer. Only this transaction owns it.
                    transaction.apduTimeout = math.ceil(response_timeout * 1000)
                transaction.segmentationSupported = Segmentation.noSegmentation
                original_send = transaction.request
                sent = False

                async def once(packet):
                    nonlocal sent
                    if isinstance(packet, ConfirmedRequestPDU):
                        if sent:
                            raise ValueError("Single-attempt transaction refused a repeated send.")
                        if response_timeout is not None:
                            # ClientSSM starts this owned response timer before it
                            # calls us. Durable before_send work is pre-dispatch.
                            transaction.stop_timer()
                        if before_send is not None:
                            before_send(packet)
                        if response_timeout is not None:
                            transaction.start_timer(transaction.apduTimeout)
                            response_clock.reschedule(
                                asyncio.get_running_loop().time() + response_timeout
                            )
                        sent = True
                        handoff(observer, packet)
                    observe(observer, "downstream_call_enter")
                    try:
                        await original_send(packet)
                    except BaseException as exc:
                        observe(observer, "downstream_call_exception", exception=type(exc).__name__)
                        raise
                    else:
                        observe(observer, "downstream_call_return")

                transaction.request = once
                app.asap.clientTransactions.append(transaction)
                await transaction.indication(encoded)
            else:
                await ApplicationServiceElement.request(app, request)
            observe(observer, "awaiting_owned_future")
            result = await future
            observe(observer, "owned_future_await_return")
            return result
    except BaseException as exc:
        observe(observer, "exchange_exception", exception=type(exc).__name__)
        raise
    finally:
        observe(observer, "exchange_retirement_enter")
        retiring = True
        if serial_owner is not None:
            serial_layer.retire_confirmed_request(request, serial_owner)
        for transaction in list(app.asap.clientTransactions):
            context = getattr(transaction, "segmentAPDU", None)
            # ClientSSM sets its own invokeID after an asynchronous cache
            # lookup. The encoded request context already has the assigned ID.
            if transaction.pdu_address == target and (
                transaction.invokeID == request.apduInvokeID
                or (context is not None and context.apduInvokeID == request.apduInvokeID)
            ):
                transaction.set_state(COMPLETED)
        future.cancel()
        app._request_done(request, future)
        if future.done() and not future.cancelled():
            future.exception()
        observe(observer, "exchange_retirement_return", future_cancelled=future.cancelled())
