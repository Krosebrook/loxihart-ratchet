# Worked checkpoint walkthrough

Suppose you are migrating `src/retry.py` from recursive sleep calls to an iterative backoff generator in `/work/payments-api`.

1. **Write `plan.json` and initialize the checkpoint**:

```bash
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api \
  --checkpoint iterative-backoff \
  init --plan /tmp/plan.json
```

2. **Edit `src/retry.py` and `tests/test_retry.py`, then freeze the snapshot**:

```bash
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api \
  --checkpoint iterative-backoff \
  snapshot
```

Copy the 64-character `revision` string printed by `snapshot`.

3. **Execute runtime proof and record `behavior` via `run-gate`**:

```bash
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api \
  --checkpoint iterative-backoff \
  run-gate --gate behavior --actor claude-code --session impl-session-01 \
  --cmd "pytest -q tests/test_retry.py" --check-slop
```

4. **Record `review-a`, `review-b`, and `approval`**, saving each review and approval artifact inside `.ratchet/checkpoints/iterative-backoff/evidence/`, then seal, commit, and attest the slice:

```bash
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api --checkpoint iterative-backoff record --report /tmp/review-a.json
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api --checkpoint iterative-backoff record --report /tmp/review-b.json
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api --checkpoint iterative-backoff record --report /tmp/approval.json
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api --checkpoint iterative-backoff close
git -C /work/payments-api add src/retry.py tests/test_retry.py
git -C /work/payments-api commit -m "refactor(retry): switch backoff to iterative generator"
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api --checkpoint iterative-backoff attest
```
