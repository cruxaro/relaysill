import random
from datetime import UTC, datetime, timedelta

from relaysill.risk import Observation, Snapshot, assess

BASE = datetime(2026, 6, 8, 12, tzinfo=UTC)


def stamp(day):
    return (BASE + timedelta(days=day)).isoformat(timespec="microseconds")


def unit_oracle(orders, inventory, lots, include_disruption):
    """Consume individual tokens by date, filling existing backlog before new demand."""
    queue = []
    debt = 0
    outcomes = {}
    deliveries = {0: inventory}
    for arrival, units, healthy in lots:
        if healthy or include_disruption:
            deliveries[arrival] = deliveries.get(arrival, 0) + units
    for day in range(7):
        for _ in range(deliveries.get(day, 0)):
            if debt:
                debt -= 1
            else:
                queue.append(object())
        for _, name, required in sorted(row for row in orders if row[0] == day):
            filled = 0
            for _ in range(required):
                if queue:
                    queue.pop()
                    filled += 1
                else:
                    debt += 1
            outcomes[name] = required - filled
    return outcomes


def test_independent_unit_allocation_oracle():
    rng = random.Random(581)
    for _ in range(240):
        records = {}
        sequence = 0

        def add(kind, key, *, target=records, **data):
            nonlocal sequence
            sequence += 1
            target.setdefault(kind, {})[key] = Observation(
                sequence, "generated", sequence, kind, key, stamp(0), stamp(0), data
            )

        initial = rng.randrange(18)
        add("inventory", "gear/dc", units=initial)
        for name, status in (("ready", "ready"), ("blocked", "disrupted")):
            add("supplier", name, status=status, name=name)
        orders = []
        lots = []
        for index in range(rng.randrange(1, 12)):
            name = f"od-{index:02}"
            day, units = rng.randrange(7), rng.randrange(1, 12)
            orders.append((day, name, units))
            add(
                "order",
                name,
                status="open",
                sku="gear",
                site="dc",
                due=stamp(day),
                units=units,
                customer="customer",
            )
        for index in range(rng.randrange(12)):
            day, units, healthy = rng.randrange(7), rng.randrange(1, 12), rng.choice((True, False))
            lots.append((day, units, healthy))
            add(
                "inbound",
                f"po-{index:02}",
                status="confirmed",
                sku="gear",
                site="dc",
                arrival=stamp(day),
                units=units,
                supplier="ready" if healthy else "blocked",
            )
        available = unit_oracle(orders, initial, lots, include_disruption=False)
        possible = unit_oracle(orders, initial, lots, include_disruption=True)
        alerts = {alert.key: alert for alert in assess(Snapshot(stamp(0), sequence, records))}
        for _, name, units in orders:
            item = alerts.get("order:" + name)
            missing = available[name]
            recoverable = missing - possible[name]
            if missing:
                assert item is not None
                assert item.detail.startswith(f"{missing} of {units} units")
                if recoverable:
                    assert f"{recoverable} units could be covered" in item.detail
            else:
                assert item is None
        actual = alerts["supplier:blocked"]
        expected = sorted(
            (day, name) for day, name, _ in orders if available[name] > possible[name]
        )
        assert actual.affected == tuple(name for _, name in expected)
