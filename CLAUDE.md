# CLAUDE.md

See [AGENTS.md](AGENTS.md) for full repository rules, layout, and separation of duties.

## Quick Verification

Run before opening a draft PR (matching `.github/workflows/validate.yml` and `README.md`):

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/pawl_mcp.py --self-test
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

## Working Rules

- Work on a branch and open **draft PRs only**; never push directly to `main`.
- PR reviewers are read/comment-only.
- Do not modify `.github/workflows/validate.yml` without explicit instruction.
- Keep `scripts/pawl_mcp.py` stdlib-only and Python 3.10+ compatible.
- No hardcoded secrets, no unrequested paid API keys, $0/month baseline.
