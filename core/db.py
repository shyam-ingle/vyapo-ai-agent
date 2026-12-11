"""Database access for both backends: local SQLite and Postgres (Supabase).

Application code writes SQLite-style SQL (`?` placeholders, INSERT OR IGNORE, cursor.lastrowid). `PgConnection`
translates that for Postgres, so the data layer stays the same. Which backend is live is decided by USE_LOCAL_DB
alone (false = Supabase), read once at startup; there is no switching while the app runs.
"""
import atexit
import re
import sqlite3
import threading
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


# ── Postgres connection pool ────────────────────────────────────────
# Opening a connection to Supabase costs several round trips and kilobytes, so connections are kept and reused.
# A turn holds its connection while the model writes, so the pool must be larger than the number of turns that run
# at once. Supabase's free session pooler allows about 15; this leaves room for the CLI and the dashboard.
POOL_MIN, POOL_MAX = 1, 10
_pools: dict = {}
_pools_lock = threading.Lock()


def _pool(url: str):
    with _pools_lock:
        if url not in _pools:
            from psycopg_pool import ConnectionPool  # only needed when Supabase is used
            _pools[url] = ConnectionPool(
                url, min_size=POOL_MIN, max_size=POOL_MAX, timeout=10, open=True,
                check=ConnectionPool.check_connection,      # replace a connection Supabase has dropped
                # prepare_threshold=None: safe behind Supabase's transaction pooler as well as the session pooler.
                kwargs={"row_factory": _row_factory, "connect_timeout": 10, "prepare_threshold": None})
        return _pools[url]


def close_pools() -> None:
    with _pools_lock:
        while _pools:
            _pools.popitem()[1].close()


atexit.register(close_pools)


class PgConnection:
    """The few sqlite3.Connection methods the app uses, on a pooled psycopg connection.

    `release()` hands the pooled connection back before a slow outside call (the model, WhatsApp). The next query
    borrows one again by itself."""
    def __init__(self, url: str):
        self.target = url
        self._pool = _pool(url)
        self._closed = False
        self._conn = self._pool.getconn()

    def _raw(self):
        if self._closed:
            raise RuntimeError("the database connection is closed")
        if self._conn is None:
            self._conn = self._pool.getconn()
        return self._conn

    def execute(self, sql: str, params=()):
        sql, returning = translate(sql)
        cur = self._raw().cursor()
        cur.execute(sql, tuple(int(p) if isinstance(p, bool) else p for p in params))
        return PgCursor(cur, returning)

    def executescript(self, sql: str) -> None:
        self._raw().cursor().execute(sql)  # no parameters: several statements are allowed

    def commit(self) -> None:
        if self._conn is not None:
            self._conn.commit()

    def rollback(self) -> None:
        if self._conn is not None:
            self._conn.rollback()

    def release(self) -> None:
        """Call only when nothing is waiting to be committed: anything uncommitted is rolled back."""
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001  a broken connection: the pool throws it away
            pass
        self._pool.putconn(conn)

    def close(self) -> None:
        self.release()
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        # Like sqlite3: commit on success, roll back on error, and leave the connection open.
        self.rollback() if exc_type else self.commit()
        return False


def make_read_only(conn) -> None:
    """Refuse writes from here on: for the whole SQLite connection, or the current Postgres transaction."""
    conn.execute("SET TRANSACTION READ ONLY" if isinstance(conn, PgConnection) else "PRAGMA query_only = ON")


# ── connect and migrate ─────────────────────────────────────────────
class SqliteConnection(sqlite3.Connection):
    target = ""       # which database this is, so caches never mix two of them

    def release(self) -> None:
        """Nothing to hand back: a local file connection is not shared. Same method as PgConnection."""


def connect(target: str):
    """target is a SQLite file path, or a postgres:// URL."""
    if is_postgres(target):
        return PgConnection(target)
    # One connection serves one request, used by one thread at a time, but FastAPI may open it in a
    # different worker thread than the one that runs the endpoint.
    conn = sqlite3.connect(target, timeout=10, check_same_thread=False, factory=SqliteConnection)
    conn.target = str(target)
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
