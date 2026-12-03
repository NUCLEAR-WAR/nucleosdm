# Copyright 2026 PyHSS contributors
# Copyright 2026 NUCLEAR-WAR and NucleoSDM contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Copy the SQLite data of pyhss_udr (5g.db) and pyhss_pcf (pcf.db) into the
HSS database (schema version 2), without data loss.

- All writes happen in one transaction. Before commit, every table is checked:
  same row count and same checksum over the normalised rows in source and
  target. Any difference rolls everything back.
- A target table that already holds exactly the source data is skipped, so a
  second run changes nothing. A target table that holds anything else stops
  the run before the first write.
- The SQLite files are never opened: the tool reads a temporary copy that
  includes the -wal file, so committed data still in the write-ahead log is
  migrated too. An integrity check of the copy must pass.
- --dry-run performs every check and writes nothing.

Usage:
  NUCLEOSDM_CONFIG=/path/config.yaml python tools/migrate_5g_sqlite.py \\
      --udr-db /var/lib/pyhss-udr/5g.db --pcf-db /var/lib/pyhss-pcf/pcf.db [--dry-run]
"""
import argparse
import datetime
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import sqlalchemy
from sqlalchemy import func, select

from databaseSchema import DatabaseSchema, table_matches_model

# Source tables of each service, in an order that satisfies foreign keys.
UDR_TABLES = (
    'udr_schema_version', 'udr_5g_slice', 'udr_5g_slice_apn', 'udr_5g_amf_registration',
    'udr_5g_smf_registration', 'udr_auth_event_dedup', 'udr_data_subscriptions',
    'udr_notify_outbox', 'udr_resource_subscriptions', 'udr_resource_outbox',
    'udr_json_resources', 'udr_resource_journal', 'udr_resource_versions', 'udr_journal_clock',
)
PCF_TABLES = (
    'qos_profile', 'pcc_rule', 'dnn_pcc_rule', 'sm_policy_association', 'app_session',
    'pcf_meta', 'callback_outbox', 'spending_subscription', 'policy_association',
    'policy_audit', 'request_dedup',
)

class MigrationError(Exception):
    pass


def normalise(value):
    """One canonical text form per value, identical for SQLite and the target."""
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return 'b:' + bytes(value).hex()
    if isinstance(value, bool):
        return 'i:' + str(int(value))
    if isinstance(value, int):
        return 'i:' + str(value)
    if isinstance(value, float):
        return 'f:' + repr(value)
    if isinstance(value, datetime.datetime):
        return 't:' + value.strftime('%Y-%m-%d %H:%M:%S.%f')
    if isinstance(value, str):
        return 's:' + value
    return 'x:' + str(value)


def parse_timestamp(value):
    """SQLite CURRENT_TIMESTAMP text (UTC) to a naive UTC datetime."""
    if value is None or isinstance(value, datetime.datetime):
        return value
    text = str(value).strip().replace('T', ' ').rstrip('Z')
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError as error:
        raise MigrationError(f'Unreadable timestamp {value!r}') from error


def checksum(rows):
    digest = hashlib.sha256()
    for row in sorted(json.dumps([normalise(v) for v in row]) for row in rows):
        digest.update(row.encode())
        digest.update(b'\n')
    return digest.hexdigest()


def snapshot(path, workdir):
    """Copy a SQLite file with its -wal and -shm files. Opening the copy
    replays committed transactions that are still only in the write-ahead
    log; the original files are never opened."""
    source = Path(path)
    copy = Path(workdir) / source.name
    for suffix in ('', '-wal', '-shm'):
        part = Path(str(source) + suffix)
        if part.exists():
            shutil.copy2(part, str(copy) + suffix)
    conn = sqlite3.connect(copy)
    try:
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise MigrationError(f'{path} failed the SQLite integrity check')
    finally:
        conn.close()
    return copy


def source_rows(path, name, target):
    """Rows of one SQLite table, converted to the target's column types."""
    conn = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
            return None, None
        cursor = conn.execute(f'SELECT * FROM "{name}"')
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
    finally:
        conn.close()
    known = {c.name for c in target.columns}
    unknown = [c for c in columns if c not in known]
    if unknown:
        raise MigrationError(f'{path}:{name} has columns the HSS schema does not know: {unknown}')
    casts = [coercion(target.columns[c].type) for c in columns]
    return columns, [tuple(cast(value) for cast, value in zip(casts, row)) for row in rows]


def coercion(column_type):
    """SQLite stores a value by its own type, whatever the column says. Bring
    each value to the Python type the target column returns."""
    def keep(value):
        return value
    if isinstance(column_type, sqlalchemy.DateTime):
        return parse_timestamp
    if isinstance(column_type, (sqlalchemy.Float, sqlalchemy.Double)):
        return lambda v: None if v is None else float(v)
    if isinstance(column_type, sqlalchemy.Integer):
        return lambda v: None if v is None else int(v)
    if isinstance(column_type, sqlalchemy.LargeBinary):
        return lambda v: None if v is None else (v.encode() if isinstance(v, str) else bytes(v))
    if isinstance(column_type, (sqlalchemy.String, sqlalchemy.Text)):
        return lambda v: v if v is None or isinstance(v, str) else (bytes(v).decode() if isinstance(v, (bytes, bytearray, memoryview)) else str(v))
    return keep


def target_rows(conn, table, columns):
    return [tuple(r) for r in conn.execute(select(*[table.c[c] for c in columns]))]


def reset_sequence(conn, table):
    """PostgreSQL sequences do not follow explicit ids; MySQL and SQLite do."""
    if conn.dialect.name != 'postgresql':
        return
    keys = list(table.primary_key.columns)
    if len(keys) == 1 and isinstance(keys[0].type, sqlalchemy.Integer) and keys[0].autoincrement is not False:
        for column in keys:
            conn.execute(sqlalchemy.text(
                f"SELECT setval(pg_get_serial_sequence('{table.name}', '{column.name}'),"
                f" COALESCE((SELECT MAX({column.name}) FROM {table.name}), 1))"))


def migrate(engine, metadata, sources, dry_run=False, log=print):
    """sources: list of (path, tables). Returns a report per table."""
    report = []
    with engine.connect() as conn:
        version = conn.execute(sqlalchemy.text('SELECT MAX(upgrade_id) FROM database_schema_version')).scalar()
        if (version or 0) < 3:
            raise MigrationError(f'HSS database schema is version {version}; start the HSS once to upgrade it to 3')
        inspector = sqlalchemy.inspect(conn)
        for path, tables in sources:
            if path is None:
                continue
            for name in tables:
                if not table_matches_model(inspector, metadata.tables[name], name):
                    raise MigrationError(f'{name} in the HSS database does not have the schema v3 layout; nothing was written')
        plan = []
        workdir = tempfile.TemporaryDirectory(prefix='pyhss-migrate-')
        for original, tables in sources:
            if original is None:
                continue
            if not Path(original).is_file():
                raise MigrationError(f'{original} does not exist')
            path = snapshot(original, tempfile.mkdtemp(dir=workdir.name))
            for name in tables:
                table = metadata.tables[name]
                columns, rows = source_rows(path, name, table)
                if columns is None:
                    report.append({'source': str(original), 'table': name, 'status': 'not_in_source'})
                    continue
                existing = target_rows(conn, table, columns)
                if existing and checksum(existing) == checksum(rows) and len(existing) == len(rows):
                    report.append({'source': str(original), 'table': name, 'status': 'already_migrated', 'rows': len(rows)})
                    continue
                if existing:
                    raise MigrationError(
                        f'{name} already holds {len(existing)} rows that differ from {original}; nothing was written')
                plan.append((original, table, columns, rows))
        conn.rollback()  # end the read transaction before the write transaction
        if dry_run:
            for path, table, columns, rows in plan:
                report.append({'source': str(path), 'table': table.name, 'status': 'would_copy', 'rows': len(rows)})
            return report
        with conn.begin():
            for path, table, columns, rows in plan:
                if rows:
                    conn.execute(table.insert(), [dict(zip(columns, row)) for row in rows])
                reset_sequence(conn, table)
                copied = target_rows(conn, table, columns)
                count = conn.execute(select(func.count()).select_from(table)).scalar()
                if count != len(rows) or checksum(copied) != checksum(rows):
                    raise MigrationError(f'{table.name}: verification failed after copy; everything rolled back')
                report.append({'source': str(path), 'table': table.name, 'status': 'copied',
                               'rows': len(rows), 'sha256': checksum(rows)})
                log(f'{table.name}: {len(rows)} rows copied and verified')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--udr-db', help='pyhss_udr extension database, usually /var/lib/pyhss-udr/5g.db')
    parser.add_argument('--pcf-db', help='pyhss_pcf database, usually /var/lib/pyhss-pcf/pcf.db')
    parser.add_argument('--dry-run', action='store_true', help='check everything, write nothing')
    args = parser.parse_args()
    if not args.udr_db and not args.pcf_db:
        parser.error('give --udr-db, --pcf-db or both')
    from database import Base, Database
    from logtool import LogTool
    from nucleosdm_config import config
    db = Database(LogTool(config), main_service=False)
    if DatabaseSchema.latest < 3:
        raise SystemExit('This NucleoSDM has no schema version 3')
    try:
        report = migrate(db.engine, Base.metadata, [(args.udr_db, UDR_TABLES), (args.pcf_db, PCF_TABLES)], args.dry_run)
    except MigrationError as error:
        print(f'Migration stopped: {error}', file=sys.stderr)
        sys.exit(1)
    for line in report:
        print(json.dumps(line))
    print('dry run: nothing written' if args.dry_run else 'migration committed; the SQLite files are unchanged')


if __name__ == '__main__':
    main()
