# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage 11: source integration contracts, no DB or network mutation."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def test_outbound_routing_is_irs_scoped():
    api=(ROOT/'services/apiService.py').read_text()
    assert "selected_group = groups[selected_set]" in api
    assert "selected_group = eligible[selected_set]" in api
    assert "peer = selected_group.get('peer')" in api
    assert "scscf = selected_group.get('scscf')" in api
    assert "realm = selected_group.get('realm')" in api

def test_reconciliation_only_releases_selected_group():
    src=(ROOT/'lib/cx_rtr_reconcile.py').read_text()
    assert "current['scscf'] = None" not in src
    assert "actual_group != expected_group" in src

# The S-CSCF is assigned to the IMS subscription, not to a registration set
# (TS 29.228 V19.2.0 6.1.1.1, 7.4); per-set S-CSCF assignment is not a goal.
