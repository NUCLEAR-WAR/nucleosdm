# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""table_matches_model with the column types MySQL/MariaDB reflection returns."""
from sqlalchemy.dialects import mysql
from database import Base
from databaseSchema import table_matches_model


class Inspector:
    def __init__(self, columns):
        self.columns = columns

    def get_columns(self, name):
        return [{"name": key, "type": value} for key, value in self.columns.items()]


# udr_data_subscriptions as MySQL reflects it after create_all.
REFLECTED = {
    "id": mysql.VARCHAR(255), "owner": mysql.VARCHAR(255), "request_json": mysql.MEDIUMTEXT(),
    "snapshots": mysql.MEDIUMTEXT(), "expiry": mysql.DOUBLE(), "consumer_type": mysql.VARCHAR(32),
    "journal_cursor": mysql.BIGINT(),
}


def test_reflected_mysql_double_matches_the_model():
    model = Base.metadata.tables["udr_data_subscriptions"]
    assert table_matches_model(Inspector(REFLECTED), model, model.name)


def test_number_where_the_model_has_text_does_not_match():
    model = Base.metadata.tables["udr_data_subscriptions"]
    assert not table_matches_model(Inspector(dict(REFLECTED, consumer_type=mysql.TINYINT(1))), model, model.name)


def test_october_qos_profile_does_not_match_but_tinyint_enabled_does():
    model = Base.metadata.tables["qos_profile"]
    october = {"id": mysql.INTEGER(), "reference": mysql.VARCHAR(128), "five_qi": mysql.INTEGER(),
               "priority_level": mysql.INTEGER(), "five_qi_priority_level": mysql.INTEGER(),
               "preempt_cap": mysql.TINYINT(1), "preempt_vuln": mysql.TINYINT(1), "enabled": mysql.TINYINT(1)}
    assert not table_matches_model(Inspector(october), model, model.name)
    v3 = dict(october, preempt_cap=mysql.VARCHAR(32), preempt_vuln=mysql.VARCHAR(32))
    assert table_matches_model(Inspector(v3), model, model.name)


def test_every_v2_table_matches_its_own_mysql_ddl():
    """Each model, compiled for MySQL and read back as reflection types, must match itself."""
    from databaseSchema import DatabaseSchema
    dialect = mysql.dialect()
    for name in DatabaseSchema.V2_TABLES:
        model = Base.metadata.tables[name]
        reflected = {}
        for column in model.columns:
            compiled = column.type.dialect_impl(dialect).compile(dialect=dialect)
            base = compiled.split("(")[0].strip().upper()
            reflected[column.name] = dialect.ischema_names[base.lower()]() if base.lower() in dialect.ischema_names else column.type
        assert table_matches_model(Inspector(reflected), model, name), name
