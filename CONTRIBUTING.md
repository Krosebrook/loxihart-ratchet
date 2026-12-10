# Contributing to Loxihart Ratchet

Keep runtime scripts free of third-party Python dependencies (`plugins/loxihart-ratchet/skills/ratchet/scripts/` and `scripts/install.py` must run on stock Python 3.10+ with `git`). Maintain strict single-source skill definitions inside `plugins/loxihart-ratchet/skills/` so `scripts/install.py` distributes identical files to every supported agent host.

## Required local checks before opening a PR

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

## Invariants every change must preserve

- Workspace or `plan.json` edits invalidate existing gate passes until a new `snapshot` and fresh gate artifacts are recorded.
- Out-of-band modifications to `ledger.jsonl`, decision-bearing `state.json` fields, or active gate `reports/*.json` and `evidence/*` files fail hash and replay verification.
- `review-a` and `review-b` reject self-review by `implementer_session` and reject duplicate reviewer session IDs.
- All GitHub Actions in `.github/workflows-ready/` remain pinned to full 40-character commit SHAs.
- Zero `.ratchet/checkpoints/` runtime artifacts, secrets, or `.env` files are staged in commits; intentionally tracked `.ratchet/receipts/*.json` files may be committed when downstream CI verifies receipts.
