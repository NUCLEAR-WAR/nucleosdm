# Copyright 2023-2024 David Kneipp <david@davidkneipp.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
import logging
from redis import Redis
import time, json, uuid, traceback

# Metrics and log lines wait in Redis for the metric and the log service. Without
# these services nobody takes them, and as every new entry renews the expiry, the
# queues would grow for ever. Only the newest entries stay.
QUEUE_LIMIT = 10000

_FAILURES = {}


def redis_failure(operation, interval=10.0):
    """Record a failed Redis operation (finding B7). The queues carry the
    Diameter traffic, so a failure must be visible, but a Redis outage would
    otherwise log on every poll: one entry per operation per interval, with
    the number of failures since the last entry."""
    now = time.monotonic()
    last, count = _FAILURES.get(operation, (float('-inf'), 0))
    count += 1
    if now - last >= interval:
        logging.getLogger('nucleosdm.redis').warning('Redis %s failed (%d time(s) since the last report)', operation, count, exc_info=True)
        _FAILURES[operation] = (now, 0)
    else:
        _FAILURES[operation] = (last, count)


def redis_auth():
    """Redis AUTH (ACL user and password) from redis.username / redis.password
    (or redis.password_file) or PYHSS_REDIS_USERNAME / PYHSS_REDIS_PASSWORD. The queues carry Diameter
    messages, so a Redis reachable by others should require it."""
    import os
    from nucleosdm_config import config
    settings = config.get('redis', {}) or {}
    auth = {}
    username = os.getenv('NUCLEOSDM_REDIS_USERNAME') or os.getenv('PYHSS_REDIS_USERNAME') or settings.get('username')
    password = os.getenv('NUCLEOSDM_REDIS_PASSWORD') or os.getenv('PYHSS_REDIS_PASSWORD') or settings.get('password')
    if not password and settings.get('password_file'):
        with open(settings['password_file'], encoding='utf-8') as source:
            password = source.read().strip()
    if username:
        auth['username'] = str(username)
    if password:
        auth['password'] = str(password)
    return auth


class RedisMessaging:
    """
    NucleoSDM Redis Message Service
    A class for sending and receiving redis messages.
    """

    def __init__(self, host: str='localhost', port: int=6379, useUnixSocket: bool=False, unixSocketPath: str='/var/run/redis/redis-server.sock'):
        # While this is a list, metrics and log lines wait in it for sendDeferred()
        self.deferred = None
        auth = redis_auth()
        if useUnixSocket:
            self.redisClient = Redis(unix_socket_path=unixSocketPath, **auth)
        else:
            from nucleosdm_config import config
            policy=config.get('redis',{}).get('discovery')
            if policy is None:self.redisClient = Redis(host=host, port=port, **auth)
            else:
                from redis import ConnectionPool
                from service_discovery import redis_connection_class,hostname
                pool=ConnectionPool(connection_class=redis_connection_class(),discovery_policy=policy,host=hostname(policy['domain']),port=0,**auth)
                self.redisClient=Redis(connection_pool=pool)

    def _append(self, queue: str, entry: str, expiry: int=None):
        """Adds an entry to a queue that keeps only the newest QUEUE_LIMIT ones."""
        if self.deferred is not None:
            self.deferred.append((queue, entry, expiry))
        else:
            self._appendAll([(queue, entry, expiry)])

    def _appendAll(self, entries: list):
        queues = {}
        for queue, entry, expiry in entries:
            queues.setdefault((queue, expiry), []).append(entry)
        with self.redisClient.pipeline(transaction=False) as redisPipe:
            for (queue, expiry), values in queues.items():
                redisPipe.rpush(queue, *values)
                redisPipe.ltrim(queue, -QUEUE_LIMIT, -1)
                if expiry is not None:
                    redisPipe.expire(queue, expiry)
            redisPipe.execute()

    def defer(self):
        """From now on metrics and log lines wait for sendDeferred(), so that an
        answer does not wait for each of them."""
        if self.deferred is None:
            self.deferred = []

    def sendDeferred(self):
        """Sends what waits since defer() in one go."""
        entries, self.deferred = self.deferred, None
        if entries:
            try:
                self._appendAll(entries)
            except Exception:
                redis_failure('sendDeferred')

    def handlePrefix(self, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common'):
        """
        Adds a prefix to the Key or Queue name, if enabled.
        Returns the same Key or Queue if not enabled.
        """
        if usePrefix:
            return f"{prefixHostname}:{prefixServiceName}:{key}"
        else:
            return key

    def sendMessage(self, queue: str, message: str, queueExpiry: int=None, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Stores a message in a given Queue (Key).
        """
        try:
            queue = self.handlePrefix(key=queue, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            with self.redisClient.pipeline(transaction=False) as redisPipe:
                redisPipe.rpush(queue, message)
                if queueExpiry is not None:
                    redisPipe.expire(queue, queueExpiry)
                redisPipe.execute()
            return f'{message} stored in {queue} successfully.'
        except Exception as e:
            redis_failure('sendMessage')
            return ''

    def sendMetric(self, serviceName: str, metricName: str, metricType: str, metricAction: str, metricValue: float, metricInflux: dict={}, metricHelp: str='', metricLabels: list=[], metricTimestamp: int=None, metricExpiry: int=None, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Stores a prometheus metric in a format readable by the metric service.
        """
        if not isinstance(metricValue, (int, float)):
            return 'Invalid Argument: metricValue must be a digit'
        metricValue = float(metricValue)
        if metricTimestamp is None:
            metricTimestamp = time.time_ns()
        prometheusMetricBody = json.dumps([{
        'serviceName': serviceName,
        'timestamp': metricTimestamp,
        'NAME': metricName,
        'TYPE': metricType,
        'HELP': metricHelp,
        'LABELS': metricLabels,
        'ACTION': metricAction,
        'VALUE': metricValue,
        'INFLUX': metricInflux,
        }
        ])

        queue = self.handlePrefix(key='metric', usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)

        try:
            self._append(queue, prometheusMetricBody, metricExpiry)
            return f'Succesfully stored metric called: {metricName}, with value of: {metricType}'
        except Exception as e:
            redis_failure('sendMetric')
            return ''
    
    def sendLogMessage(self, serviceName: str, logLevel: str, logTimestamp: int, message: str, logExpiry: int=None, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Stores a message in a given Queue (Key).
        """
        try:
            queue = self.handlePrefix(key='log', usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            logMessage = json.dumps({"message": message, "service": serviceName, "level": logLevel, "timestamp": logTimestamp})
            self._append(queue, logMessage, logExpiry)
            return f'{message} stored in {queue} successfully.'
        except Exception as e:
            redis_failure('sendLogMessage')
            return ''

    def getMessage(self, queue: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Gets the oldest message from a given Queue (Key), while removing it from the key as well. Deletes the key if the last message is being removed.
        """
        try:
            queue = self.handlePrefix(key=queue, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message = self.redisClient.lpop(queue)
            if message is None:
                message = ''
            else:
                try:
                    message = message.decode()
                except (UnicodeDecodeError, AttributeError):
                    pass
            return message
        except Exception as e:
            redis_failure('getMessage')
            return ''

    def getQueues(self, pattern: str='*', usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> list:
        """
        Returns all Queues (Keys) in the database.
        """
        try:
            pattern = self.handlePrefix(key=pattern, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            allQueues = self.redisClient.scan_iter(match=pattern)
            return [x.decode() for x in allQueues]
        except Exception as e:
            redis_failure('getQueues')
            return f"{traceback.format_exc()}"

    def getNextQueue(self, pattern: str='*', usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> dict:
        """
        Returns the next Queue (Key) in the list.
        """
        try:
            pattern = self.handlePrefix(key=pattern, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            for nextQueue in self.redisClient.scan_iter(match=pattern):
                return nextQueue.decode()
        except Exception as e:
            redis_failure('getNextQueue')
            return {}

    def awaitMessage(self, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common'):
        """
        Blocks until a message is received at the given key, then returns the message.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message =  self.redisClient.blpop(key)
            return tuple(data.decode() for data in message)
        except Exception as e:
            redis_failure('awaitMessage')
            return ''

    def awaitBulkMessage(self, key: str, count: int=100, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common'):
        """
        Blocks until one or more messages are received at the given key, then returns up to count messages, oldest first.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message =  self.redisClient.blmpop(0, 1, key, direction='LEFT', count=count)
            return message
        except Exception as e:
            redis_failure('awaitBulkMessage')
            print(traceback.format_exc())
            return ''

    def deleteQueue(self, queue: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> bool:
        """
        Deletes the given Queue (Key)
        """
        try:
            queue = self.handlePrefix(key=queue, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            self.redisClient.delete(queue)
            return True
        except Exception as e:
            redis_failure('deleteQueue')
            return False

    def setValue(self, key: str, value: str, keyExpiry: int=None, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Stores a value under a given key and sets an expiry (in seconds) if provided.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            self.redisClient.set(key, value)
            if keyExpiry is not None:
                self.redisClient.expire(key, keyExpiry)
            return f'{value} stored in {key} successfully.'
        except Exception as e:
            redis_failure('setValue')
            return ''

    def getValue(self, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Gets the value stored under a given key.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message = self.redisClient.get(key)
            if message is None:
                message = ''
            else:
                return message
        except Exception as e:
            redis_failure('getValue')
            return ''

    def getList(self, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> list:
        """
        Gets the list stored under a given key.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            allResults = self.redisClient.lrange(key, 0, -1)
            if allResults is None:
                result = []
            else:
                return [result.decode() for result in allResults]
        except Exception as e:
            redis_failure('getList')
            return []

    def RedisHGetAll(self, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common'):
        """
        Wrapper for Redis HGETALL
        *Deprecated: will be removed upon completed database cleanup.
        """
        try:
            key = self.handlePrefix(key=key, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            data = self.redisClient.hgetall(key)
            return data
        except Exception as e:
            redis_failure('RedisHGetAll')
            return ''
        
    def getAllHashData(self, name: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Gets all keys and values stored under a given hash.
        """
        try:
            name = self.handlePrefix(key=name, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message = self.redisClient.hgetall(name=name)
            if message is None:
                message = ''
            else:
                decodedMessage = {}
                for key, value in message.items():
                    decodedKey = key.decode('utf-8')
                    try:
                        decodedValue = json.loads(value.decode('utf-8'))
                    except json.JSONDecodeError:
                        decodedValue = value.decode('utf-8')
                    decodedMessage[decodedKey] = decodedValue
            return decodedMessage
        except Exception as e:
            redis_failure('getAllHashData')
            return ''

    def getHashValue(self, name: str, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Gets the value stored under a given named hash key asynchronously.
        """
        try:
            name = self.handlePrefix(key=name, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            message = self.redisClient.hget(name=name, key=key)
            if message is None:
                message = ''
            else:
                return message
        except Exception as e:
            redis_failure('getHashValue')
            return ''

    def setHashValue(self, name: str, key: str, value: str, keyExpiry: int=None, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Gets the value stored under a given named hash key asynchronously.
        """
        try:
            name = self.handlePrefix(key=name, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            self.redisClient.hset(name=name, key=key, value=value)
            if keyExpiry is not None:
                self.redisClient.expire(key, int(keyExpiry))
            return f'{value} stored in {key} successfully.'
        except Exception as e:
            redis_failure('setHashValue')
            return e

    def deleteHashKey(self, name: str, key: str, usePrefix: bool=False, prefixHostname: str='unknown', prefixServiceName: str='common') -> str:
        """
        Deletes a key: value pair stored under a hash in redis.
        """
        try:
            name = self.handlePrefix(key=name, usePrefix=usePrefix, prefixHostname=prefixHostname, prefixServiceName=prefixServiceName)
            self.redisClient.hdel(name, key)
            return f'Deleted {key} from {name} successfully.'
        except Exception as e:
            redis_failure('deleteHashKey')
            return e

if __name__ == '__main__':
    redisMessaging = RedisMessaging()
    print(redisMessaging.getNextQueue())
