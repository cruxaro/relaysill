import json
import os
import sqlite3
import subprocess
import sys
from dataclasses import replace

import pytest
from conftest import BASE

from relaysill.ingest import (
    ConcurrentSync,
    Source,
    SourceFailure,
    commit_page,
    fetch,
    load_config,
    sync,
)
from relaysill.model import dump, parse_event, timestamp
from relaysill.risk import assess, snapshot


def test_real_adapters_resolve_replay_and_deduplicate(populated, demo_sources):
    db = populated
    with db.connect() as conn:
        current = snapshot(conn, BASE)
        inventory = current.entities["inventory"]["HX90/north-dc"]
        assert inventory.data["units"] == 30
        earlier_knowledge = snapshot(conn, BASE, 1)
        assert earlier_knowledge.entities["inventory"]["HX90/north-dc"].data["units"] == 50
        before_failure = snapshot(conn, "2026-06-07T23:00:00Z")
        assert before_failure.entities["supplier"]["hazel"].data["status"] == "ready"
        finance = snapshot(conn, BASE, restricted=True)
        assert finance.entities["finance"]["sales-ledger/INV-58313"].data["amount_minor"] == 246000
        assert "finance" not in current.entities
        assert conn.execute("SELECT sum(duplicates) FROM sources").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM observations").fetchone()[0] == 22
    current_alerts = {item.key: item for item in assess(current)}
    assert set(current_alerts) == {
        "order:SO-4812",
        "order:SO-4817",
        "order:SO-4826",
        "order:SO-4842",
        "supplier:hazel",
        "inventory:HX90/north-dc",
        "quality:BRKT-N4/north-dc",
    }
    assert current_alerts["supplier:hazel"].affected == ("SO-4817", "SO-4826")
    assert "30 of 50" in current_alerts["order:SO-4817"].detail
    assert current.entities["supplier"]["hazel"].receipt in current_alerts["order:SO-4817"].evidence
    for source in demo_sources[1]:
        assert sync(db, source)["accepted"] == 0


def test_page_rollback_and_conflict_quarantine(database, demo_sources, tmp_path):
    source = demo_sources[1][0]
    row = source_from_first_record(source)
    path = tmp_path / "warehouse.ndjson"
    path.write_bytes(row + row + row.replace(b'"units":50', b'"units":999') + b"bad\n")
    source = replace(source, target=str(path))

    def fail_before_checkpoint():
        raise RuntimeError("injected interruption")

    with pytest.raises(RuntimeError):
        sync(database, source, fault=fail_before_checkpoint)
    with database.connect() as conn:
        assert conn.execute("SELECT cursor FROM sources").fetchone()[0] == 0
        for table in ("observations", "quarantine"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    assert sync(database, source) == {
        "accepted": 1,
        "duplicates": 1,
        "quarantined": 2,
        "caught_up": True,
        "cursor": path.stat().st_size,
    }
    with database.connect() as conn:
        assert [x[0] for x in conn.execute("SELECT reason FROM quarantine ORDER BY position")] == [
            "event identity reused with different content",
            "invalid UTF-8 JSON",
        ]
    with pytest.raises(ConcurrentSync):
        commit_page(database, source, 0, fetch(source, 0))
    with pytest.raises(SourceFailure, match="contract changed"):
        sync(database, replace(source, rank=99))


def source_from_first_record(source):
    with open(source.target, "rb") as stream:
        return stream.readline()


def test_partial_file_disconnect_and_resume(database, tmp_path, demo_sources):
    source = demo_sources[1][0]
    row = source_from_first_record(source)
    target = tmp_path / "future.ndjson"
    source = replace(source, target=str(target))
    with pytest.raises(SourceFailure):
        sync(database, source)
    with database.connect() as conn:
        assert conn.execute("SELECT failure FROM sources").fetchone()[0]
    target.write_bytes(row[:-1])
    assert sync(database, source)["cursor"] == 0
    with target.open("ab") as stream:
        stream.write(b"\n")
    assert sync(database, source)["accepted"] == 1
    with database.connect() as conn:
        assert conn.execute("SELECT failure FROM sources").fetchone()[0] is None
    target.write_bytes(b"")
    with pytest.raises(SourceFailure, match="shorter"):
        sync(database, source)


def test_abrupt_process_exit_replays_same_page(database, demo_sources):
    source = demo_sources[1][0]
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os
import sys
from pathlib import Path
from relaysill.db import Database
from relaysill.ingest import load_config, sync
db = Database(Path(sys.argv[1]))
source = load_config(Path(sys.argv[2]))[0]
sync(db, source, fault=lambda: os._exit(73))
""",
            str(database.path),
            str(demo_sources[0] / "sources.json"),
        ],
        env=os.environ.copy(),
        check=False,
    )
    assert process.returncode == 73
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM observations").fetchone()[0] == 0
    assert sync(database, source)["accepted"] == 6


@pytest.mark.parametrize("failure", ["duplicate", "boolean", "surrogate", "overflow", "unexpected"])
def test_malformed_contract_is_rejected(failure):
    record = {
        "kind": "supplier",
        "event_id": "e-1",
        "entity": "supplier-1",
        "effective_at": BASE,
        "data": {"status": "ready", "name": "Mend"},
    }
    if failure == "boolean":
        record["data"]["name"] = True
    if failure == "surrogate":
        record["data"]["name"] = "\ud800"
    if failure == "overflow":
        record["effective_at"] = "0001-01-01T00:00:00+08:00"
    if failure == "unexpected":
        record["extra"] = 1
    raw = dump(record).encode()
    if failure == "duplicate":
        raw = raw[:-1] + b',"kind":"supplier"}'
    with pytest.raises(ValueError):
        parse_event(raw, frozenset({"supplier"}), {})


def test_version_check_and_idempotent_migration(database):
    database.migrate()
    with database.connect(write=True) as conn:
        assert conn.execute("PRAGMA code_version").fetchone() is None
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO quarantine VALUES ('missing',1,'bad','sha','when')")
        conn.execute("PRAGMA user_version=99")
    with pytest.raises(ValueError, match="newer"):
        database.migrate()


def test_offsets_sort_by_absolute_time():
    assert timestamp("2026-06-08T13:00:00+01:00") == timestamp(BASE)
    with pytest.raises(ValueError):
        timestamp("2026-06-08T12:00:00")


def test_source_config_rejects_unsafe_targets(tmp_path):
    base = {
        "name": "api",
        "adapter": "http",
        "target": "http://example.org/events",
        "kinds": ["supplier"],
        "rank": 50,
        "aliases": {},
        "credential": None,
    }
    path = tmp_path / "source.json"
    for target in (
        "file:///etc/hosts",
        "http://example.org/events",
        "https://example.org/a?b=1",
        "https://someone:password@example.org/a",
        "http://127.0.0.1:78901/events",
    ):
        path.write_text(json.dumps({"sources": [base | {"target": target}]}))
        with pytest.raises(ValueError):
            load_config(path)
    assert Source(**(base | {"kinds": frozenset(base["kinds"])})).contract()
