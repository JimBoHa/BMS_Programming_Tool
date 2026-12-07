"""Wait until a BACpypes test peer owns its chosen loopback port."""

import asyncio


async def wait_for_loopback(app, port):
    (layer,) = app.link_layers.values()
    await asyncio.wait_for(layer.server._local_transport_ready.wait(), 2)
    assert layer.server.local_transport.get_extra_info("sockname") == ("127.0.0.1", port)
