import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, request

from .db import utcnow
from .model import dump, timestamp


def scenario(base: str):
    start = datetime.fromisoformat(timestamp(base))

    def stamp(hours):
        return (start + timedelta(hours=hours)).isoformat()

    def event(event_id, kind, entity, hour, **data):
        return {
            "event_id": event_id,
            "kind": kind,
            "entity": entity,
            "effective_at": stamp(hour),
            "data": data,
        }

    def order(number, sku, customer, units, due):
        return event(
            "order-" + number,
            "order",
            number,
            -48,
            sku=sku,
            site="north-dc",
            customer=customer,
            units=units,
            due=stamp(due),
            status="open",
        )

    def lot(number, sku, supplier, units, arrival):
        return event(
            "advance-" + number,
            "inbound",
            number,
            -30,
            sku=sku,
            site="north-dc",
            supplier=supplier,
            units=units,
            arrival=stamp(arrival),
            status="confirmed",
        )

    def balance(event_id, sku, hour, units):
        return event(event_id, "inventory", sku, hour, sku=sku, site="DC01", units=units)

    dispatch = [
        event(
            "supplier-01", "supplier", "HAZEL-77", -12, status="disrupted", name="Hazel Toolworks"
        ),
        event(
            "supplier-02", "supplier", "WELD-48", -360, status="ready", name="Weldmark Components"
        ),
        lot("PO-7714", "HX90", "HAZEL-77", 90, 24),
        lot("PO-7722", "HX90", "WELD-48", 20, 72),
        lot("PO-7810", "SEAL-M5", "WELD-48", 50, 4),
        event("supplier-03", "supplier", "HAZEL-77", -500, status="ready", name="Hazel Toolworks"),
        event(
            "ticket-141",
            "support",
            "T-141",
            -5,
            order="SO-4817",
            status="open",
            summary="Dock crew needs a revised dispatch date before rebooking installation.",
        ),
    ]
    warehouse = [
        balance("stock-01", "hx-90", -36, 50),
        balance("stock-02", "hx-90", -9, 30),
        balance("stock-03", "hx-90", -22, 45),
        balance("stock-02", "hx-90", -9, 30),
        event("count-01", "count", "scan-874", -8, sku="hx-90", site="DC01", units=24),
        balance("stock-04", "seal-m5", -11, 35),
        balance("stock-05", "rail-p2", -3, 3),
    ]
    sales = [
        event("customer-01", "customer", "portfield", -360, name="Portfield Assembly"),
        event("customer-02", "customer", "sterling", -360, name="Sterling Maintenance"),
        event("customer-03", "customer", "merrow", -360, name="Merrow Service Group"),
        order("SO-4812", "HX90", "portfield", 10, -2),
        order("SO-4817", "HX90", "sterling", 50, 32),
        order("SO-4826", "HX90", "merrow", 35, 50),
        order("SO-4833", "SEAL-M5", "portfield", 60, 25),
        order("SO-4842", "BRKT-N4", "sterling", 6, 54),
        event(
            "finance-17",
            "finance",
            "INV-58313",
            -7,
            order="SO-4817",
            amount_minor=2_460_00,
            currency="USD",
            status="pending",
        ),
    ]
    return dispatch, warehouse, sales


def make_demo(root: Path, base: str | None, port: int):
    dispatch, warehouse, sales = scenario(base or utcnow())
    root.mkdir(mode=0o700, parents=True)
    (root / "distributor.json").write_text(dump(dispatch) + "\n")
    (root / "warehouse.ndjson").write_text("\n".join(map(dump, warehouse)) + "\n")
    with closing(sqlite3.connect(root / "orders.sqlite")) as conn:
        conn.execute(
            "CREATE TABLE source_events(sequence INTEGER PRIMARY KEY,payload TEXT NOT NULL)"
        )
        conn.executemany(
            "INSERT INTO source_events VALUES (?,?)",
            ((seq, dump(event)) for seq, event in enumerate(sales, 1)),
        )
        conn.commit()
    config = {
        "sources": [
            {
                "name": "warehouse",
                "adapter": "ndjson",
                "target": "warehouse.ndjson",
                "rank": 50,
                "kinds": ["inventory", "count"],
                "aliases": {
                    "sku": {"hx-90": "HX90", "seal-m5": "SEAL-M5", "rail-p2": "RAIL-P2"},
                    "site": {"DC01": "north-dc"},
                },
                "credential": None,
            },
            {
                "name": "sales-ledger",
                "adapter": "sqlite",
                "target": "orders.sqlite",
                "rank": 50,
                "kinds": ["customer", "order", "finance"],
                "aliases": {},
                "credential": None,
            },
            {
                "name": "distributor",
                "adapter": "http",
                "target": f"http://127.0.0.1:{port}/events",
                "rank": 50,
                "kinds": ["supplier", "inbound", "support"],
                "aliases": {"supplier": {"HAZEL-77": "hazel", "WELD-48": "weldmark"}},
                "credential": None,
            },
        ]
    }
    (root / "sources.json").write_text(json.dumps(config, indent=2) + "\n")


def feed(root: Path):
    events = json.loads((root / "distributor.json").read_text())
    app = Flask(__name__)
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1"]

    @app.get("/events")
    def pull():
        try:
            after = int(request.args.get("after", "0"))
            limit = int(request.args.get("limit", "100"))
            if after < 0 or not 1 <= limit <= 100:
                raise ValueError
        except ValueError:
            abort(400)
        return jsonify(
            items=[
                {"sequence": after + i, "event": event}
                for i, event in enumerate(events[after : after + limit], 1)
            ]
        )

    return app
