# Security and trust boundaries

`checkpoint.py` and `scripts/install.py` run locally on the Python 3.10+ standard library and make zero outbound network or LLM API calls.

## What the Pawl Ledger enforces vs. what CI enforces

Local tamper and staleness detection runs through `ledger.jsonl`, which chains every event (`seq`, `prev_sha256`, `event_sha256`) and hashes every workspace file, plan field, archived report, and evidence file with SHA-256. Manual edits to `state.json`, `ledger.jsonl`, or `evidence/` break verification immediately.

For repository trust boundaries, remember that a local process with full disk write access could delete `.ratchet/` completely and replay a fresh chain. Treat local Pawl receipts as deterministic developer and agent guardrails, while enforcing GitHub branch protection and required CI checks (`.github/workflows/validate.yml`) on remote branches.

## Reporting vulnerabilities

Report reproducible security bugs via GitHub Private Vulnerability Reporting on `Krosebrook/loxihart-ratchet` rather than opening a public issue with exploit payloads.
