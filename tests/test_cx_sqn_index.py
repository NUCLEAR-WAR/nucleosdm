# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""cx.sqn_index: IMS AKA vectors in the TS 33.102 Annex C array scheme with
their own IND, clear of the SQN the 5G UDM may be using at the same time."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, update
from milenage import Milenage
from test_cx_registration import lab, mar, result, MOBILE_IMPI, MOBILE_IMPU

AKA = 'Digest-AKAv1-MD5'


def vector_sqns(d, profiles, avps):
    key = bytes.fromhex(profiles[1][1]['ki']); opc = bytes.fromhex(profiles[1][1]['opc'])
    sqns = []
    for item in d.cx.values(avps, 612, 10415):
        data = bytes.fromhex(d.get_avp_data(item['sub_avps'], 609)[0])
        rand, autn = data[:16], data[16:]
        _, ak = Milenage.f2_f5(key, rand, opc)
        sqns.append(int.from_bytes(bytes(x ^ y for x, y in zip(autn[:6], ak)), 'big'))
    return sqns


def stored(d, profiles):
    repo = d.cx.repo
    with repo.engine.connect() as c:
        return c.scalar(select(repo.auc.c.sqn).where(repo.auc.c.auc_id == profiles[1][1]['auc_id']))


def store(d, profiles, value):
    repo = d.cx.repo
    with repo.engine.begin() as c:
        c.execute(update(repo.auc).where(repo.auc.c.auc_id == profiles[1][1]['auc_id']).values(sqn=value))


def test_vectors_use_their_own_ind_three_seq_ahead(lab):
    d, profiles = lab
    d.cx.settings['sqn_index'] = 9
    s = (40 << 5) | 3                       # SEQ 40, the UDM's IND 3
    store(d, profiles, s)
    avps, _ = mar(d, MOBILE_IMPI, MOBILE_IMPU, AKA, 2)
    assert result(d, avps) == ('base', 2001)
    assert vector_sqns(d, profiles, avps) == [(43 << 5) | 9, (44 << 5) | 9]
    # One SEQ above the last IMS vector, with the UDM's IND bits kept.
    assert stored(d, profiles) == (45 << 5) | 3
    # The UDM reading s at the same moment uses s or at most two SEQ more.
    assert all(v > s + 64 + 31 for v in vector_sqns(d, profiles, avps))


def test_resync_raises_the_start_above_sqn_ms(lab):
    d, profiles = lab
    d.cx.settings['sqn_index'] = 9
    avps, _ = mar(d, MOBILE_IMPI, MOBILE_IMPU, AKA)
    rand = bytes.fromhex(d.get_avp_data(avps, 609)[0])[:16]
    key = bytes.fromhex(profiles[1][1]['ki']); opc = bytes.fromhex(profiles[1][1]['opc'])
    sqn_ms = (500 << 5) | 9
    auts = Milenage(b'\0\0').generate_auts(key, opc, rand, sqn_ms)
    avps, _ = mar(d, MOBILE_IMPI, MOBILE_IMPU, AKA, token=rand + auts)
    assert result(d, avps) == ('base', 2001)
    (value,) = vector_sqns(d, profiles, avps)
    assert value > sqn_ms and value & 31 == 9


def test_concurrent_mars_never_share_an_sqn(lab):
    d, profiles = lab
    d.cx.settings['sqn_index'] = 9
    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(pool.map(lambda _: mar(d, MOBILE_IMPI, MOBILE_IMPU, AKA, 2), range(8)))
    sqns = [v for a, _ in answers for v in vector_sqns(d, profiles, a)]
    assert len(sqns) == 16 and len(set(sqns)) == 16 and all(v & 31 == 9 for v in sqns)


@pytest.mark.parametrize('index', [-1, 32, '9'])
def test_invalid_index_is_refused(lab, index):
    d, _ = lab
    d.cx.settings['sqn_index'] = index
    with pytest.raises(ValueError):
        d.cx.sqn_plan(0, 0, 1)
