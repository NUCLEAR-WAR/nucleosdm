# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A resynchronisation changes the stored SQN only after AUTS verification."""
import pytest
from sqlalchemy import select
from test_cx_registration import lab


def stored_sqn(d, auc_id):
    repo = d.cx.repo
    with repo.engine.connect() as c:
        return c.scalar(select(repo.auc.c.sqn).where(repo.auc.c.auc_id == auc_id))


@pytest.mark.parametrize('auts', ['00' * 14, 'ff' * 14, '00' * 13, 'zz' * 14])
def test_forged_or_malformed_auts_does_not_change_sqn(lab, auts):
    d, profiles = lab
    auc_id = profiles[1][1]['auc_id']
    before = stored_sqn(d, auc_id)
    with pytest.raises(ValueError):
        d.database.Get_Vectors_AuC(auc_id, 'sqn_resync', auts=auts, rand=bytes(16))
    assert stored_sqn(d, auc_id) == before
