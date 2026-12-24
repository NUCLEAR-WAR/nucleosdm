# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several processes that answer Diameter requests: the setting hss.workers, how
many requests one takes, the repetition after a deadlock, the queue limits."""
import asyncio
import importlib.util
from pathlib import Path

import pytest
import database_retry
import messaging
import messagingAsync
from database_retry import is_deadlock, repeat_on_deadlock
from messaging import RedisMessaging
from messagingAsync import RedisMessagingAsync

SERVICE = Path(__file__).parent.parent / "services" / "hssService.py"
PREFIX = {"usePrefix": True, "prefixHostname": "test-workers", "prefixServiceName": "diameter"}


class OperationalError(Exception):
    """As the drivers raise it: the number of the error comes first."""


@pytest.fixture(scope="module")
def service():
    spec = importlib.util.spec_from_file_location("hssService_under_test", SERVICE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(database_retry.time, "sleep", lambda seconds: None)


@pytest.mark.parametrize("value,expected", [(1, 1), (4, 4), ("8", 8), (64, 64)])
def test_workers_setting(service, monkeypatch, value, expected):
    monkeypatch.setitem(service.config["hss"], "workers", value)
    assert service.configuredWorkers() == expected


def test_one_process_without_the_setting(service, monkeypatch):
    monkeypatch.delitem(service.config["hss"], "workers", raising=False)
    assert service.configuredWorkers() == 1


@pytest.mark.parametrize("value", [0, -1, 65, "many", True, None, 2.5])
def test_wrong_workers_setting(service, monkeypatch, value):
    monkeypatch.setitem(service.config["hss"], "workers", value)
    with pytest.raises(ValueError, match="hss.workers"):
        service.configuredWorkers()


def test_deadlock_is_found():
    class Wrapped(Exception):
        orig = OperationalError(1213, "Deadlock found when trying to get lock")
    assert is_deadlock(Wrapped())
    assert is_deadlock(OperationalError(1213, "Deadlock found"))
    assert not is_deadlock(OperationalError(1062, "Duplicate entry"))
    assert not is_deadlock(ValueError("1213"))


def test_deadlock_is_found_behind_the_missing_savepoint():
    try:
        try:
            raise OperationalError(1213, "Deadlock found")
        finally:
            raise OperationalError(1305, "SAVEPOINT sa_savepoint_1 does not exist")
    except OperationalError as error:
        assert is_deadlock(error)


@pytest.mark.parametrize("state", ["40P01", "40001"])
def test_deadlock_of_postgresql(state):
    error = OperationalError("deadlock detected")
    error.pgcode = state
    assert is_deadlock(error)


def test_operation_is_repeated_until_it_works():
    calls = []

    def operation():
        calls.append(1)
        if len(calls) < 3:
            raise OperationalError(1213, "Deadlock found")
        return "stored"
    assert repeat_on_deadlock(operation) == "stored"
    assert len(calls) == 3


def test_repetition_ends():
    calls = []

    def operation():
        calls.append(1)
        raise OperationalError(1213, "Deadlock found")
    with pytest.raises(OperationalError):
        repeat_on_deadlock(operation, attempts=4)
    assert len(calls) == 4


def test_other_errors_are_not_repeated():
    calls = []

    def operation():
        calls.append(1)
        raise ValueError("wrong")
    with pytest.raises(ValueError):
        repeat_on_deadlock(operation)
    assert len(calls) == 1


def test_one_request_at_a_time(run_redis):
    m = RedisMessaging()
    m.deleteQueue("diameter-inbound", **PREFIX)
    for i in range(3):
        m.sendMessage("diameter-inbound", f"request-{i}", **PREFIX)
    taken = [m.awaitBulkMessage("diameter-inbound", count=1, **PREFIX)[1] for _ in range(3)]
    assert taken == [[b"request-0"], [b"request-1"], [b"request-2"]]


def _send(m, i, kind):
    if kind == "metric":
        return m.sendMetric(serviceName="test", metricName=f"m{i}", metricType="counter", metricAction="inc",
                            metricValue=1, metricExpiry=60, **PREFIX)
    return m.sendLogMessage(serviceName="test", logLevel="info", logTimestamp=1, message=f"m{i}", logExpiry=60, **PREFIX)


@pytest.mark.parametrize("kind", ["metric", "log"])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_queues_keep_only_the_newest_entries(run_redis, monkeypatch, kind, asynchronous):
    monkeypatch.setattr(messaging, "QUEUE_LIMIT", 5)
    monkeypatch.setattr(messagingAsync, "QUEUE_LIMIT", 5)
    m = RedisMessaging()
    m.deleteQueue(kind, **PREFIX)

    async def send():
        client = RedisMessagingAsync()
        for i in range(8):
            await _send(client, i, kind)
        await client.redisClient.close()
    if asynchronous:
        asyncio.run(send())
    else:
        for i in range(8):
            _send(m, i, kind)
    key = m.handlePrefix(key=kind, **PREFIX)
    entries = m.redisClient.lrange(key, 0, -1)
    assert [f"m{i}".encode() in e for i, e in enumerate(entries, 3)] == [True] * 5
    assert m.redisClient.ttl(key) > 0
