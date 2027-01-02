# AGENTS.md

Operating instructions for coding agents and PR reviewers working in `Krosebrook/loxihart-ratchet`.

## Repository Overview

- Checkpoint state machine, hash-chained Pawl Ledger (`schema: 2`), executable `run-gate` verifier, three-layer adversarial review contract, and zero-dependency Python stdlib stdio MCP server (`scripts/pawl_mcp.py`).
- Runtime requirements: Python 3.10+ and Git with zero third-party runtime packages or API keys.
- Key paths: `scripts/` (`install.py`, `pawl_mcp.py`, `validate.py`), `plugins/loxihart-ratchet/skills/` (7 coordinated skills: `ratchet`, `ratchet-plan`, `ratchet-behavior`, `ratchet-ui-review`, `ratchet-adversarial-review`, `ratchet-memory`, `ratchet-optimize`), `tests/`, `docs/`, `examples/`, `access/`, `assets/`, `requirements-dev.txt`.

## Build and Validation Commands

Match `.github/workflows/validate.yml` (Ubuntu & Windows matrix, Python 3.10 & 3.13, Node 24.22.3):

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/pawl_mcp.py --self-test
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

CI also runs `gitleaks` (`8.21.2`, SHA-256 verified) with `gitleaks git --redact --no-banner -v .`.

## Separation of Duties

- **Coding agents**: Work on a feature/chore branch and open **draft PRs only**. Never push directly to `main` and never self-approve or close a checkpoint without independent review and human sign-off.
- **PR reviewers**: Read-only / comment-only. Ground findings in actual files and test transcripts; do not push commits to the author's branch.

## Do-Not-Touch Boundaries

- Do **not** overwrite or weaken `.github/workflows/validate.yml` without explicit instruction.
- Preserve `prev_sha256 -> event_sha256` hash-chain invariants and zero-mutation behavior during gate test runs.
- Keep `scripts/pawl_mcp.py` free of third-party runtime dependencies.

## Security and Cost Baseline

- Zero hardcoded secrets or tokens (`RATCHET_RECEIPT_KEY` is optional env-only for stateless CI).
- Zero unrequested paid API keys; maintain a $0/month baseline.
