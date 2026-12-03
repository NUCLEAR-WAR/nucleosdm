# Copyright 2026 PyHSS contributors
# Copyright 2026 NUCLEAR-WAR and NucleoSDM contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""tools/migrate_5g_sqlite.py: pcf.db and 5g.db into the HSS database."""
import datetime
import hashlib
import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import select, update

from database import Base, Database
from nucleosdm_config import config

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'migrate_5g_sqlite.py'
spec = importlib.util.spec_from_file_location('migrate_5g_sqlite', TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

# DDL as pyhss_pcf/backend/sqlite.py and the pyhss_udr backends create it,
# including the columns their own migrations added later.
PCF_DDL = """
CREATE TABLE qos_profile(id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT UNIQUE NOT NULL, five_qi INTEGER NOT NULL,
  priority_level INTEGER NOT NULL, preempt_cap TEXT NOT NULL, preempt_vuln TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  five_qi_priority_level INTEGER);
CREATE TABLE pcc_rule(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, qos_profile_id INTEGER NOT NULL REFERENCES qos_profile(id),
  precedence INTEGER NOT NULL DEFAULT 100, maxbr_ul TEXT, maxbr_dl TEXT, gbr_ul TEXT, gbr_dl TEXT, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE sm_policy_association(id INTEGER PRIMARY KEY AUTOINCREMENT, policy_id TEXT UNIQUE NOT NULL, supi TEXT NOT NULL,
  pdu_session_id INTEGER NOT NULL, dnn TEXT NOT NULL, sst INTEGER NOT NULL, sd TEXT, ue_ipv4 TEXT, notification_uri TEXT NOT NULL,
  serving_nf_id TEXT, access_type TEXT, rat_type TEXT, request_json TEXT NOT NULL, decision_json TEXT NOT NULL,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, owner_nf TEXT, UNIQUE(supi,pdu_session_id));
CREATE TABLE callback_outbox(id INTEGER PRIMARY KEY, target TEXT NOT NULL, nf_type TEXT NOT NULL, service TEXT NOT NULL,
  payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL, last_error TEXT, resource_kind TEXT,
  resource_id TEXT, callback TEXT, status TEXT NOT NULL DEFAULT 'pending', lease_until REAL, lease_token TEXT,
  max_attempts INTEGER NOT NULL DEFAULT 8);
CREATE TABLE request_dedup(identity TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, status INTEGER NOT NULL, headers TEXT NOT NULL,
  body BLOB NOT NULL, expires REAL NOT NULL, resource_path TEXT NOT NULL);
CREATE TABLE pcf_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""
UDR_DDL = """
CREATE TABLE udr_schema_version(version INTEGER NOT NULL);
CREATE TABLE udr_5g_slice(imsi TEXT NOT NULL,sst INTEGER NOT NULL CHECK(sst BETWEEN 0 AND 255),sd TEXT NOT NULL DEFAULT '',
  is_default INTEGER NOT NULL DEFAULT 0 CHECK(is_default IN(0,1)),PRIMARY KEY(imsi,sst,sd));
CREATE TABLE udr_5g_slice_apn(imsi TEXT NOT NULL,sst INTEGER NOT NULL,sd TEXT NOT NULL DEFAULT '',apn_id INTEGER NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,session_ambr_ul INTEGER,session_ambr_dl INTEGER,five_qi INTEGER,priority_level INTEGER,
  arp_priority INTEGER,preemption_capability TEXT,preemption_vulnerability TEXT,pdu_session_type TEXT,ssc_mode INTEGER,
  PRIMARY KEY(imsi,sst,sd,apn_id),FOREIGN KEY(imsi,sst,sd) REFERENCES udr_5g_slice(imsi,sst,sd) ON DELETE CASCADE);
CREATE TABLE udr_5g_amf_registration(imsi TEXT PRIMARY KEY, amf_instance_id TEXT NOT NULL, dereg_callback_uri TEXT, guami_mcc TEXT,
  guami_mnc TEXT, guami_amf_id TEXT, rat_type TEXT, access_type TEXT, pei TEXT, last_mcc TEXT, last_mnc TEXT, last_tac TEXT,
  last_nr_cell_id TEXT, last_gnb_id TEXT, raw_json TEXT NOT NULL, registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE udr_json_resources(uri TEXT PRIMARY KEY, dataset TEXT NOT NULL, value_json TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL);
CREATE TABLE udr_journal_clock(singleton INTEGER PRIMARY KEY CHECK(singleton=1),last_id INTEGER NOT NULL);
"""
ARABIC = 'مرحبا بالعالم'


def make_sources(tmp_path):
    pcf = tmp_path / 'pcf.db'
    udr = tmp_path / '5g.db'
    c = sqlite3.connect(pcf)
    c.executescript(PCF_DDL)
    c.execute("INSERT INTO qos_profile VALUES(1,'voice',1,2,'NOT_PREEMPT','PREEMPTABLE',1,20)")
    c.execute("INSERT INTO qos_profile VALUES(5,'video',2,4,'MAY_PREEMPT','NOT_PREEMPTABLE',0,NULL)")
    c.execute("INSERT INTO pcc_rule VALUES(3,'ims-voice',1,10,'128 Kbps','128 Kbps',NULL,NULL,1)")
    c.execute("INSERT INTO sm_policy_association VALUES(7,'p-1','imsi-001010000000001',5,'ims',1,'000001','10.45.0.2',"
              "'http://smf/cb',NULL,'3GPP_ACCESS','NR','{\"a\":1}','{\"text\":\"" + ARABIC + "\"}',1764789123,1764789124,'SMF')")
    c.execute("INSERT INTO callback_outbox VALUES(9,'http://smf/n','SMF','npcf-smpolicycontrol','{}',2,1764789123.456789,NULL,"
              "'sm','p-1','http://smf/n','pending',1764789183.25,'tok',8)")
    c.execute("INSERT INTO request_dedup VALUES('id-1','fp',201,'{}',?,1764790000.5,'/x')", (bytes(range(256)),))
    c.execute("INSERT INTO pcf_meta VALUES('qos_priority_split_v1','done')")
    c.commit(); c.close()
    c = sqlite3.connect(udr)
    c.executescript(UDR_DDL)
    c.execute('INSERT INTO udr_schema_version VALUES(1)')
    c.execute("INSERT INTO udr_5g_slice VALUES('001010000000001',1,'',1)")
    c.execute("INSERT INTO udr_5g_slice VALUES('001010000000001',1,1,0)")  # sd stored as integer in a TEXT column
    c.execute("INSERT INTO udr_5g_slice_apn VALUES('001010000000001',1,'',3,1,1000000,2000000,9,8,15,'NOT_PREEMPT','PREEMPTABLE','IPV4',1)")
    c.execute("INSERT INTO udr_5g_amf_registration(imsi,amf_instance_id,raw_json,registered_at,updated_at)"
              " VALUES('001010000000001','amf-1','{}','2026-12-03 18:00:00','2026-12-03 18:05:01')")
    c.execute("INSERT INTO udr_json_resources VALUES('/policy-data/ues/x','policy-data','{\"n\":\"" + ARABIC + "\"}',3,1764789123.000001)")
    c.execute('INSERT INTO udr_journal_clock VALUES(1,42)')
    c.commit(); c.close()
    return udr, pcf


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def hss(tmp_path, monkeypatch):
    monkeypatch.setitem(config['database'], 'database', str(tmp_path / 'hss.db'))
    # These tests exercise SQLite migration, independently of a Redis daemon.
    class MigrationTestLog:
        def log(self, *args, **kwargs):
            return True

    db = Database(MigrationTestLog(), main_service=True)
    yield db.engine
    db.engine.dispose()


def run(engine, udr, pcf, dry_run=False):
    return tool.migrate(engine, Base.metadata, [(udr, tool.UDR_TABLES), (pcf, tool.PCF_TABLES)], dry_run, log=lambda *_: None)


def status(report):
    return {line['table']: line['status'] for line in report}


def test_dry_run_writes_nothing(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    report = status(run(hss, udr, pcf, dry_run=True))
    assert report['qos_profile'] == 'would_copy' and report['udr_5g_slice'] == 'would_copy'
    assert report['policy_audit'] == 'not_in_source'
    with hss.connect() as c:
        assert c.execute(select(Base.metadata.tables['qos_profile'])).fetchall() == []


def test_source_filename_with_spaces_and_uri_fragment_character(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    renamed = udr.with_name('udr source #1.db')
    udr.rename(renamed)
    report = status(run(hss, renamed, pcf, dry_run=True))
    assert report['udr_5g_slice'] == 'would_copy'


def test_copy_is_exact_and_sources_unchanged(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    before = (sha(udr), sha(pcf))
    report = status(run(hss, udr, pcf))
    assert report['sm_policy_association'] == 'copied' and report['udr_json_resources'] == 'copied'
    assert (sha(udr), sha(pcf)) == before
    t = Base.metadata.tables
    with hss.connect() as c:
        assert c.execute(select(t['callback_outbox'].c.due, t['callback_outbox'].c.lease_until)).one() == (1764789123.456789, 1764789183.25)
        assert c.execute(select(t['request_dedup'].c.body)).scalar() == bytes(range(256))
        assert ARABIC in c.execute(select(t['sm_policy_association'].c.decision_json)).scalar()
        assert c.execute(select(t['udr_5g_amf_registration'].c.updated_at)).scalar() == datetime.datetime(2026, 12, 3, 18, 5, 1)
        assert sorted(c.execute(select(t['udr_5g_slice'].c.sd)).scalars()) == ['', '1']
        assert c.execute(select(t['qos_profile'].c.id).order_by(t['qos_profile'].c.id)).scalars().all() == [1, 5]
        assert c.execute(select(t['udr_schema_version'].c.version)).scalar() == 1


def test_second_run_changes_nothing(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    run(hss, udr, pcf)
    report = run(hss, udr, pcf)
    assert {line['status'] for line in report} <= {'already_migrated', 'not_in_source'}


def test_different_target_data_stops_before_any_write(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    run(hss, udr, pcf)
    t = Base.metadata.tables['qos_profile']
    with hss.begin() as c:
        c.execute(update(t).where(t.c.id == 5).values(five_qi=3))
        c.execute(Base.metadata.tables['udr_journal_clock'].delete())
    with pytest.raises(tool.MigrationError):
        run(hss, udr, pcf)
    with hss.connect() as c:  # the run did not refill the emptied table
        assert c.execute(select(Base.metadata.tables['udr_journal_clock'])).fetchall() == []


def test_unknown_source_column_stops(hss, tmp_path):
    udr, pcf = make_sources(tmp_path)
    c = sqlite3.connect(pcf)
    c.execute('ALTER TABLE pcf_meta ADD COLUMN surprise TEXT')
    c.commit(); c.close()
    with pytest.raises(tool.MigrationError, match='surprise'):
        run(hss, udr, pcf)


def test_rows_only_in_the_write_ahead_log_are_migrated(hss, tmp_path):
    """A PCF that stopped without a checkpoint leaves committed rows in -wal."""
    udr, pcf = make_sources(tmp_path)
    writer = sqlite3.connect(pcf)
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute('PRAGMA wal_autocheckpoint=0')
    writer.execute("INSERT INTO pcf_meta VALUES('only_in_wal','yes')")
    writer.commit()  # committed, still open: the row is only in pcf.db-wal
    wal = Path(str(pcf) + '-wal')
    assert wal.stat().st_size > 0
    before = (sha(pcf), sha(wal))
    try:
        assert status(run(hss, udr, pcf))['pcf_meta'] == 'copied'
        # Compare while the writer is open: closing the last connection is
        # what checkpoints the log into pcf.db and removes pcf.db-wal.
        assert (sha(pcf), sha(wal)) == before
    finally:
        writer.close()
    with hss.connect() as c:
        t = Base.metadata.tables['pcf_meta']
        assert c.execute(select(t.c.value).where(t.c.key == 'only_in_wal')).scalar() == 'yes'
