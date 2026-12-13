import argparse
import getpass
import json
import logging
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from waitress import serve

from .accounts import add_user, disable_user
from .db import Database
from .demo import feed, make_demo
from .ingest import SourceFailure, load_config, sync
from .web import app_for


def main(argv=None):
    parser = argparse.ArgumentParser(prog="relaysill")
    parser.add_argument("--db", type=Path, default=Path("relaysill.sqlite"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    account = sub.add_parser("user-add")
    account.add_argument("name")
    account.add_argument("role", choices=("viewer", "analyst", "approver", "admin"))
    disable = sub.add_parser("user-disable")
    disable.add_argument("name")
    service = sub.add_parser("serve")
    service.add_argument("--port", type=int, default=8021)
    service.add_argument("--secure-cookie", action="store_true")
    service.add_argument("--host-header", action="append", default=[])
    ingest = sub.add_parser("sync")
    ingest.add_argument("config", type=Path)
    ingest.add_argument("--interval", type=int, default=0)
    backup = sub.add_parser("backup")
    backup.add_argument("destination", type=Path)
    demo = sub.add_parser("demo-init")
    demo.add_argument("directory", type=Path)
    demo.add_argument("--base")
    demo.add_argument("--port", type=int, default=8022)
    fixture = sub.add_parser("demo-feed")
    fixture.add_argument("directory", type=Path)
    fixture.add_argument("--port", type=int, default=8022)
    args = parser.parse_args(argv)
    if hasattr(args, "port") and not 1024 <= args.port <= 65535:
        parser.error("choose a port between 1024 and 65535")
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s", level=logging.INFO)
    try:
        if args.command == "demo-init":
            make_demo(args.directory, args.base, args.port)
            return 0
        if args.command == "demo-feed":
            serve(
                feed(args.directory),
                host="127.0.0.1",
                port=args.port,
                threads=2,
                max_request_body_size=8_192,
                clear_untrusted_proxy_headers=True,
            )
            return 0
        db = Database(args.db)
        if args.command == "init":
            db.migrate()
            return 0
        if not db.path.is_file():
            raise ValueError("initialize the target database first")
        if args.command == "user-add":
            if not sys.stdin.isatty():
                raise ValueError("run user-add from a terminal")
            password = getpass.getpass("New password: ")
            if password != getpass.getpass("Confirm password: "):
                raise ValueError("passwords differ")
            add_user(db, args.name, args.role, password)
        elif args.command == "user-disable":
            disable_user(db, args.name)
        elif args.command == "sync":
            if not 0 <= args.interval <= 3600 or args.interval and args.interval < 5:
                raise ValueError(
                    "use an interval in seconds from 5 to 3600, or 0 for a single pass"
                )
            config = load_config(args.config)
            while True:
                failure = False
                for source in config:
                    try:
                        report = sync(db, source)
                        print(json.dumps({"source": source.name, **report}), flush=True)
                    except SourceFailure as exc:
                        failure = True
                        print(
                            json.dumps({"source": source.name, "error": str(exc)}),
                            file=sys.stderr,
                            flush=True,
                        )
                if not args.interval:
                    return 1 if failure else 0
                time.sleep(args.interval)
        elif args.command == "serve":
            hosts = tuple(args.host_header) or ("127.0.0.1",)
            serve(
                app_for(db, secure=args.secure_cookie, hosts=hosts),
                host="127.0.0.1",
                port=args.port,
                clear_untrusted_proxy_headers=True,
                threads=4,
                connection_limit=64,
                max_request_body_size=8_192,
                max_request_header_size=16_384,
                channel_timeout=30,
                expose_tracebacks=False,
            )
        elif args.command == "backup":
            # Preserve the final path component so an existing symlink cannot be followed.
            target = args.destination.absolute()
            with NamedTemporaryFile(dir=target.parent, prefix=".relaysill-backup-") as temporary:
                with (
                    closing(sqlite3.connect(db.path.as_uri() + "?mode=ro", uri=True)) as existing,
                    closing(sqlite3.connect(temporary.name)) as copy,
                ):
                    existing.backup(copy)
                    if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("backup did not pass SQLite integrity check")
                os.link(temporary.name, target)
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, sqlite3.Error):
            print(
                f"Database error: {getattr(exc, 'sqlite_errorname', type(exc).__name__)}",
                file=sys.stderr,
            )
        elif isinstance(exc, OSError):
            print(
                f"Filesystem or service error: {exc.strerror or type(exc).__name__}",
                file=sys.stderr,
            )
        else:
            print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
