"""Exercise the installed wheel from outside the source tree."""

import http.cookiejar
import json
import re
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

from relaysill import accounts
from relaysill.db import Database


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def service(command, probe):
    with subprocess.Popen(command, stdout=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 8
            while True:
                try:
                    with build_opener().open(probe, timeout=1):
                        break
                except URLError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(0.05)
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    cli = str(Path(sys.executable).with_name("relaysill"))
    assert cli.startswith(sys.prefix)
    assert Path(accounts.__file__).is_relative_to(sys.prefix)
    with TemporaryDirectory(prefix="relaysill-wheel-smoke-") as temp:
        root = Path(temp)
        state = root / "state.sqlite"
        training = root / "training"
        feed_port = free_port()
        subprocess.run([cli, "demo-init", str(training), "--port", str(feed_port)], check=True)
        cmd = [cli, "--db", str(state)]
        subprocess.run([*cmd, "init"], check=True)
        with service(
            [cli, "demo-feed", str(training), "--port", str(feed_port)],
            f"http://127.0.0.1:{feed_port}/events",
        ):
            subprocess.run([*cmd, "sync", str(training / "sources.json")], check=True)
        subprocess.run([*cmd, "backup", str(root / "snapshot.sqlite")], check=True)
        restored = Database(root / "snapshot.sqlite")
        with restored.connect() as conn:
            assert conn.execute("SELECT count(*) FROM observations").fetchone()[0] == 22
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        password = secrets.token_urlsafe(20)
        accounts.add_user(Database(state), "pilot", "viewer", password)
        web_port = free_port()
        host = f"http://127.0.0.1:{web_port}"
        with service([*cmd, "serve", "--port", str(web_port)], host + "/signin"):
            client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
            with client.open(host + "/signin", timeout=5) as response:
                signin = response.read().decode()
            csrf = re.search(r'name="csrf" value="([A-Za-z0-9_-]+)"', signin)[1]
            form = urlencode({"name": "pilot", "password": password, "csrf": csrf}).encode()
            with client.open(host + "/signin", data=form, timeout=5) as response:
                assert "Exception queue" in response.read().decode()
            with client.open(host + "/api/alerts", timeout=5) as response:
                data = json.load(response)
            assert data["total"] == 7
            assert any(alert["key"] == "supplier:hazel" for alert in data["alerts"])
    print("Installed wheel passed the real feed, sync, backup, sign-in and alert smoke test.")


if __name__ == "__main__":
    main()
