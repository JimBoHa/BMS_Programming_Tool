# Interrupted native backup diagnostics

An interrupted File read can also lose the reply to End Backup. Previously,
the first exception left the cleanup block immediately and hid that second
failure from the operator. The capture error now retains both failures. A File
read reports its exact File identifier and stream byte offset. The active phase
also identifies the attempt to end the backup session.

Cancellation and the overall operation deadline retain the same cleanup detail
alongside their existing cancellation/timeout notice. By default the workflow
sends each File request once. It never resends Start Backup or End Backup,
starts a restore or publishes an incomplete backup as editable.
After unconfirmed cleanup, check the controller status and any retained transfer
receipt before another operation. A failed verification backup after a restore
does not prove that the preceding application change failed to apply.

Owned UDP tests drop the File reply, the End Backup reply and both replies. They
verify a single cleanup attempt, no file writes, no eligible capture after
unconfirmed completion, released transactions/ownership, and visible cleanup
detail after both explicit cancellation and the overall deadline. They do not
claim that an unavailable controller has returned to operational status.

## Recover one lost verification read

The native application API accepts the optional Boolean
`recover_missing_file_reply` on the requests below. It defaults to false.
Session authorization and all transfer confirmations still apply.

- On `POST /inline-monitor/apply` or `POST /application-restore/apply`,
  and on the [grouped observation and valve apply requests](native-inline-monitor.md#recovering-a-verification-read),
  set it to true to allow a replacement read during the first verification
  backup. The transfer intent records the choice. The option takes
  effect only after the file and End Restore have both been acknowledged
  in order and the controller has passed its readiness checks. The source
  backup, preflight and transfer keep their usual behavior.
- If verification is unresolved, keep the original receipt and check
  controller status. For a pending, acknowledged transfer, use
  `POST /readback` on the original local interface with the receipt ID
  and a new operation ID. Choose the option again for this request.
  Never resend the program to fill a missing verification reply.

By default, enabling this option allows one extra read across Files 11, 12
and 3 combined. If several different blocks have gone unanswered, an operator
can also set `max_extra_file_reads` to 2 or 3 on the pending readback request.
The limit must be an integer. A larger limit requires
`recover_missing_file_reply=true`. The client must have finished
dispatching the read and been waiting for a reply. A local timeout or the
client's own no-response indication qualifies only if the wire observer saw
neither a reply nor a rejected matching packet. The additional request uses
the same route, file, offset and count, with a new transaction identifier.
The original operation deadline still applies. Device errors, wrong
positions, malformed matching replies and cancellation do not qualify.

The transfer result or later readback records `file_read_recovery.attempts`, including
the original transaction, the new transaction if dispatched, and the recovered
block length and digest if validated. The block's verification flag concerns
only that response. Check the enclosing readback status, native file digest,
preservation results and controller state for the application outcome.
The earlier failed result remains in the journal. Each block can be requested
one additional time. Its response must pass verification before another
missing block can use the remaining allowance. A failed extra read, a loss
after the allowance runs out or an unconfirmed End Backup leaves verification
unresolved. The option never
resends a state command or a file write and never starts a restore.

## Routed standalone captures

Include `"recover_missing_backup_reads": true` in a standalone native capture
request to handle occasional silence on a busy route. The option is off by
default. Starting and ending backup can still affect controller operation.

- The backup can repeat an unanswered standard controller identity, status,
  maximum APDU or application file type read up to twice, with at most four
  additional metadata reads across the entire capture.
- One unanswered block can be read one more time at the same file, offset
  and length with a fresh invoke ID. Files 11, 12 and 3 share that allowance.
- Explicit errors, rejected packets and an uncertain route still stop the
  operation. Existing operation deadlines and backup cleanup rules apply.

The returned capture includes `read_recovery.properties` and
`read_recovery.files` in its evidence digest. Empty lists mean that no
extra reads were needed. The stored snapshot keeps its own original digest.
This option does not apply to downloads, restores or I/O changes.
