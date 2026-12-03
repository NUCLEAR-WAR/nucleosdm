#!/bin/sh
# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
set -eu
cd "$(dirname "$0")/../.."
python3 -m pytest --noconftest -q tests/stage10
