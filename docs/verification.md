# Verification

From the source archive, install Python 3.12 with uv and use `uv sync --locked`.

```sh
uv run --locked ruff check src tests scripts
uv run --locked ruff format --check src tests scripts
uv run --locked pytest -q
uv run --locked python scripts/benchmark.py
```

The tests use real SQLite files, the source contract over loopback HTTP, and a separate process that terminates between writing a page and advancing its checkpoint. They also cover late and duplicate observations, permission boundaries, CSRF, case conflicts, independent approval, malformed data and restore verification. The allocation oracle consumes units individually in chronological order for 240 generated workloads.

For Chromium verification, use Node 24 or newer and install the test packages with `npm ci`. Run `npx --no-install playwright install chromium` if the shared Playwright cache lacks the browser. On a computer with an existing Chrome installation, set `RELAYSILL_CHROME` to its executable and run `npm run browser`. The runner launches isolated services, generates temporary test accounts, records screenshots locally, and checks five views with axe's WCAG A/AA rules. The scenario covers an analyst and a separate reviewer, a disconnected API feed, evidence, empty results and replay. Automated checks cover a subset of accessibility. The flow is usable with native keyboard controls.

## Benchmarks

The workload generator creates one SKU, supplier, inbound lot, order and pair of stock observations per group. Every third supplier is disrupted. The labeled baseline is the arithmetic shortage for its isolated SKU. Assertions compare observed order alerts with the complete set of labels. The independent randomized unit reference covers interacting orders, backlog and mixed arrival dates. These datasets are synthetic and shipped as source generators under this project's license.

The default benchmark rebuilds SQLite five times with 5,000 observations per run. It measures ingestion, then takes one untimed snapshot and ten timed snapshots per database. It includes SQLite reconstruction and allocation. It excludes browser rendering, upstream transfer and real decision latency. No samples after warmup are discarded. [Recorded run](benchmark-darwin-arm64.json)

## Verify a release bundle

Download the source archive, wheel, locked runtime requirements and checksum manifest from the release. Run `shasum -a 256 -c SHA256SUMS`. Extract the source archive and install into a fresh environment using the locked requirements. Run the smoke script from outside the source directory:

```sh
uv venv --python 3.12 ./clean
uv pip sync --python ./clean/bin/python --require-hashes ./relaysill-runtime.txt
uv pip install --python ./clean/bin/python --no-deps ./relaysill-0.1.0-py3-none-any.whl
./clean/bin/python ./relaysill-0.1.0/scripts/install_smoke.py
```

The installed package test runs the real distributor API, a source sync, backup, login and the alert API. It rejects an editable package leaking in from the original checkout. The tag points to the source used to build the wheel.
