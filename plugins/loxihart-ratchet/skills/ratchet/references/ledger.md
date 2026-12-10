# Pawl Ledger CLI reference

`plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py` manages local checkpoint state using only the Python 3.10+ standard library and `git`.

## Directory structure in target project

```text
.ratchet/
  checkpoints/
    <slug>/
      plan.json        # Validated checkpoint scope and acceptance contract
      state.json       # Current snapshot revision, attempt count, and chain tip
      ledger.jsonl     # Append-only SHA-256 hash-chained event log
      evidence/        # Non-empty test logs, screenshots, and approval receipts
      reports/         # Archived immutable JSON gate verdicts
```

## Core commands

Initialize a checkpoint:

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math init --plan plan.json
```

Snapshot the working tree after implementing the slice:

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math snapshot
```

Record a gate report:

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math record --report behavior-report.json
```

Inspect readiness (`status` exits `0`; `check` exits `1` when incomplete or stale, `2` on invalid input or hash-chain tampering):

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math status
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math check
```

Close the checkpoint once all gates pass:

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math close
```
