# Install and operate Relaysill

## Install

Use Python 3.12 with uv on Apple Silicon macOS. Use a local filesystem for the SQLite database. From a source checkout, run `uv sync --locked` and use `uv run --locked relaysill` in place of the commands below. Download the wheel, requirements and manifest from the [v0.1.0 release](https://github.com/cruxaro/relaysill/releases/tag/v0.1.0) using an account with repository access. Verify the full manifest before installing.

```sh
shasum -a 256 -c SHA256SUMS
uv venv --python 3.12
uv pip sync --require-hashes ./relaysill-runtime.txt
uv pip install --no-deps ./relaysill-0.1.0-py3-none-any.whl
source .venv/bin/activate
relaysill --db desk.sqlite init
relaysill --db desk.sqlite user-add avery analyst
relaysill --db desk.sqlite user-add robin approver
relaysill --db desk.sqlite user-add jordan admin
```

Each account setup prompts for a password. Use different credentials for each operator. The access model is described in [Security](../SECURITY.md).

## Run the synthetic engagement

```sh
relaysill demo-init ./training
```

In a second terminal, start the demo distributor API with `relaysill demo-feed ./training`. In the first terminal, synchronize all three feeds and start the desk.

```sh
relaysill --db desk.sqlite sync training/sources.json
relaysill --db desk.sqlite serve
```

Open [the desk](http://127.0.0.1:8021). Select **Hazel Toolworks**, then **SO-4817**. The order starts short 30 units, assuming upstream dates and stock counts supplied by the training feeds. Open the order or supplier evidence to compare the normalized fields, original event, effective time, ingestion time and source position.

As the analyst, open an investigation and submit a proposed response. Sign in separately as the approver to review the pinned evidence, then approve or return the case with a note. The analyst records resolution after the handoff. Sign in as the administrator to inspect source counts, duplicate deliveries and recent quarantine. Stop both services with Ctrl-C when finished.

The scenario uses dates relative to demo creation. To reproduce the original view after time has passed, use **Replay a snapshot** and enter the creation time, or create a fresh training directory with a fixed `--base` and replay that effective time. A receipt cutoff also controls which late-arriving observations are visible.

## Routine operation

- Keep the source configuration and credentials accessible only to the service account. Run `sync path/to/sources.json --interval 30` as a separate local process or call the one-pass command with a supervisor. Each pass emits structured receipts and exits nonzero if any source failed. A pass that reaches its page budget reports `caught_up: false`.
- Review **Source health** after an upstream outage, contract change or backlog. An empty result is a successful poll. The last committed records remain usable while feeds are unavailable. Check the relevant upstream systems before approving a time-sensitive commitment.
- Keep files and database sources append-only. Repair malformed records upstream by appending a corrected event with a new event ID. See the [connector contract](connectors.md) for safe recovery after a source reset.
- Provision individual users via `user-add`. Use `user-disable NAME` to disable an account and revoke its sessions. An administrator can edit an abandoned case on behalf of the owner, while the history still records the administrator's identity. Create a new account to rotate credentials without deleting the old audit identity.
- Back up with `relaysill --db desk.sqlite backup ./desk-backup.sqlite`. The command refuses to overwrite an existing path. Store the database and source configuration separately under restricted permissions. Backups include operational evidence, password hashes and live session digests.
- Practice restore inside an isolated local directory. Verify the checkpoint, case history, integrity check, and expected accounts before adopting the restored copy. To invalidate all restored sessions, stop the restored service and run `sqlite3 ./restored.sqlite 'DELETE FROM sessions;'` as the database owner. Keep the original until the restore is verified.

The application binds to IPv4 loopback. For a controlled internal deployment, choose an organization-approved TLS proxy, configure the exact allowed host with `--host-header` and add `--secure-cookie`. Deploy one database and service per organization. Read [Security](../SECURITY.md) before exposing a managed instance. Release verification exercises local services.
