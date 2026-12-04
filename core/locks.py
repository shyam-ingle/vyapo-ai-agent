"""One message at a time per conversation (single process).

When the app runs on more than one process, replace this with a Postgres advisory lock.
"""
import threading
from contextlib import contextmanager

_guard = threading.Lock()
_locks: dict[tuple[str, str], threading.Lock] = {}


@contextmanager
def conversation_lock(biz_id: str, phone: str):
    key = (biz_id, phone)
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        yield
