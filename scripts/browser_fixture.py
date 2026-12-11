import json
import os
import signal
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

from waitress import create_server

from relaysill.accounts import add_user
from relaysill.db import Database
from relaysill.demo import feed, make_demo
from relaysill.ingest import SourceFailure, load_config, sync
from relaysill.web import app_for


def run():
    with TemporaryDirectory(prefix="relaysill-browser-") as directory:
        root = Path(directory) / "demo"
        state = {}
        pull = make_server("127.0.0.1", 0, lambda env, send: state["feed"](env, send))
        make_demo(root, base=None, port=pull.server_port)
        state["feed"] = feed(root)
        api = threading.Thread(target=pull.serve_forever, daemon=True)
        api.start()
        try:
            db = Database(Path(directory) / "verification.sqlite")
            db.migrate()
            sources = load_config(root / "sources.json")
            for source in sources:
                sync(db, source)
            for name, role in (("lin", "analyst"), ("devon", "approver"), ("morgan", "admin")):
                add_user(db, name, role, os.environ["RELAYSILL_BROWSER_PASSWORD"])
        finally:
            pull.shutdown()
            pull.server_close()
            api.join(timeout=2)
        try:
            sync(db, sources[-1])
        except SourceFailure:
            # Stabilize a realistic degraded health condition for the browser check.
            pass
        desk = create_server(app_for(db), host="127.0.0.1", port=0, threads=4)
        try:
            print(json.dumps({"url": f"http://127.0.0.1:{desk.effective_port}"}), flush=True)
            desk.run()
        finally:
            desk.close()


def stop(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        run()
    except KeyboardInterrupt:
        pass
