"""Local setup: python -m core.cli init-db | add-business | set-config | set-phone-number-id | add-user"""
import argparse
import getpass
import json
import os

from core import auth, businesses
from core.config import Settings
from core.db import connect, migrate


def main() -> None:
    p = argparse.ArgumentParser(prog="core.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    b = sub.add_parser("add-business")
    b.add_argument("--biz-id", required=True)
    b.add_argument("--name", required=True)
    b.add_argument("--pack", required=True)
    b.add_argument("--phone-number-id", required=True)
    b.add_argument("--config", required=True, help="path to a business config JSON file")
    c = sub.add_parser("set-config", help="save a new config version")
    c.add_argument("--biz-id", required=True)
    c.add_argument("--config", required=True)
    n = sub.add_parser("set-phone-number-id")
    n.add_argument("--biz-id", required=True)
    n.add_argument("--phone-number-id", required=True)
    u = sub.add_parser("add-user", help="create the login for a business, or the super admin with --super")
    u.add_argument("--username", required=True)
    u.add_argument("--biz-id")
    u.add_argument("--super", action="store_true", dest="is_super")
    args = p.parse_args()

    conn = connect(Settings.from_env().db_path)
    if args.cmd == "init-db":
        print("applied:", migrate(conn) or "nothing new")
    elif args.cmd == "set-config":
        with open(args.config) as f:
            print("saved config version", businesses.set_config(conn, args.biz_id, json.load(f)))
    elif args.cmd == "add-user":
        if args.is_super == bool(args.biz_id):
            p.error("give either --biz-id or --super")
        password = os.getenv("VYAPO_NEW_PASSWORD") or getpass.getpass("Password (min 8 characters): ")
        auth.create_user(conn, args.username, password, "super_admin" if args.is_super else "admin", args.biz_id)
        print(f"created user {args.username}")
    elif args.cmd == "set-phone-number-id":
        businesses.set_phone_number_id(conn, args.biz_id, args.phone_number_id)
        print("updated")
    else:
        migrate(conn)
        with open(args.config) as f:
            config = json.load(f)
        businesses.create_business(conn, args.biz_id, args.name, args.pack, args.phone_number_id, config)
        print(f"created business {args.biz_id}")


if __name__ == "__main__":
    main()
