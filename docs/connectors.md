# Connector contract

Configure sources in one JSON file. Each source has `name`, `adapter`, `target`, `kinds`, `rank`, `aliases` and `credential`. For a runnable example, `relaysill demo-init DIRECTORY` writes three configured feeds. Relative file targets resolve against the configuration directory.

| Adapter | Cursor and framing | Target |
|---|---|---|
| `ndjson` | Byte position immediately after a newline. Trailing fragments wait for a newline. | A UTF-8 append-only file. |
| `sqlite` | Positive integer sequence ordered by `sequence`. Payload is UTF-8 JSON. | Read-only database with table `source_events(sequence INTEGER PRIMARY KEY, payload TEXT NOT NULL)`. |
| `http` | GET with `after` and `limit`. Each item has `sequence` and an event object under `event`. A response is `{"items":[]}` at end of feed. | HTTPS endpoint without a query. HTTP is accepted for loopback fixtures without credentials. |

Positions must increase across pages and remain stable across retries. File rewriting, sequence resets, reuse of an event ID for a different observation, and retention that removes unread events violate the source contract. The system detects shortened files and conflicting event IDs. An administrator must confirm source completeness after upstream retention or rotation. Use unique source names for distinct streams and prepare an isolated database when rebuilding from corrected identity mappings. A different name added to the same database preserves old observations, which can still win during replay or affect exceptions. There is no deletion or compaction procedure for authoritative evidence in this release.

Set `credential` to `null` or the name of an environment variable for an HTTPS bearer token. Remote requests do not follow redirects or use environment proxies. SQLite readers use fixed SQL against the configured file. A pass uses pages of up to 100 events, a 2 MB page budget, and up to 40 pages per source. Events larger than 16 KiB are quarantined when a connector can frame them. A file row larger than 64 KiB stops its sync before that row. A malformed HTTP page halts without moving the cursor.

## Events

```json
{
  "event_id": "dispatch-7219",
  "kind": "supplier",
  "entity": "HAZEL-77",
  "effective_at": "2026-06-08T00:00:00Z",
  "data": {"status": "disrupted", "name": "Hazel Toolworks"}
}
```

The envelope and each data object have exact fields. Identifiers are case-sensitive and limited to 80 characters. Use ISO 8601 times with seconds and an explicit offset. Required data for each kind:

| Kind | Data fields |
|---|---|
| supplier | `name`, `status` ready or disrupted |
| inventory, count | `sku`, `site`, nonnegative integer `units` |
| inbound | `sku`, `site`, `supplier`, positive `units`, `arrival`, `status` confirmed, delayed, received or cancelled |
| order | `sku`, `site`, `customer`, positive `units`, `due`, `status` open, fulfilled or cancelled |
| customer | `name` |
| finance | `order`, integer `amount_minor`, three uppercase letters in `currency`, `status` pending, paid or disputed |
| support | `order`, `summary`, `status` open or resolved |

A unit is a whole sellable unit in the shared SKU catalog. A source's quantity field for inbound and customer orders represents the outstanding units of the line. Partial completion requires a new observation with updated remaining quantity. All quantities sharing a SKU must use the same unit.

Set alias maps per source in the SKU, site, supplier, customer and order namespaces. For example `"aliases":{"supplier":{"HAZEL-77":"hazel"}}`. Unmapped identifiers are assumed to already belong to the shared canonical namespace. Validate that assumption with each source owner. Inbound, finance and support identifiers are source-scoped. Inventory and count observations use the canonical SKU/site pair. The original record remains available for provenance.

## Effective and recorded time

The transaction writes accepted records, quarantines and the source checkpoint together. Identical copies of a source event count as duplicates. Conflicting copies are quarantined and do not overwrite evidence. Source configuration fingerprints prevent resuming an existing cursor with a changed contract. An active read after a competing sync rechecks the committed cursor before accepting a page.

The current observation at an effective time and receipt cutoff is chosen by latest effective timestamp, highest source rank, lexical source name, and latest source position. A late-arriving correction with an older effective timestamp changes replay before a newer observation, while today still shows the newer one. Rank breaks timestamp ties. Use common clocks and deliberate source precedence rather than relying on rank to override newer information. Cases pin the matched source receipts and rule version.
