# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding B7: no blanket exception handler may hide a fault.

A handler that catches everything (bare except, Exception, BaseException)
must re-raise, log, or carry an "# expected:" note on its except line.
tools/exception_audit.py checks the whole tree; this test keeps it at zero.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import exception_audit  # noqa: E402


def findings(source):
    return exception_audit.audit_source(source, 'sample.py')


def test_tree_has_no_hiding_handlers():
    result = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'exception_audit.py')],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_silent_handlers_are_flagged():
    assert findings("try:\n    x()\nexcept:\n    pass\n")
    assert findings("try:\n    x()\nexcept Exception as e:\n    return None\n")
    assert findings("try:\n    x()\nexcept BaseException:\n    y = 1\n")


def test_handlers_that_log_raise_or_are_narrow_pass():
    assert not findings("try:\n    x()\nexcept Exception:\n    log.warning('x', exc_info=True)\n")
    assert not findings("try:\n    x()\nexcept Exception:\n    raise\n")
    assert not findings("try:\n    x()\nexcept KeyError:\n    pass\n")
    assert not findings("try:\n    x()\nexcept Exception:  # expected: optional module\n    pass\n")
    assert not findings("async def f(self):\n    try:\n        x()\n    except Exception:\n        await self.logTool.logAsync(service='a', level='warning', message='m')\n")
    assert not findings("try:\n    x()\nexcept Exception:\n    redis_failure('getMessage')\n")
