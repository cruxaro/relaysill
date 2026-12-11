# Architecture and design decisions

The service has two entry points. `sync` translates configured upstream records and commits them to SQLite. `serve` reconstructs a point-in-time view for analysts and records decisions. The two processes share a local WAL database. External systems are read-only from Relaysill's point of view.

## Assessment

Supply and demand share a canonical SKU and site. Walk open lines in due-date and ID order. Begin with the latest book balance. Add confirmed inbound when it can reach the site by a line's due date. Future confirmed stock with a missing supplier or an active disruption stays out of available supply. Subtract earlier line demand, including unfilled backlog, before allocating to later lines. Overdue open lines raise exceptions even with enough current stock. A separate pass reports differences between book quantities and physical counts recorded within 24 hours of each other.

For collective supplier exposure, repeat the running calculation with blocked receipts included on their stated date. A reduction in uncovered units under this counterfactual links the order to eligible blocked receipts in the pool. Treat this as possible exposure across those suppliers. The algorithm does not apportion causality or promise recovery. Supplier alerts retain up to 20 affected order links, and order evidence retains bounded samples of matching receipts and earlier orders. Replay the snapshot and inspect the source data for a full accounting.

Treat missing stock as unconfirmed availability and emit a separate quality exception. No fuzzy matching occurs. Integrators must verify the crosswalk and feed completeness, particularly when order IDs and dated lot IDs come from separate systems. Financial and support records are associated with canonical order IDs and only appear in a permission-checked context panel. Default risk calculations do not use restricted records.

## Why local SQLite

A broker could accept higher ingest volumes and multiplex many connectors. It would still require coordination between a consumed offset and a downstream write, and it would add a deployment dependency. SQLite gives page-level atomicity and an indexed snapshot query on a single host. Support is limited to 30,000 canonical entities per requested snapshot. Historical query cost grows with retained observations. Segment workloads into separate operational scopes only when their demand and supply are independent.

A graph database could model arbitrary network depth. The product's assessed edges are known: independent suppliers, inbound lines, SKU/site pools, order lines and their customers. Typed joins and deterministic sorted allocation make those calculations reproducible. The product does not optimize substitutions or make upstream planning decisions.

## Evidence layers

Cases are conventional relational state. A status change and its journal record commit inside the same write transaction. The opening snapshot remains available after newer data or a case decision changes. Observation provenance distinguishes source position, effective time, recording time and actual receipt order. The application offers read-only JSON routes for exception and evidence consumers with the same session controls as the browser.

Sources and product research: [Airbyte incremental deduplication](https://docs.airbyte.com/platform/using-airbyte/core-concepts/sync-modes/incremental-append-deduped), [GS1 EPCIS](https://ref.gs1.org/guidelines/epcis-cbv/2.0.0/), [SQLite WAL](https://sqlite.org/wal.html), [ERPNext stock differences](https://docs.frappe.io/erpnext/item-dashboard-stock-does-not-match-the-stock-ledger-or-stock-balance-report), [Odoo replenishment policies](https://www.odoo.com/documentation/saas-18.2/applications/inventory_and_mrp/inventory/warehouses_storage/replenishment/reordering_rules.html).
