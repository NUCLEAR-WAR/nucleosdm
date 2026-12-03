# Copyright 2025 sysmocom - s.f.m.c. GmbH <info@sysmocom.de>
# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest
from database import Database
from logtool import LogTool
from pyhss_config import config

top_dir = Path(Path(__file__) / "../..").resolve()
test_db = os.path.join(top_dir, "tests/.pyhss_test_database_upgrade.db")


def sqlite_dump_table_with_sorted_columns(lines):
    assert len(lines) > 2
    assert lines[-1] == ");"

    start = lines[0]
    end = lines[-1]

    columns_and_keys = " ".join(lines[1:-1])

    # Replace commas inside paranethesis first
    marker = "|"
    assert marker not in columns_and_keys
    for p in re.findall(r"\(.*?\)", columns_and_keys):
        columns_and_keys = columns_and_keys.replace(p, p.replace(",", marker))

    lines = columns_and_keys.split(",")
    columns = []
    keys = []

    for line in lines:
        line = line.replace(marker, ",").strip() + ","
        word = line.split(" ")[0]
        if word in ["UNIQUE", "FOREIGN", "PRIMARY"]:
            keys += [f"\t{line}"]
        else:
            columns += [f"\t{line}"]

    ret = [start]
    ret += sorted(columns)
    ret += keys
    ret[-1] = ret[-1].rstrip(",")
    ret += [end]
    return ret


def sqlite_dump(tmpdir):
    conn = sqlite3.connect(test_db)

    ret_sql = ""
    for cmd in conn.iterdump():
        lines = cmd.split("\n")

        if cmd.startswith("INSERT INTO "):
            continue

        if cmd.startswith("CREATE TABLE "):
            lines = sqlite_dump_table_with_sorted_columns(lines)

        for line in lines:
            ret_sql += f"{line.rstrip()}\n"

    conn.close()

    ret_path = os.path.join(tmpdir, "current_db.sql")
    with open(ret_path, "w") as f:
        f.write(ret_sql)

    return ret_sql, ret_path


def sqlite_dump_and_compare_with_latest(tmpdir):
    latest_path = os.path.join(top_dir, "tests/db_schema/latest.sql")
    with open(latest_path) as f:
        latest_sql = f.read()

    current_sql, current_path = sqlite_dump(tmpdir)

    if current_sql != latest_sql:
        subprocess.run(
            ["git", "diff", "--no-index", "--color=always", latest_path, current_path],
            check=False,
        )
        print()
        print("ERROR: The database schema has changed. Please add upgrade logic as described here:")
        print("https://github.com/nickvsnetworking/pyhss/blob/master/docs/databases.md")
        print()
        raise RuntimeError("sqlite_dump_and_compare_with_latest failed")


def sqlite_import(sql_file):
    if os.path.exists(test_db):
        os.unlink(test_db)

    conn = sqlite3.connect(test_db)
    with open(os.path.join(top_dir, "tests/db_schema", sql_file)) as f:
        sql_script = f.read()
    conn.executescript(sql_script)
    conn.close()


def test_sqlite_new_db(tmpdir, monkeypatch):
    if os.path.exists(test_db):
        os.unlink(test_db)

    monkeypatch.setitem(config["database"], "database", test_db)
    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()

    sqlite_dump_and_compare_with_latest(tmpdir)


def test_sqlite_upgrade_from_1_0_1(tmpdir, monkeypatch):
    monkeypatch.setitem(config["database"], "database", test_db)
    sqlite_import("20240125_release_1.0.1.sql")

    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()

    sqlite_dump_and_compare_with_latest(tmpdir)


def test_sqlite_unsupported_1_0_0(tmpdir, monkeypatch):
    monkeypatch.setitem(config["database"], "database", test_db)
    sqlite_import("20231009_release_1.0.0.sql")

    with pytest.raises(SystemExit) as e:
        Database(LogTool(config), main_service=True)
    assert e.value.code == 20


def add_legacy_5g_tables(rows=False):
    """Tables that version 1 code (commit e20924c) created on a new database:
    unused, and qos_profile with other columns than the PCF table."""
    conn = sqlite3.connect(test_db)
    conn.executescript(
        "CREATE TABLE fiveg_slice (subscriber_id INTEGER NOT NULL, sst INTEGER NOT NULL,"
        " sd VARCHAR(6) NOT NULL, is_default BOOLEAN NOT NULL, PRIMARY KEY (subscriber_id, sst, sd));"
        "CREATE TABLE qos_profile (id INTEGER NOT NULL, reference VARCHAR(128) NOT NULL,"
        " five_qi INTEGER NOT NULL, enabled BOOLEAN NOT NULL, PRIMARY KEY (id), UNIQUE (reference));"
    )
    if rows:
        conn.execute("INSERT INTO qos_profile (id, reference, five_qi, enabled) VALUES (1, 'voice', 1, 1)")
    conn.commit()
    conn.close()


def test_sqlite_upgrade_replaces_empty_legacy_5g_tables(tmpdir, monkeypatch):
    monkeypatch.setitem(config["database"], "database", test_db)
    sqlite_import("20240125_release_1.0.1.sql")
    add_legacy_5g_tables()

    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()

    sqlite_dump_and_compare_with_latest(tmpdir)


def test_sqlite_upgrade_keeps_legacy_5g_table_with_rows(tmpdir, monkeypatch):
    monkeypatch.setitem(config["database"], "database", test_db)
    sqlite_import("20240125_release_1.0.1.sql")
    add_legacy_5g_tables(rows=True)

    with pytest.raises(SystemExit) as e:
        Database(LogTool(config), main_service=True)
    assert e.value.code == 21

    conn = sqlite3.connect(test_db)
    assert conn.execute("SELECT reference FROM qos_profile").fetchall() == [("voice",)]
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='fiveg_slice'").fetchone() == (1,)
    conn.close()


# The unused October qos_profile: the PCF's column names, but booleans where
# the PCF stores text. Schema v2 compared only names and kept it.
OCTOBER_QOS_PROFILE = (
    "CREATE TABLE qos_profile (id INTEGER NOT NULL, reference VARCHAR(128) NOT NULL, five_qi INTEGER NOT NULL,"
    " priority_level INTEGER, five_qi_priority_level INTEGER, preempt_cap BOOLEAN NOT NULL,"
    " preempt_vuln BOOLEAN NOT NULL, enabled BOOLEAN NOT NULL, PRIMARY KEY (id), UNIQUE (reference));"
)


def test_sqlite_upgrade_replaces_legacy_table_with_the_same_column_names(tmpdir, monkeypatch):
    monkeypatch.setitem(config["database"], "database", test_db)
    sqlite_import("20240125_release_1.0.1.sql")
    conn = sqlite3.connect(test_db)
    conn.executescript(OCTOBER_QOS_PROFILE)
    conn.close()

    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()

    sqlite_dump_and_compare_with_latest(tmpdir)


def v2_database_with_october_qos_profile(rows=False):
    """The lab state: schema v2, pcc_rule with the v2 layout referencing an
    October qos_profile."""
    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()
    conn = sqlite3.connect(test_db)
    conn.executescript("DROP TABLE qos_profile;" + OCTOBER_QOS_PROFILE +
                       "DELETE FROM database_schema_version;"
                       "INSERT INTO database_schema_version (upgrade_id, comment) VALUES (1, 'test'), (2, 'test');")
    if rows:
        conn.execute("INSERT INTO qos_profile VALUES (1, 'qosVoNR', 1, 1, 20, 0, 0, 1)")
    conn.commit()
    conn.close()


def test_sqlite_v3_repairs_an_empty_october_qos_profile(tmpdir, monkeypatch):
    if os.path.exists(test_db):
        os.unlink(test_db)
    monkeypatch.setitem(config["database"], "database", test_db)
    v2_database_with_october_qos_profile()

    db = Database(LogTool(config), main_service=True)
    db.engine.dispose()

    sqlite_dump_and_compare_with_latest(tmpdir)
    conn = sqlite3.connect(test_db)
    assert conn.execute("SELECT MAX(upgrade_id) FROM database_schema_version").fetchone() == (3,)
    conn.close()


def test_sqlite_v3_keeps_an_october_qos_profile_with_rows(tmpdir, monkeypatch):
    if os.path.exists(test_db):
        os.unlink(test_db)
    monkeypatch.setitem(config["database"], "database", test_db)
    v2_database_with_october_qos_profile(rows=True)

    with pytest.raises(SystemExit) as e:
        Database(LogTool(config), main_service=True)
    assert e.value.code == 21

    conn = sqlite3.connect(test_db)
    assert conn.execute("SELECT reference, preempt_cap FROM qos_profile").fetchall() == [("qosVoNR", 0)]
    assert conn.execute("SELECT MAX(upgrade_id) FROM database_schema_version").fetchone() == (2,)
    conn.close()
