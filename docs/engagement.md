# Implementation engagement · simulated

Northline Spares distributes industrial parts from a regional warehouse. When a vendor stopped dispatching, planners had to cross-check the warehouse export, order database, inbound API and account notes before they could revise delivery commitments. All names, records and interactions in the demo were created for Relaysill. No organization or employee evaluated the product.

## Discovery and mapping

Interview a warehouse lead, order planner, customer operations contact, financial controller and platform operator. Ask which system owns each status, whether promised dates are local or UTC, how partial orders are exported, which site owns the reservation, and what counts as a verified physical count. Review whether source IDs are recycled and who can authorize a commitment change. Agree on how to identify feed gaps and which records require restricted access.

Create the site and SKU crosswalk with the warehouse owner. Map each open order and inbound line to its canonical SKU and site. Capture source cursor retention expectations and validate append-only semantics. Give the sales and warehouse systems independent runs; production environments may need a read-only staging view or outbox in the supported SQLite feed format. Review privacy and backup scope before including support or payment references.

## Pilot and handoff

1. Start with one warehouse and one product family. Install the desk and poll all three feeds. Provide a short session for analysts and approval owners using the synthetic scenario.
2. Reconcile ten selected lines manually by due date with the warehouse lead. Compare supply from known on-hand stock and eligible receipts, then walk the resulting findings and source quantities. Test a true outage, late correction and deliberately disconnected feed.
3. Establish a business-day checkpoint and review stale or quarantined feeds before using the queue. Agree with the controller which role can view financial and support detail. Approvals document operator decisions. Execute real changes in the primary systems according to their own controls.
4. Practice restoring the latest backup to a separate host, identifying the final receipt, restarting sync and comparing the pinned cases. Provide the platform operator with the [runbook](operator.md).

Set pilot targets with stakeholders after observing the incumbent workflow. Suggested acceptance thresholds are traceable receipt provenance for every sampled disruption, exact agreement on the agreed stock and due-date calculation, zero unauthorized decisions in access testing, and no loss of committed pages after restart. The benchmark and automated scenario provide synthetic evidence. Operator time savings, hosting assumptions and suitability for larger warehouses require a pilot.
