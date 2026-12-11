# Engineering walkthrough

## 30 seconds

Relaysill helps a warehouse planner investigate why an order is at risk after a supplier disruption. It imports deliveries, orders and stock observations, links business identities, calculates due-date coverage, and shows each alert's source evidence. A case preserves that assessment while a separate reviewer records a decision.

## Two minutes

Run the synthetic engagement. Start at Hazel Toolworks, follow its affected orders and inspect the physical count and inbound receipt. Open a case for SO-4817. Compare its recommendation with the source events and note the receipt cutoff. Submit a plan as the analyst, approve as a second user, then resolve. Replay the same timestamp with an earlier receipt cutoff and explain why older inventory is visible. Unplug the distributor fixture and confirm that the admin sees a failed source check while the queue retains the last committed facts.

## Technical discussion

Explain the difference between stream position and effective time. Walk a page commit and the retry after a crash. Discuss why source identity and canonical identity are separate and why a deliberately conservative stock calculation suits this workflow. Discuss the cost of scanning retained observations and the privacy implications of operating cases near restricted evidence.

| Question | Grounded answer |
|---|---|
| Why two time axes? | A late warehouse export can change what today's analyst knows about yesterday. Effective time filters business observations, and receipt cutoff reproduces the knowledge available before the export. |
| Where does exactly-once apply? | A source event has one accepted local row; the page and cursor commit together. Retries from a source are expected and its ordering/retention remain contractual. |
| How do equal timestamps resolve? | Explicit source rank wins first, then stable source-name order and latest position within a source. |
| Why explicit alias maps? | A shared SKU and location can be audited with the source owner. Automatic name similarity could merge unrelated suppliers or stock. |
| How are shortages attributed? | Compare allocations in the recorded state with the same due-date walk including blocked confirmed lots. The result is collective exposure, so it cannot isolate the contribution of each vendor. |
| What does backlog do? | Earlier demand consumes confirmed capacity before later orders. Unfilled earlier demand remains a claim on later arrivals. |
| What happens when data is missing? | Missing stock or supplier status raises a quality exception and is excluded from available coverage. Case recommendations call for checking the gap. |
| What prevents self-approval or duplicate decisions? | The write transaction checks the authenticated role, proposer identity, version and permitted transitions. Decision history commits with the updated case. |
| Why SQLite? | A single service and append-only feeds fit one local transactional store. Additional history increases query cost, and network filesystems are outside the design. |
| What would you test before wider rollout? | Validate the identity crosswalk against sample orders, measure read/write latency at the intended history size, exercise upstream rotation, verify backups, and pilot role boundaries with account owners. |

Read [ingest.py](../src/relaysill/ingest.py) for cursor semantics, [risk.py](../src/relaysill/risk.py) for reconstruction and allocation, [cases.py](../src/relaysill/cases.py) for approvals, and [tests/test_allocator.py](../tests/test_allocator.py) for the independent unit-by-unit reference. Reproduce the local benchmark and the abrupt-process recovery test before describing performance or reliability in an interview.

## Résumé material

- Built a local operations investigation desk combining three connector types, atomic source checkpoints, point-in-time replay and receipt-level provenance.
- Implemented deterministic due-date allocation and an independently checked order-risk reference, with versioned case approvals and restricted financial and support evidence.
