import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

MAX_RECORD = 16_384
MAX_PAGE = 100
MAX_POSITION = 2**63 - 1
IDENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,79}", re.ASCII)
STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)
ROLES = frozenset({"viewer", "analyst", "approver", "admin"})
RESTRICTED = frozenset({"finance", "support"})
ATTRIBUTES = {
    "supplier": ("status", "name"),
    "inventory": ("sku", "site", "units"),
    "count": ("sku", "site", "units"),
    "inbound": ("sku", "site", "supplier", "units", "arrival", "status"),
    "order": ("sku", "site", "customer", "units", "due", "status"),
    "customer": ("name",),
    "finance": ("order", "amount_minor", "currency", "status"),
    "support": ("order", "status", "summary"),
}
CHOICES = {
    "supplier": {"ready", "disrupted"},
    "inbound": {"confirmed", "delayed", "received", "cancelled"},
    "order": {"open", "fulfilled", "cancelled"},
    "finance": {"pending", "paid", "disputed"},
    "support": {"open", "resolved"},
}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _bad_constant(_value):
    raise ValueError("nonfinite JSON number")


def load_json(raw: bytes):
    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_bad_constant
        )
    except (UnicodeError, RecursionError, ValueError) as exc:
        raise ValueError("invalid UTF-8 JSON") from exc


def dump(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=True, separators=(",", ":"), sort_keys=True, allow_nan=False
    )


def fingerprint(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def identifier(value) -> str:
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise ValueError("invalid identifier")
    return value


def timestamp(value) -> str:
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("timestamp must be ISO 8601 with a UTC offset and seconds")
    try:
        return datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise ValueError("timestamp out of range") from exc


def fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError("unexpected or missing fields")
    return value


def bounded(value, lower: int, upper: int):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("integer out of bounds")
    return value


def short_text(value, limit):
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        raise ValueError("text is missing or too long")
    if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF or ord(char) == 127 for char in value):
        raise ValueError("text contains invalid characters")
    return value.strip()


@dataclass(frozen=True)
class Event:
    event_id: str
    kind: str
    entity: str
    effective: str
    data: dict[str, Any]
    original: str


def parse_event(raw: bytes, allowed: frozenset[str], aliases: dict) -> Event:
    if len(raw) > MAX_RECORD:
        raise ValueError("record exceeds byte limit")
    wire = fields(load_json(raw), ("event_id", "kind", "entity", "effective_at", "data"))
    kind = identifier(wire["kind"])
    if kind not in allowed:
        raise ValueError("kind is outside source contract")
    event_id = identifier(wire["event_id"])
    entity = identifier(wire["entity"])
    effective = timestamp(wire["effective_at"])
    data = dict(fields(wire["data"], ATTRIBUTES[kind]))
    for attr, value in data.items():
        if attr in ("sku", "site", "supplier", "customer", "order"):
            value = identifier(value)
            data[attr] = aliases.get(attr, {}).get(value, value)
        elif attr in ("arrival", "due"):
            data[attr] = timestamp(value)
        elif attr == "units":
            bounded(value, 1 if kind in ("order", "inbound") else 0, 1_000_000)
        elif attr == "amount_minor":
            bounded(value, 0, 10**14)
        elif attr == "status":
            if not isinstance(value, str) or value not in CHOICES[kind]:
                raise ValueError("status is outside kind contract")
        elif attr == "currency":
            if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
                raise ValueError("invalid currency code")
        else:
            data[attr] = short_text(value, 300)
    if kind in ("inventory", "count"):
        entity = data["sku"] + "/" + data["site"]
    elif kind in ("supplier", "customer", "order"):
        entity = aliases.get(kind, {}).get(entity, entity)
    return Event(event_id, kind, entity, effective, data, dump(wire))
