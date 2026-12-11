"""Local setup: python -m core.cli init-db | hash-password | add-business | set-config | set-phone-number-id | add-user | sheets-setup | sheets-sync | feedback-export"""
import argparse
import getpass
import json
import os
from pathlib import Path

from core import auth, businesses, feedback, sheets
from core.config import ROOT, Settings
from core.db import active_backend, connect_for, migrate


def main() -> None:
    p = argparse.ArgumentParser(prog="core.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    sub.add_parser("hash-password", help="make the value for SUPER_ADMIN_PASSWORD_HASH (asks for the password)")
    b = sub.add_parser("add-business")
    b.add_argument("--biz-id", required=True)
    b.add_argument("--name", required=True)
    b.add_argument("--pack", required=True)
    b.add_argument("--phone-number-id", required=True)
    b.add_argument("--config", required=True, help="path to a business config JSON file")
    c = sub.add_parser("set-config", help="save a new config version")
    c.add_argument("--biz-id", required=True)
    c.add_argument("--config", required=True)
    sub.add_parser("sheets-setup", help="create or restyle the business's Google Sheet tab").add_argument("--biz-id", required=True)
    sub.add_parser("sheets-sync", help="add every listed lead to the Google Sheet, then update changed ones").add_argument("--biz-id", required=True)
    f = sub.add_parser("feedback-export", help="gather masked data for the feedback review (reads only)")
    f.add_argument("--since", help="ISO date; default: since the last run that has a report")
    n = sub.add_parser("set-phone-number-id")
    n.add_argument("--biz-id", required=True)
    n.add_argument("--phone-number-id", required=True)
    u = sub.add_parser("add-user", help="create the login for a business")
    u.add_argument("--username", required=True)
    u.add_argument("--biz-id", required=True)
    args = p.parse_args()

    settings = Settings.from_env()
    if args.cmd == "hash-password":
        password = getpass.getpass("Super admin password (min 8 characters): ")
        if len(password) < 8:
            p.error("password must be at least 8 characters")
        if getpass.getpass("Again: ") != password:
            p.error("passwords differ")
        print(auth.hash_password(password))
        return
    conn = connect_for(settings)
    print("database:", active_backend(settings))
    if args.cmd == "init-db":
        print("applied:", migrate(conn) or "nothing new")
    elif args.cmd == "feedback-export":
        folder = feedback.export(conn, Path(ROOT) / "feedback", args.since)
        print("written:", folder)
    elif args.cmd == "set-config":
        with open(args.config) as f:
            print("saved config version", businesses.set_config(conn, args.biz_id, json.load(f)))
    elif args.cmd in ("sheets-setup", "sheets-sync"):
        cfg = businesses.get_config(conn, args.biz_id)[1].sheets
        sender = sheets.SheetsSender()
        if not cfg:
            raise SystemExit("this business has no `sheets` config")
        if not sender.available():
            raise SystemExit("no Google key: set GOOGLE_SHEETS_CREDENTIALS_JSON, or put google-credentials.json in the repo folder")
        try:
            if args.cmd == "sheets-setup":
                sender.setup(cfg, sheets.titles(cfg), force=True)
                print("sheet set up")
            else:
                print("rows queued:", sheets.queue_all(conn, args.biz_id))
                total = 0
                while sheets._owed(conn, args.biz_id):
                    done = sheets.send_pending(conn, sender, args.biz_id)
                    if not done:
                        raise SystemExit(f"stopped after {total} rows: see the log or `sheet_sync.error`")
                    total += done
                print("rows written:", total)
        except sheets.SheetsError as exc:
            raise SystemExit(f"Google refused: {exc}")
    elif args.cmd == "add-user":
        password = os.getenv("VYAPO_NEW_PASSWORD") or getpass.getpass("Password (min 8 characters): ")
        auth.create_user(conn, args.username, password, "admin", args.biz_id)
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
