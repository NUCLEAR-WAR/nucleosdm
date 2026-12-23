# Copyright 2026 Abdul Karim Barbour <a.barbour@telekom.de>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for DiameterService.inboundDataWorker(): a message goes to redis at once, waiting messages go together."""

import asyncio
import importlib
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

top_dir = Path(Path(__file__) / "../..").resolve()
sys.path.append(str(top_dir / "services"))
diameterService = importlib.import_module("diameterService")


def _inbound(number, port="1"):
    return diameterService.InboundData(
        SenderIp="192.0.2.1", SenderPort=port, InitialReceiveTimestamp=time.time_ns(), InboundHex=f"{number:08x}"
    )


def _service():
    service = diameterService.DiameterService.__new__(diameterService.DiameterService)
    service.logTool = SimpleNamespace(logAsync=AsyncMock())
    service.activePeers = {
        "192.0.2.1-1": SimpleNamespace(Metadata="known"),
        "192.0.2.1-2": SimpleNamespace(Metadata=""),
    }
    service.validateDiameterInbound = AsyncMock(return_value=False)
    service.benchmarking = False
    service.diameterRequestTimeout = 3
    service.hostname = "hss"
    service.batches = []

    async def send(queue, messageList, **kwargs):
        service.batches.append(
            (time.monotonic(), [diameterService.InboundData.model_validate_json(m).InboundHex for m in messageList])
        )

    service.redisReaderMessaging = SimpleNamespace(sendBulkMessage=send)
    return service


def _run(service, messages, expected):
    """Start one worker, let it wait, queue the messages; return the time until they were all sent."""

    async def run():
        service.sharedQueue = asyncio.Queue(maxsize=1024)
        worker = asyncio.create_task(service.inboundDataWorker("test"))
        await asyncio.sleep(0.02)
        start = time.monotonic()
        for message in messages:
            service.sharedQueue.put_nowait(message)
        while sum(len(b) for _, b in service.batches) < expected and time.monotonic() - start < 2:
            await asyncio.sleep(0.001)
        worker.cancel()
        return service.batches[-1][0] - start

    return asyncio.run(run())


def test_single_message_does_not_wait_for_a_timer():
    service = _service()
    assert _run(service, [_inbound(1)], 1) < 0.05
    assert [b for _, b in service.batches] == [["00000001"]]


def test_waiting_messages_are_sent_together_in_order():
    service = _service()
    _run(service, [_inbound(i) for i in range(250)], 250)
    assert [len(b) for _, b in service.batches] == [100, 100, 50]
    assert [m for _, b in service.batches for m in b] == [f"{i:08x}" for i in range(250)]


def test_invalid_message_is_dropped_the_rest_is_sent():
    service = _service()
    _run(service, [_inbound(1), _inbound(2, port="2"), _inbound(3)], 2)
    assert [m for _, b in service.batches for m in b] == ["00000001", "00000003"]
