"""What /version reports: the code that is running and each active business's saved config version."""
import time

from core import __version__, commit
from core.db import connect_for

CACHE_SECONDS = 60   # the endpoint is public, so repeated calls must not each reach the database


class Version:
    def __init__(self, settings):
        self._settings = settings
        self._read_at = None
        self._configs = None

    def report(self) -> dict:
        if self._read_at is None or time.monotonic() - self._read_at >= CACHE_SECONDS:
            self._configs = self._read()
            self._read_at = time.monotonic()
        return {"version": __version__, "commit": commit(), "config_versions": self._configs}

    def _read(self) -> dict:
        conn = connect_for(self._settings)
        try:
            rows = conn.execute(
                "SELECT c.biz_id AS biz_id, MAX(c.version) AS v FROM business_configs c "
                "JOIN businesses b ON b.biz_id = c.biz_id WHERE b.status = 'active' GROUP BY c.biz_id"
            ).fetchall()
        finally:
            conn.close()
        return {r["biz_id"]: r["v"] for r in rows}
