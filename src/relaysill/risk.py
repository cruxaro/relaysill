import json
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import chain
from typing import Any

from .model import timestamp

MAX_ENTITIES = 30_000
EVIDENCE_LIMIT = 28
RULE_VERSION = 1


class SnapshotLimit(ValueError):
    pass


@dataclass(frozen=True)
class Observation:
    receipt: int
    source: str
    position: int
    kind: str
    entity: str
    effective: str
    recorded: str
    data: dict[str, Any]


@dataclass(frozen=True)
class Snapshot:
    effective: str
    known: int
    entities: dict[str, dict[str, Observation]]


@dataclass(frozen=True)
class Alert:
    key: str
    category: str
    severity: str
    title: str
    detail: str
    recommendation: str
    evidence: tuple[int, ...]
    affected: tuple[str, ...] = ()
    omitted_orders: int = 0

    def pin(self, snapshot):
        return {
            "rule_version": RULE_VERSION,
            "effective": snapshot.effective,
            "known": snapshot.known,
            **asdict(self),
        }


def snapshot(conn, effective: str, known: int | None = None, *, restricted=False) -> Snapshot:
    effective = timestamp(effective)
    latest = conn.execute("SELECT COALESCE(MAX(receipt),0) FROM observations").fetchone()[0]
    if known is None:
        known = latest
    elif not 0 <= known <= latest:
        raise ValueError("Receipt cutoff is outside the recorded history.")
    entities = defaultdict(dict)
    visibility = "" if restricted else "AND kind NOT IN ('finance','support')"
    rows = conn.execute(
        f"""WITH ranked AS (
        SELECT receipt,kind,entity,ROW_NUMBER() OVER (
            PARTITION BY kind,entity ORDER BY effective DESC,rank DESC,source,position DESC
        ) AS winner
        FROM observations WHERE receipt <= ? AND effective <= ? {visibility}
    ) SELECT o.receipt,o.source,o.position,o.kind,o.entity,o.effective,o.recorded,o.data
      FROM ranked JOIN observations o USING(receipt) WHERE winner=1 LIMIT ?""",
        (known, effective, MAX_ENTITIES + 1),
    )
    for index, row in enumerate(rows):
        if index >= MAX_ENTITIES:
            raise SnapshotLimit("This snapshot exceeds the supported entity limit.")
        item = Observation(**(dict(row) | {"data": json.loads(row["data"])}))
        entities[item.kind][item.entity] = item
    return Snapshot(effective, known, dict(entities))


def evidence(records) -> tuple[int, ...]:
    keys = {}
    for record in records:
        if record is not None:
            keys[record.receipt] = None
            if len(keys) == EVIDENCE_LIMIT:
                break
    return tuple(keys)


def assess(view: Snapshot) -> list[Alert]:
    entities = view.entities
    stock = entities.get("inventory", {})
    counts = entities.get("count", {})
    suppliers = entities.get("supplier", {})
    customers = entities.get("customer", {})
    now = view.effective
    alerts = []
    impact = defaultdict(lambda: (0, []))
    orders = defaultdict(list)
    inbound = defaultdict(list)
    for order in entities.get("order", {}).values():
        if order.data["status"] == "open":
            key = order.data["sku"] + "/" + order.data["site"]
            orders[key].append(order)
    for lot in entities.get("inbound", {}).values():
        if lot.data["status"] == "confirmed" and lot.data["arrival"] >= now:
            key = lot.data["sku"] + "/" + lot.data["site"]
            inbound[key].append(lot)

    for key, queue in sorted(orders.items()):
        balance = stock.get(key)
        available = possible = balance.data["units"] if balance else 0
        arrivals = iter(sorted(inbound[key], key=lambda lot: (lot.data["arrival"], lot.entity)))
        arrival = next(arrivals, None)
        confirmed = deque(maxlen=6)
        prior = deque(maxlen=6)
        blocked = {}
        exposed = []
        unknown = deque(maxlen=4)
        for order in sorted(queue, key=lambda item: (item.data["due"], item.entity)):
            due = order.data["due"]
            while arrival and arrival.data["arrival"] <= due:
                supplier_id = arrival.data["supplier"]
                supplier = suppliers.get(supplier_id)
                if supplier is None:
                    unknown.append(arrival)
                elif supplier.data["status"] == "ready":
                    available += arrival.data["units"]
                    possible += arrival.data["units"]
                    confirmed.append(arrival)
                else:
                    possible += arrival.data["units"]
                    blocked.setdefault(supplier_id, (supplier, arrival, len(exposed)))
                arrival = next(arrivals, None)
            units = order.data["units"]
            missing = max(0, units - max(0, available))
            attributable = missing - max(0, units - max(0, possible))
            customer = customers.get(order.data["customer"])
            if missing or due < now:
                story = []
                if missing:
                    story.append(
                        f"{missing} of {units} units lack confirmed supply by the due date."
                    )
                if due < now:
                    story.append("The promised date has passed and the line is still open.")
                if balance is None:
                    story.append("No stock balance is available for this SKU and site.")
                if attributable and balance is not None:
                    story.append(
                        f"{attributable} units could be covered if blocked receipts arrived."
                    )
                    exposed.append(order.entity)
                if balance is None or unknown:
                    action = "Verify the missing inventory balance or supplier status before committing a date."
                elif attributable:
                    action = "Confirm recovery dates with the affected suppliers and review customer commitments."
                elif missing:
                    action = "Review an alternate supply source or propose a revised customer commitment."
                else:
                    action = (
                        "Check fulfillment status and agree on an updated date with the customer."
                    )
                trace = evidence(
                    chain(
                        (order, customer, balance),
                        (record for entry in blocked.values() for record in entry[:2])
                        if attributable
                        else (),
                        unknown,
                        confirmed,
                        prior,
                    )
                )
                alerts.append(
                    Alert(
                        "order:" + order.entity,
                        "Order risk",
                        "Critical" if due < now else "High",
                        "Order " + order.entity,
                        " ".join(story),
                        action,
                        trace,
                        (order.entity,),
                    )
                )
            available -= units
            possible -= units
            prior.append(order)
        for supplier_id, (_, _, first) in blocked.items():
            # Exposure is collective. It does not assign exclusive causality to one vendor.
            count, samples = impact[supplier_id]
            samples.extend(exposed[first : first + (20 - len(samples))])
            impact[supplier_id] = count + len(exposed) - first, samples

    lots_by_supplier = defaultdict(list)
    for lots in inbound.values():
        for lot in lots:
            lots_by_supplier[lot.data["supplier"]].append(lot)
    for supplier_id, supplier in sorted(suppliers.items()):
        if supplier.data["status"] == "disrupted":
            exposure_count, affected = impact[supplier_id]
            lots = lots_by_supplier[supplier_id]
            alerts.append(
                Alert(
                    "supplier:" + supplier_id,
                    "Supplier disruption",
                    "High" if exposure_count else "Medium",
                    supplier.data["name"],
                    f"{len(lots)} future confirmed receipt lines use this supplier. "
                    f"{exposure_count} open order lines have possible exposure.",
                    "Confirm the supplier recovery date before using incoming units in commitments.",
                    evidence(chain((supplier,), lots)),
                    tuple(affected),
                    exposure_count - len(affected),
                )
            )

    for key, count in sorted(counts.items()):
        balance = stock.get(key)
        if balance is None or count.data["units"] == balance.data["units"]:
            continue
        elapsed = abs(
            (
                datetime.fromisoformat(count.effective) - datetime.fromisoformat(balance.effective)
            ).total_seconds()
        )
        if elapsed <= 86_400:
            alerts.append(
                Alert(
                    "inventory:" + key,
                    "Inventory variance",
                    "Medium",
                    key.replace("/", " at "),
                    f"The system reported {balance.data['units']} units. "
                    f"The physical count reported {count.data['units']} units.",
                    "Compare movements between the two observations and request a recount if needed.",
                    evidence((balance, count)),
                )
            )
    for key in sorted(set(orders) - set(stock)):
        alerts.append(
            Alert(
                "quality:" + key,
                "Data quality",
                "Medium",
                key.replace("/", " at "),
                f"No system balance covers {len(orders[key])} open order lines.",
                "Check the SKU and location crosswalk or restore the inventory feed.",
                evidence(orders[key]),
                tuple(o.entity for o in orders[key][:20]),
                max(0, len(orders[key]) - 20),
            )
        )
    for supplier_id in sorted(set(lots_by_supplier) - set(suppliers)):
        lots = lots_by_supplier[supplier_id]
        alerts.append(
            Alert(
                "missing-supplier:" + supplier_id,
                "Data quality",
                "Medium",
                supplier_id,
                f"Supplier status is missing for {len(lots)} receipt lines.",
                "Check the supplier crosswalk and its status feed.",
                evidence(lots),
            )
        )
    priority = {"Critical": 0, "High": 1, "Medium": 2}
    return sorted(alerts, key=lambda alert: (priority[alert.severity], alert.category, alert.key))
