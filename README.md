# Relaysill

Relaysill is an operations investigation desk for supplier disruptions, order risks and inventory discrepancies. It connects append-only inventory, sales and supplier feeds and links each exception to the records that informed it. Analysts can pin evidence in a case and submit a proposed response for separate approval.

![Exception queue in the simulated Northline Spares engagement](docs/images/exceptions.png)

Use Python 3.12 and uv. From a source checkout, run `uv sync --locked`. Follow the [operator guide](docs/operator.md) to initialize a database, start the three-feed training scenario and investigate a disruption in the browser.

- [Connector and observation contracts](docs/connectors.md)
- [Allocation rules and architecture](docs/architecture.md)
- [Permissions and security](SECURITY.md)
- [Simulated implementation engagement](docs/engagement.md)
- [Tests, measured results and release verification](docs/verification.md)
