import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from wsgiref.simple_server import make_server

import pytest

from relaysill.db import Database
from relaysill.demo import feed, make_demo
from relaysill.ingest import load_config, sync

BASE = "2026-06-08T12:00:00Z"


@pytest.fixture
def database(tmp_path):
    db = Database(tmp_path / "desk.sqlite")
    db.migrate()
    return db


@pytest.fixture(scope="module")
def demo_sources():
    with TemporaryDirectory(prefix="relaysill-demo-") as folder:
        root = Path(folder) / "demo"
        holder = {}
        server = make_server("127.0.0.1", 0, lambda env, send: holder["app"](env, send))
        make_demo(root, BASE, server.server_port)
        holder["app"] = feed(root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield root, load_config(root / "sources.json")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


@pytest.fixture
def populated(database, demo_sources):
    for item in demo_sources[1]:
        assert sync(database, item)["caught_up"]
    return database


def csrf(client, name):
    from html.parser import HTMLParser

    class ReadToken(HTMLParser):
        value = None

        def handle_starttag(self, tag, attributes):
            values = dict(attributes)
            if tag == "input" and values.get("name") == "csrf" and values.get("type") == "hidden":
                self.value = values["value"]

    parser = ReadToken()
    parser.feed(client.get(name).get_data(as_text=True))
    assert parser.value
    return parser.value
