# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metrics and log lines wait until the answer to a request is on its way."""
import json
import uuid

import pytest
from messaging import RedisMessaging


@pytest.fixture
def redis(run_redis):
    messaging = RedisMessaging()
    messaging.test = {"usePrefix": True, "prefixHostname": uuid.uuid4().hex, "prefixServiceName": "metric"}
    yield messaging
    messaging.redisClient.delete(messaging.handlePrefix("metric", **messaging.test))


def count(redis):
    return redis.redisClient.llen(redis.handlePrefix("metric", **redis.test))


def metric(redis, name):
    redis.sendMetric(serviceName="diameter", metricName=name, metricType="counter", metricAction="inc",
                     metricValue=1.0, metricExpiry=60, **redis.test)


def test_metrics_wait_and_keep_their_order(redis):
    redis.defer()
    for name in ("a", "b", "c"):
        metric(redis, name)
    assert count(redis) == 0
    redis.sendDeferred()
    names = [json.loads(redis.getMessage("metric", **redis.test))[0]["NAME"] for _ in range(3)]
    assert names == ["a", "b", "c"]


def test_metrics_do_not_wait_after_sending(redis):
    redis.defer()
    redis.sendDeferred()
    metric(redis, "a")
    assert count(redis) == 1
    assert 0 < redis.redisClient.ttl(redis.handlePrefix("metric", **redis.test)) <= 60
