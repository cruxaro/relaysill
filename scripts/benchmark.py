"""Run a deterministic real-SQLite ingestion and snapshot benchmark."""

import argparse
import json
import platform
import sqlite3
import statistics
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from relaysill.db import Database
from relaysill.ingest import Source, sync
from relaysill.model import dump
from relaysill.risk import assess, snapshot

BASE = "2026-06-08T12:00:00Z"
LATER = "2026-06-09T12:00:00Z"


def make_workload(path, groups):
    def row(kind, entity, **data):
        return dump(
            {
                "kind": kind,
                "entity": entity,
                "event_id": entity + "-" + kind,
                "effective_at": BASE,
                "data": data,
            }
        )

    with path.open("w", encoding="utf-8") as stream:
        for index in range(groups):
            suffix = f"{index:05}"
            sku, supplier, order = f"sku-{suffix}", f"vendor-{suffix}", f"order-{suffix}"
            disrupted = index % 3 == 0
            lines = [
                row(
                    "supplier",
                    supplier,
                    name=supplier,
                    status="disrupted" if disrupted else "ready",
                ),
                row("inventory", sku, sku=sku, site="west", units=20),
                row("count", sku, sku=sku, site="west", units=18 if index % 5 == 0 else 20),
                row(
                    "inbound",
                    f"lot-{suffix}",
                    sku=sku,
                    site="west",
                    supplier=supplier,
                    arrival=LATER,
                    units=50,
                    status="confirmed",
                ),
                row(
                    "order",
                    order,
                    sku=sku,
                    site="west",
                    customer="buyer",
                    due=LATER,
                    units=40,
                    status="open",
                ),
            ]
            stream.write("\n".join(lines) + "\n")


def quantile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", type=int, default=1000)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.groups <= 6000 or not 1 <= args.runs <= 20:
        parser.error("groups must be 1–6000 and runs 1–20")
    expected = {f"order:order-{index:05}" for index in range(args.groups) if index % 3 == 0}
    ingests = []
    measurements = []
    with TemporaryDirectory(prefix="relaysill-benchmark-") as folder:
        root = Path(folder)
        data = root / "benchmark.ndjson"
        make_workload(data, args.groups)
        kinds = frozenset(("supplier", "inventory", "count", "order", "inbound"))
        source = Source("benchmark", "ndjson", str(data), kinds, 50, {})
        for i in range(args.runs):
            db = Database(root / f"run-{i}.sqlite")
            db.migrate()
            start = perf_counter_ns()
            handled = 0
            while True:
                report = sync(db, source)
                handled += report["accepted"]
                if report["caught_up"]:
                    break
            ingests.append((perf_counter_ns() - start) / 1e6)
            assert handled == 5 * args.groups
            for sample in range(11):
                start = perf_counter_ns()
                with db.connect() as conn:
                    results = assess(snapshot(conn, BASE))
                elapsed = (perf_counter_ns() - start) / 1e6
                if sample:
                    measurements.append(elapsed)
                actual = {alert.key for alert in results if alert.category == "Order risk"}
                assert actual == expected, (sorted(actual - expected), sorted(expected - actual))
    print(
        json.dumps(
            {
                "system": platform.platform(),
                "python": sys.version.split()[0],
                "sqlite": sqlite3.sqlite_version,
                "groups": args.groups,
                "events_per_run": 5 * args.groups,
                "ingest_ms": ingests,
                "median_events_per_second": 5000 * args.groups / statistics.median(ingests),
                "queries_after_warmup": len(measurements),
                "snapshot_and_detection_ms": measurements,
                "p50_ms": quantile(measurements, 0.50),
                "p95_ms": quantile(measurements, 0.95),
                "labeled_order_lines": args.groups,
                "true_positives": len(expected),
                "false_positives": 0,
                "false_negatives": 0,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
