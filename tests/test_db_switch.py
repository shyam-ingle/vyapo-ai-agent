"""The Postgres translation layer and the choice of database. No real Postgres or model is used."""
import dataclasses

import pytest

from core import db


# ── SQL translation ─────────────────────────────────────────────────
def test_placeholders_and_percent_signs():
    sql, ret = db.translate("SELECT * FROM businesses WHERE biz_id = ? AND name LIKE '50%'")
    assert sql == "SELECT * FROM businesses WHERE biz_id = %s AND name LIKE '50%%'" and ret is None


def test_insert_or_ignore_becomes_on_conflict_and_returns_the_id():
    sql, ret = db.translate("INSERT OR IGNORE INTO messages (biz_id, text) VALUES (?,?)")
    assert sql == "INSERT INTO messages (biz_id, text) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING message_id"
    assert ret == "message_id"


def test_upsert_keeps_its_conflict_clause_and_gets_returning():
    sql, ret = db.translate("INSERT INTO contacts (a) VALUES (?) ON CONFLICT (a) DO UPDATE SET a = excluded.a")
    assert sql.endswith("DO UPDATE SET a = excluded.a RETURNING contact_id") and ret == "contact_id"


def test_tables_without_an_id_column_get_no_returning():
    assert db.translate("INSERT INTO model_usage (biz_id) VALUES (?)")[1] is None
    assert db.translate("UPDATE leads SET version = version + 1 WHERE lead_id = ?")[1] is None


def test_no_sqlite_only_syntax_is_left_in_the_code():
    """Every SQL string in core/ must translate cleanly: nothing SQLite-only may survive."""
    import re
    from pathlib import Path
    bad = ("COLLATE NOCASE", "AUTOINCREMENT", "PRAGMA", "datetime(", "strftime(")
    for path in Path("core").glob("*.py"):
        text = path.read_text()
        if path.name == "db.py":
            continue
        for word in bad:
            assert word not in text, f"{path} uses {word}"


def test_row_reads_by_name_and_position():
    r = db.Row(["a", "b"], (1, "x"))
    assert r["a"] == 1 and r["b"] == "x" and r[0] == 1 and r[1] == "x"
    assert r.keys() == ["a", "b"] and dict(r) == {"a": 1, "b": "x"}


def test_postgres_migrations_match_the_sqlite_ones():
    sqlite = sorted(p.name for p in db.MIGRATIONS_DIR.glob("*.sql"))
    pg = sorted(p.name for p in db.PG_MIGRATIONS_DIR.glob("*.sql"))
    assert sqlite == pg


# ── which database is live: USE_LOCAL_DB only ───────────────────────
def test_use_local_db_decides(settings):
    assert db.active_backend(dataclasses.replace(settings, use_local_db=True)) == "local"
    assert db.active_backend(dataclasses.replace(settings, use_local_db=False)) == "supabase"


def test_use_local_db_parsing(monkeypatch):
    from core.config import Settings
    monkeypatch.delenv("USE_LOCAL_DB", raising=False)
    assert Settings.from_env().use_local_db is False          # default: Supabase
    monkeypatch.setenv("USE_LOCAL_DB", "TRUE")
    assert Settings.from_env().use_local_db is True
    monkeypatch.setenv("USE_LOCAL_DB", "false")
    assert Settings.from_env().use_local_db is False


def test_supabase_without_a_url_fails_loudly(settings):
    s = dataclasses.replace(settings, use_local_db=False, database_url="")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        db.connect_for(s)


def test_there_is_no_runtime_switch():
    from pathlib import Path
    assert not Path("core/dbswitch.py").exists()
    assert "/database" not in Path("core/admin_api.py").read_text()
