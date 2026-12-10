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

3. **Archive runtime proof and record `behavior`**:

```bash
pytest -q tests/test_retry.py > /work/payments-api/.ratchet/checkpoints/iterative-backoff/evidence/pytest.txt
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api \
  --checkpoint iterative-backoff \
  record --report /tmp/behavior.json
```

4. **Collect `review-a` and `review-b` from two isolated reviewer sessions**, archiving each review write-up inside `evidence/`, then record `approval` after human inspection and seal the slice:

```bash
python3 /opt/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
  --project /work/payments-api \
  --checkpoint iterative-backoff \
  close
```
