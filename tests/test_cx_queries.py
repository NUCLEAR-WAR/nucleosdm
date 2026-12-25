# Copyright 2026 Abdul Karim Barbour
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How often a Cx request uses the database. Every query is a wait for each
registration, so a change that adds one should be a decision."""
from contextlib import contextmanager

import pytest
from sqlalchemy import event, select, update

import test_cx_registration as cx
from test_cx_registration import lab  # noqa: F401 (fixture)


@contextmanager
def statements(engine):
    seen = []

    def note(connection, cursor, statement, *_):
        seen.append(statement.split()[0].upper())
    event.listen(engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", note)


def writes(seen):
    return [word for word in seen if word in ("INSERT", "UPDATE", "DELETE")]


def register(d):
    """A registration and the one that renews it."""
    for typ, available in ((1, 0), (2, 1)):
        assert cx.result(d, cx.mar(d)[0]) == ("base", 2001)
        assert cx.result(d, cx.sar(d, typ, available=available)[0]) == ("base", 2001)


def test_uar_needs_one_query(lab):  # noqa: F811
    d, _ = lab
    with statements(d.cx.repo.engine) as seen:
        cx.request(d, 300)
    assert seen == ["SELECT"]


def test_second_registration_writes_nothing(lab):  # noqa: F811
    d, profiles = lab
    register(d)
    repo = d.cx.repo
    ident = profiles[0][0]["ims_subscriber_id"]
    with statements(repo.engine) as seen:
        cx.mar(d)
        cx.sar(d, 2, available=1)
    assert writes(seen) == []
    with repo.engine.connect() as c:
        row = c.execute(select(repo.ims).where(repo.ims.c.ims_subscriber_id == ident)).mappings().first()
    assert row["scscf"] == cx.SERVER and row["scscf_timestamp"] is not None


def test_copy_in_the_ims_record_is_repaired(lab):  # noqa: F811
    """The record is written again when it differs from the Cx state."""
    d, profiles = lab
    register(d)
    repo = d.cx.repo
    this = repo.ims.c.ims_subscriber_id == profiles[0][0]["ims_subscriber_id"]
    with repo.engine.begin() as c:
        c.execute(update(repo.ims).where(this).values(scscf_peer="other"))
    register(d)
    with repo.engine.connect() as c:
        assert c.execute(select(repo.ims.c.scscf_peer).where(this)).scalar() != "other"


def test_disabled_subscriber_is_refused(lab):  # noqa: F811
    d, _ = lab
    repo = d.cx.repo
    with repo.engine.begin() as c:
        c.execute(update(repo.sub).where(repo.sub.c.imsi == cx.FIXED_IMSI).values(enabled=False))
    assert cx.result(d, cx.request(d, 300)[0]) == ("base", 5003)
    assert cx.result(d, cx.mar(d)[0]) == ("base", 5003)
