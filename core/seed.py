"""Rebuild the first business and its login when the database is empty (a test host that loses its disk on restart).

The config comes from config/businesses/<biz_id>.json in the repo. The login and the WhatsApp phone number ID come
from environment variables, so no secret is in the repo. Nothing happens unless VYAPO_SEED_BIZ_ID is set, and
nothing is changed once the business and user exist.
"""
import json
import os

from core import auth, businesses
from core.config import ROOT


def seed_from_env(conn) -> list[str]:
    biz_id = os.getenv("VYAPO_SEED_BIZ_ID", "").strip()
    if not biz_id:
        return []
    done = []
    path = ROOT / "config" / "businesses" / f"{biz_id}.json"
    if not path.is_file():
        raise RuntimeError(f"VYAPO_SEED_BIZ_ID={biz_id}: no config file at config/businesses/{biz_id}.json")
    if conn.execute("SELECT 1 FROM businesses WHERE biz_id = ?", (biz_id,)).fetchone() is None:
        # Web chat needs no WhatsApp number. A placeholder no Meta webhook can carry keeps the column unique.
        phone_number_id = os.getenv("VYAPO_SEED_PHONE_NUMBER_ID", "").strip() or f"pending-{biz_id}"
        pack_id = os.getenv("VYAPO_SEED_PACK", "").strip()
        if not pack_id:
            raise RuntimeError("VYAPO_SEED_PACK is required to create the business")
        config = json.loads(path.read_text())
        name = os.getenv("VYAPO_SEED_BIZ_NAME") or config.get("pack", {}).get("business", {}).get("name") or biz_id
        businesses.create_business(conn, biz_id, name, pack_id, phone_number_id, config)
        done.append(f"business {biz_id}")
    username = os.getenv("VYAPO_SEED_ADMIN_USERNAME", "").strip()
    if username and conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
        password = os.getenv("VYAPO_SEED_ADMIN_PASSWORD", "")
        if not password:
            raise RuntimeError("VYAPO_SEED_ADMIN_PASSWORD is required to create the admin login")
        auth.create_user(conn, username, password, "admin", biz_id)
        done.append(f"user {username}")
    return done
