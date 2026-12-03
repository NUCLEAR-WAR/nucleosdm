# Copyright 2025 sysmocom - s.f.m.c. GmbH <info@sysmocom.de>
# SPDX-License-Identifier: AGPL-3.0-or-later
import datetime
import decimal
import sys
import time
import traceback

import sqlalchemy
from sqlalchemy.engine import Engine
from sqlalchemy_utils import create_database, database_exists


def _category(column_type):
    """Kind of value a column holds. Integer and boolean are one kind (MySQL
    stores booleans as TINYINT); float and decimal are one kind (a reflected
    MySQL DOUBLE reads as Decimal, the model's Double as float)."""
    try:
        python_type = column_type.python_type
    except NotImplementedError:
        return None
    for category, types in (
        ("integer", (int,)),
        ("real", (float, decimal.Decimal)),
        ("text", (str,)),
        ("bytes", (bytes,)),
        ("time", (datetime.datetime, datetime.date)),
    ):
        if issubclass(python_type, types):
            return category
    return None


def table_matches_model(inspector, model, name):
    """Same column names, and the same kind of value in every column: a column
    the model reads as text must not hold booleans or numbers."""
    if model is None:
        return False
    found = {column["name"]: column["type"] for column in inspector.get_columns(name)}
    if set(found) != {column.name for column in model.columns}:
        return False
    for column in model.columns:
        have, want = _category(found[column.name]), _category(column.type)
        if have is not None and want is not None and have != want:
            return False
    return True


class DatabaseSchema:
    latest = 3

    def __init__(self, logTool, base, engine: Engine, main_service: bool):
        self.logTool = logTool
        self.base = base
        self.engine = engine

        if not self.is_ready():
            if main_service:
                self.init_db()
            else:
                self.wait_until_ready()

    def table_exists(self, table):
        inspector = sqlalchemy.inspect(self.engine)
        return table in inspector.get_table_names()

    def column_exists(self, table, column):
        inspector = sqlalchemy.inspect(self.engine)
        columns = inspector.get_columns(table)

        for col in columns:
            if col["name"] == column:
                return True

        return False

    def get_version(self):
        ret = 0
        if not self.table_exists("database_schema_version"):
            return ret
        try:
            sql = """
                SELECT upgrade_id
                FROM database_schema_version
                ORDER BY upgrade_id DESC
                LIMIT 1
            """
            with self.engine.connect() as conn:
                result = conn.execute(sqlalchemy.text(sql)).fetchone()
                if result:
                    ret = result[0]
        except Exception:
            self.logTool.log(
                service="Database",
                level="warning",
                message=f"[lib/databaseSchema.py] [get_version] Unexpected error, handled: {traceback.format_exc()}",
            )
        return ret

    def execute(self, sql):
        with self.engine.connect() as conn:
            conn.execute(sqlalchemy.text(sql))
            conn.commit()

    def set_version(self, new_version):
        self.logTool.log(
            service="Database",
            level="info",
            message=f"New database schema version is {new_version}",
        )
        self.execute(f"""
            INSERT INTO database_schema_version (upgrade_id, comment)
            VALUES ({int(new_version)}, 'automatic upgrade from NucleoSDM')
        """)

    def is_ready(self):
        if not database_exists(self.engine.url):
            return False
        return self.get_version() == self.latest

    def wait_until_ready(self):
        self.logTool.log(
            service="Database",
            level="info",
            message="Waiting for the main service to prepare the database",
        )

        for i in range(100):
            time.sleep(0.2)
            if self.is_ready():
                return

        self.logTool.log(
            service="Database",
            level="error",
            message="Database did not get ready. Is nucleosdm_hss (hssService) running?",
        )
        sys.exit(10)

    def ensure_release_1_0_1_or_newer(self):
        expected = {
            "apn": [
                "nbiot",
                "nidd_scef_id",
                "nidd_scef_realm",
                "nidd_mechanism",
                "nidd_rds",
                "nidd_preferred_data_mode",
            ],
            "ims_subscriber": [
                "xcap_profile",
                "sh_template_path",
            ],
            "operation_log": [
                "roaming_rule_id",
                "roaming_network_id",
                "emergency_subscriber_id",
            ],
            "subscriber": [
                "roaming_enabled",
                "roaming_rule_list",
            ],
        }

        for table, columns in expected.items():
            for column in columns:
                if not self.column_exists(table, column):
                    self.logTool.log(
                        service="Database",
                        level="warning",
                        message=f"Database column missing: {table}.{column}",
                    )
                    self.logTool.log(
                        service="Database",
                        level="error",
                        message="Database schemas from before PyHSS 1.0.1 are not supported."
                        " Start with a new database or migrate manually:"
                        " https://github.com/nickvsnetworking/pyhss/blob/master/CHANGELOG.md#101---2024-01-23",
                    )
                    sys.exit(20)

    def init_db(self):
        # Create database if it does not exist
        if not database_exists(self.engine.url):
            self.logTool.log(
                service="Database",
                level="debug",
                message="Creating database",
            )
            create_database(self.engine.url)

        if not self.table_exists("subscriber"):
            # Assume completely empty database (either because it was just
            # created, or for mysql/postgresql an admin may create the database
            # first before an application accesses it with a different user)
            self.logTool.log(
                service="Database",
                level="debug",
                message="Initializing empty database",
            )
            self.base.metadata.create_all(self.engine)
            self.set_version(self.latest)
        else:
            version = self.get_version()
            self.logTool.log(
                service="Database",
                level="debug",
                message=f"Database already created (schema version: {version})",
            )
            if version > self.latest:
                self.logTool.log(
                    service="Database",
                    level="warning",
                    message=f"Database schema version {version} is higher than latest known version {self.latest}",
                )
            if version < self.latest:
                self.ensure_release_1_0_1_or_newer()
                self.upgrade_all()

    def upgrade_msg(self, new_version):
        self.logTool.log(
            service="Database",
            level="info",
            message=f"Upgrading database schema to version {new_version}",
        )

    def add_column(self, table, column, typename):
        if self.column_exists(table, column):
            return
        if typename == "DATETIME" and self.engine.name == "postgresql":
            # PostgreSQL doesn't have DATETIME:
            # https://www.postgresql.org/docs/current/datatype-datetime.html
            typename = "TIMESTAMP"

        self.execute(f"ALTER TABLE {table} ADD {column} {typename}")

    def upgrade_from_20240603_release_1_0_1(self):
        if self.get_version() >= 1:
            return
        self.upgrade_msg(1)
        self.base.metadata.tables["database_schema_version"].create(bind=self.engine)
        self.add_column("auc", "algo", "VARCHAR(20)")
        self.add_column("subscriber", "last_location_update_timestamp", "DATETIME")
        self.add_column("subscriber", "last_seen_cell_id", "VARCHAR(64)")
        self.add_column("subscriber", "last_seen_eci", "VARCHAR(64)")
        self.add_column("subscriber", "last_seen_enodeb_id", "VARCHAR(64)")
        self.add_column("subscriber", "last_seen_mcc", "VARCHAR(3)")
        self.add_column("subscriber", "last_seen_mnc", "VARCHAR(3)")
        self.add_column("subscriber", "last_seen_tac", "VARCHAR(64)")
        self.add_column("subscriber", "serving_msc", "VARCHAR(512)")
        self.add_column("subscriber", "serving_msc_timestamp", "DATETIME")
        self.add_column("subscriber", "serving_sgsn", "VARCHAR(512)")
        self.add_column("subscriber", "serving_sgsn_timestamp", "DATETIME")
        self.add_column("subscriber", "serving_vlr", "VARCHAR(512)")
        self.add_column("subscriber", "serving_vlr_timestamp", "DATETIME")
        self.set_version(1)

    # Tables of pyhss_udr and pyhss_pcf, moved from 5g.db and pcf.db into the
    # HSS database (schema v2).
    V2_TABLES = (
        "udr_schema_version",
        "udr_5g_slice",
        "udr_5g_slice_apn",
        "udr_5g_amf_registration",
        "udr_5g_smf_registration",
        "udr_auth_event_dedup",
        "udr_data_subscriptions",
        "udr_notify_outbox",
        "udr_resource_subscriptions",
        "udr_resource_outbox",
        "udr_json_resources",
        "udr_resource_journal",
        "udr_resource_versions",
        "udr_journal_clock",
        "sm_policy_association",
        "qos_profile",
        "pcc_rule",
        "dnn_pcc_rule",
        "app_session",
        "pcf_meta",
        "callback_outbox",
        "spending_subscription",
        "policy_association",
        "policy_audit",
        "request_dedup",
    )
    # Unused models that version 1 code could have created on a new database
    # (commit e20924c). Eight share a name with a v2 table but not its columns.
    LEGACY_V1_TABLES = (
        "fiveg_slice",
        "fiveg_slice_apn",
        "fiveg_amf_registration",
        "fiveg_smf_registration",
        "app_session",
        "dnn_pcc_rule",
        "pcc_rule",
        "qos_profile",
        "sm_policy_association",
        "pcf_meta",
        "callback_outbox",
        "spending_subscription",
    )

    def tables_to_replace(self, names):
        """Tables among names that are present but do not have the model's
        layout, plus every table that references one of them by foreign key
        (otherwise the drop fails). Fails, without changing anything, if one of
        them holds data."""
        inspector = sqlalchemy.inspect(self.engine)
        present = set(inspector.get_table_names())
        replace = {
            name
            for name in names
            if name in present and not table_matches_model(inspector, self.base.metadata.tables.get(name), name)
        }
        grown = True
        while grown:
            grown = False
            for name in sorted(present - replace):
                if any(fk.get("referred_table") in replace for fk in inspector.get_foreign_keys(name)):
                    replace.add(name)
                    grown = True
        for name in sorted(replace):
            with self.engine.connect() as conn:
                rows = conn.execute(sqlalchemy.text(f"SELECT COUNT(*) FROM {name}")).scalar()
            if rows:
                self.logTool.log(
                    service="Database",
                    level="error",
                    message=f"Schema upgrade: table {name} has {rows} rows in an outdated layout."
                    " The upgrade was not applied and the table is unchanged. Back it up, empty it, and start again.",
                )
                sys.exit(21)
        return sorted(replace)

    def replace_tables(self, names, create):
        replace = self.tables_to_replace(names)
        if replace:
            legacy = sqlalchemy.MetaData()
            legacy.reflect(bind=self.engine, only=replace)
            legacy.drop_all(bind=self.engine)  # ordered by foreign keys
            self.logTool.log(
                service="Database",
                level="info",
                message=f"Schema upgrade: replaced empty tables with an outdated layout {replace}",
            )
        tables = [self.base.metadata.tables[name] for name in create]
        self.base.metadata.create_all(self.engine, tables=tables, checkfirst=True)

    def upgrade_to_v2(self):
        if self.get_version() >= 2:
            return
        self.upgrade_msg(2)
        self.replace_tables(self.LEGACY_V1_TABLES, self.V2_TABLES)
        self.set_version(2)

    def upgrade_to_v3(self):
        """Version 2 compared only column names with the legacy tables. The
        unused October qos_profile has the PCF's column names but booleans
        where the PCF stores text, so it was kept. Compare types as well."""
        if self.get_version() >= 3:
            return
        self.upgrade_msg(3)
        self.replace_tables(self.V2_TABLES, self.V2_TABLES)
        self.set_version(3)

    def upgrade_all(self):
        self.upgrade_from_20240603_release_1_0_1()
        self.upgrade_to_v2()
        self.upgrade_to_v3()
