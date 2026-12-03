# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find exception handlers that hide faults (review finding B7).

A blanket handler (bare except, except Exception, except BaseException) hides a
fault unless it re-raises, or records the error: a log call (logTool.log,
logTool.logAsync, logger/logging .error/.warning/.exception/.info/.debug,
CryptoLogger, current_app.logger), handle_exception(...) or redis_failure(...).
print() does not count: it goes nowhere in a service.

A handler that deliberately ignores an error carries a comment
"# expected: <why>" on its except line.

Usage: python3 tools/exception_audit.py [paths...]   (exit 1 if any are found)
"""
import ast
import sys
from pathlib import Path

LOG_METHODS = {'log', 'logAsync', 'error', 'warning', 'warn', 'exception', 'info', 'debug', 'critical'}
LOG_FUNCTIONS = {'handle_exception', 'redis_failure'}


def blanket(handler):
    if handler.type is None:
        return True
    names = []
    for node in ([handler.type] if not isinstance(handler.type, ast.Tuple) else handler.type.elts):
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
    return any(name in ('Exception', 'BaseException') for name in names)


def records(handler):
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in LOG_METHODS:
                return True
            if isinstance(func, ast.Name) and func.id in LOG_FUNCTIONS:
                return True
    return False


def audit(path):
    return audit_source(Path(path).read_text(encoding='utf-8'), path)


def audit_source(text, path='<source>'):
    lines = text.splitlines()
    found = []
    for node in ast.walk(ast.parse(text, filename=str(path))):
        if isinstance(node, ast.ExceptHandler) and blanket(node) and not records(node):
            if '# expected:' in lines[node.lineno - 1]:
                continue
            found.append((str(path), node.lineno, lines[node.lineno - 1].strip()))
    return found


def main(paths):
    files = []
    for name in paths or ['lib', 'services', 'tools']:
        p = Path(name)
        files += sorted(p.rglob('*.py')) if p.is_dir() else [p]
    found = [item for f in files for item in audit(f)]
    for path, line, text in found:
        print(f'{path}:{line}: {text}')
    print(f'{len(found)} handler(s) hide faults', file=sys.stderr)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
