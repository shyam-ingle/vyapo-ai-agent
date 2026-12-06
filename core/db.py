"""Database access for both backends: local SQLite and Postgres (Supabase).

Application code writes SQLite-style SQL (`?` placeholders, INSERT OR IGNORE, cursor.lastrowid). `PgConnection`
translates that for Postgres, so the data layer stays the same. Which backend is live is decided by USE_LOCAL_DB
alone (false = Supabase), read once at startup; there is no switching while the app runs.
"""
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
PG_MIGRATIONS_DIR = MIGRATIONS_DIR / "postgres"
BACKENDS = ("local", "supabase")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── which database is live ──────────────────────────────────────────
def active_backend(settings) -> str:
    """'local' (SQLite) or 'supabase' (Postgres), decided only by USE_LOCAL_DB at startup. False means Supabase."""
    return "local" if settings.use_local_db else "supabase"


def target_for(settings, backend: str) -> str:
    """The SQLite path or Postgres URL for a backend."""
    if backend == "supabase":
        if not settings.database_url:
            raise RuntimeError("USE_LOCAL_DB is false, so DATABASE_URL (Supabase) is required but is not set")
        return settings.database_url
    return settings.db_path


def connect_for(settings):
    """A connection to the database USE_LOCAL_DB selects."""
    return connect(target_for(settings, active_backend(settings)))


def is_postgres(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


# ── Postgres adapter ────────────────────────────────────────────────
# id column of each table that has one, so INSERT can give back lastrowid like SQLite does.
_PK = {"users": "user_id", "contacts": "contact_id", "conversations": "conversation_id", "messages": "message_id",
       "leads": "lead_id", "turn_traces": "trace_id", "webhook_audit": "audit_id"}
_INSERT_TABLE = re.compile(r"^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+(\w+)", re.IGNORECASE)


def translate(sql: str) -> tuple[str, str | None]:
    """SQLite-style SQL to Postgres. Returns the SQL and the id column it will RETURN, if any."""
    sql = sql.replace("%", "%%").replace("?", "%s")
    ignore = re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO", sql, re.IGNORECASE) is not None
    if ignore:
        sql = re.sub(r"^(\s*INSERT)\s+OR\s+IGNORE(\s+INTO)", r"\1\2", sql, count=1, flags=re.IGNORECASE)
        sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    returning = None
    m = _INSERT_TABLE.match(sql)
    if m and m.group(1).lower() in _PK and "RETURNING" not in sql.upper():
        returning = _PK[m.group(1).lower()]
        sql += f" RETURNING {returning}"
    return sql, returning


class Row(tuple):
    """A result row readable by position or by column name, like sqlite3.Row."""
    def __new__(cls, names, values):
        row = tuple.__new__(cls, values)
        row._names = names
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._names.index(key))
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(names, values)


class PgCursor:
    def __init__(self, cur, returning: str | None):
        self._cur = cur
        self.rowcount = cur.rowcount
        self.lastrowid = None
        if returning and cur.rowcount > 0:
            first = cur.fetchone()
            self.lastrowid = first[0] if first else None

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur)


class PgConnection:
    """The few sqlite3.Connection methods the app uses, on top of psycopg."""
    def __init__(self, url: str):
        import psycopg  # only needed when Supabase is used
        # prepare_threshold=None: safe behind Supabase's transaction pooler as well as the session pooler.
        self._conn = psycopg.connect(url, row_factory=_row_factory, connect_timeout=10, prepare_threshold=None)

    def execute(self, sql: str, params=()):
        sql, returning = translate(sql)
        cur = self._conn.cursor()
        cur.execute(sql, tuple(int(p) if isinstance(p, bool) else p for p in params))
        return PgCursor(cur, returning)

    def executescript(self, sql: str) -> None:
        self._conn.cursor().execute(sql)  # no parameters: several statements are allowed

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        # Like sqlite3: commit on success, roll back on error, and leave the connection open.
        self._conn.rollback() if exc_type else self._conn.commit()
        return False


# ── connect and migrate ─────────────────────────────────────────────
def connect(target: str):
    """target is a SQLite file path, or a postgres:// URL."""
    if is_postgres(target):
        return PgConnection(target)
    # One connection serves one request, used by one thread at a time, but FastAPI may open it in a
    # different worker thread than the one that runs the endpoint.
    conn = sqlite3.connect(target, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn) -> list[str]:
    """Apply the backend's migrations in name order, once each. Returns the names applied."""
    pg = isinstance(conn, PgConnection)
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    if pg:
        conn.execute("ALTER TABLE schema_migrations ENABLE ROW LEVEL SECURITY")
        conn.commit()
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted((PG_MIGRATIONS_DIR if pg else MIGRATIONS_DIR).glob("*.sql")):
        if path.name in done:
            continue
        conn.executescript(path.read_text())
        conn.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (?, ?)", (path.name, now()))
        conn.commit()
        if not pg:
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"Migration {path.name} left {len(broken)} broken foreign key(s)")
        applied.append(path.name)
    return applied
