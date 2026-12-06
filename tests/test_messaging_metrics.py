# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""sendMetric() and sendLogMessage() store their entry without reporting a
Redis failure, and every metric carries the time it was sent."""

import asyncio
import json
import time

import pytest
import messaging
from messaging import RedisMessaging
from messagingAsync import RedisMessagingAsync

PREFIX = {"usePrefix": True, "prefixHostname": "test-metrics", "prefixServiceName": "metric"}


@pytest.fixture
def sync_messaging(run_redis):
    m = RedisMessaging()
    for queue in ("metric", "log"):
        m.deleteQueue(queue, **PREFIX)
    messaging._FAILURES.clear()
    yield m


def entries(m, queue):
    key = m.handlePrefix(key=queue, **PREFIX)
    return [json.loads(item) for item in m.redisClient.lrange(key, 0, -1)], m.redisClient.ttl(key)


@pytest.mark.parametrize("expiry", [None, 60])
def test_async_metric_is_stored_without_failure(sync_messaging, expiry):
    async def send():
        m = RedisMessagingAsync()
        try:
            return await m.sendMetric(serviceName="test", metricName="m", metricType="counter", metricAction="inc",
                                      metricValue=1, metricExpiry=expiry, **PREFIX)
        finally:
            await m.redisClient.close()

    assert asyncio.run(send()).startswith("Succesfully stored metric")
    assert "sendMetric" not in messaging._FAILURES
    stored, ttl = entries(sync_messaging, "metric")
    assert [entry[0]["NAME"] for entry in stored] == ["m"]
    assert (ttl > 0) if expiry else (ttl == -1)


@pytest.mark.parametrize("expiry", [None, 60])
def test_async_log_message_is_stored_without_failure(sync_messaging, expiry):
    async def send():
        m = RedisMessagingAsync()
        try:
            return await m.sendLogMessage(serviceName="test", logLevel="INFO", logTimestamp=1, message="hello",
                                          logExpiry=expiry, **PREFIX)
        finally:
            await m.redisClient.close()

    assert asyncio.run(send()).endswith("successfully.")
    assert "sendLogMessage" not in messaging._FAILURES
    stored, _ = entries(sync_messaging, "log")
    assert [entry["message"] for entry in stored] == ["hello"]


def test_metric_timestamp_is_the_sending_time(sync_messaging):
    before = time.time_ns()
    sync_messaging.sendMetric(serviceName="test", metricName="m", metricType="counter", metricAction="inc",
                              metricValue=1, **PREFIX)
    stored, _ = entries(sync_messaging, "metric")
    assert stored[0][0]["timestamp"] >= before
