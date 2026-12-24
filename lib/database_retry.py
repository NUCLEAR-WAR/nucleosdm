# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Repeats a database operation that the database ended because of a deadlock.

Two transactions can block each other although both are correct, for example
when two new subscribers are inserted into the same gap of an InnoDB index. The
database then rolls one of them back completely and expects it to be repeated.
"""
import random
import time

# MySQL ER_LOCK_DEADLOCK; PostgreSQL deadlock_detected and serialization_failure
_MYSQL = 1213
_POSTGRESQL = ('40P01', '40001')


def is_deadlock(error):
    """True when a deadlock is the reason of this error. Closing the session
    after it raises a second error (the savepoint is gone), so the errors
    before it count as well."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        original = getattr(error, 'orig', None) or error
        if getattr(original, 'sqlstate', None) in _POSTGRESQL or getattr(original, 'pgcode', None) in _POSTGRESQL:
            return True
        if type(original).__name__ in ('OperationalError', 'InternalError') and original.args and original.args[0] == _MYSQL:
            return True
        error = error.__cause__ or error.__context__
    return False


def repeat_on_deadlock(operation, attempts=8):
    """The result of operation(), which has to be one complete transaction."""
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as error:
            if attempt == attempts or not is_deadlock(error):
                raise
        time.sleep(random.uniform(0.002, 0.01 * 2 ** min(attempt, 5)))
