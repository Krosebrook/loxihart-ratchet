# Security and trust boundaries

`checkpoint.py`, `pawl_mcp.py`, and `scripts/install.py` use the Python 3.10+ standard library and make zero direct outbound network or LLM API calls; `checkpoint.py run-gate` executes caller-supplied commands with the active host user's permissions.

## What the Pawl Ledger enforces vs. what CI enforces

Local tamper and staleness detection runs through `ledger.jsonl`, which chains every event (`seq`, `prev_sha256`, `event_sha256`), replays decision-bearing `state.json` fields (`attempts`, `revision`, `closed`, `gates`), and hashes every workspace file, plan field, and active gate report or referenced evidence file with SHA-256. Manual edits to `ledger.jsonl`, decision fields in `state.json`, or referenced files under `reports/` and `evidence/` break verification immediately.

A local process with full disk write access can delete `.ratchet/` completely and replay a fresh chain. Treat local Pawl checkpoints as deterministic developer and agent guardrails, while enforcing GitHub branch protection, `RATCHET_RECEIPT_KEY` HMAC verification (`verify-receipt --require-hmac`), and required CI checks (`.github/workflows/validate.yml`) on remote branches.

## Reporting vulnerabilities

Report reproducible security bugs via GitHub Private Vulnerability Reporting on `Krosebrook/loxihart-ratchet` instead of opening a public issue with exploit payloads.
