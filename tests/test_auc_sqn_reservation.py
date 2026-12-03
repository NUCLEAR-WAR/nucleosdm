# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQNs are reserved atomically: concurrent vector requests never share one
(TS 33.102 6.3.2), a batch has one SQN per vector, and a resynchronisation
never moves the stored SQN back."""
import threading

import pytest
from sqlalchemy import select, update
from test_cx_registration import lab


def stored_sqn(d, auc_id):
    repo = d.cx.repo
    with repo.engine.connect() as c:
        return c.scalar(select(repo.auc.c.sqn).where(repo.auc.c.auc_id == auc_id))


def set_sqn(d, auc_id, value):
    repo = d.cx.repo
    with repo.engine.begin() as c:
        c.execute(update(repo.auc).where(repo.auc.c.auc_id == auc_id).values(sqn=value))


def test_concurrent_reservations_never_share_an_sqn(lab):
    d, profiles = lab
    auc_id = profiles[1][1]['auc_id']
    taken, errors = [], []

    def reserve():
        try:
            for _ in range(10):
                taken.append(d.database.Reserve_SQN(auc_id))
        except Exception as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=reserve) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(taken) == list(range(40))
    assert stored_sqn(d, auc_id) == 40


def test_batch_has_one_sqn_and_rand_per_vector(lab):
    d, profiles = lab
    auc_id = profiles[1][1]['auc_id']
    vectors = d.database.Get_Vectors_AuC(auc_id, 'aka', plmn='00f110', requested_vectors=3)
    assert len({v['rand'] for v in vectors}) == 3 and len({v['autn'] for v in vectors}) == 3
    assert stored_sqn(d, auc_id) == 3
    d.database.Get_Vectors_AuC(auc_id, 'sip_auth', plmn='00f110')
    assert stored_sqn(d, auc_id) == 4


def test_reservation_respects_a_floor_but_never_lowers(lab):
    d, profiles = lab
    auc_id = profiles[1][1]['auc_id']
    set_sqn(d, auc_id, 500)
    assert d.database.Reserve_SQN(auc_id, 1, at_least=100) == 500  # old AUTS: no rollback
    assert d.database.Reserve_SQN(auc_id, 1, at_least=900) == 900  # newer SQN_MS: jump ahead
    assert stored_sqn(d, auc_id) == 901
    with pytest.raises(ValueError):
        d.database.Reserve_SQN(auc_id, 0)
    set_sqn(d, auc_id, 0xFFFFFFFFFFFF)
    with pytest.raises(ValueError):
        d.database.Reserve_SQN(auc_id)
    assert stored_sqn(d, auc_id) == 0xFFFFFFFFFFFF
