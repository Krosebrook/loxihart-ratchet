# Gate contracts and report schema

Every checkpoint runs an ordered sequence of gates bound to a single workspace `revision` SHA-256 digest:

1. `behavior` (mandatory; run automatically with `run-gate` or recorded via `record`)
2. `ui` (mandatory when `plan.ui` is `true`; omitted only when `plan.ui` is `false` with `ui_skip_reason`)
3. `review-a` (mandatory, isolated session `!= implementer_session`, 3-layer adversarial contract enforced)
4. `review-b` (mandatory, isolated session `!= implementer_session` and `!= review-a.session`, anti-rubber-stamp enforced)
5. `approval` (mandatory, `authority` in `["human", "explicit-delegation"]`)

## Executable behavior gate (`run-gate`)

Instead of hand-authoring `behavior` JSON reports, run the command through `checkpoint.py`:

```bash
python3 /abs/path/to/checkpoint.py --project /abs/path/to/repo --checkpoint limiter-int-math \
  run-gate --gate behavior --actor claude-code --session impl-session-01 \
  --cmd "python3 -m unittest discover -s tests -v" --check-slop
```

`run-gate` executes the command, verifies that no tracked or unignored files mutated during test execution, scans dirty files for high-confidence secrets (and em-dashes or bracket placeholders when `--check-slop` is set), writes command logs into `evidence/`, and appends the `pass` or `fail` event into `ledger.jsonl`.

## 3-layer adversarial review report (`review-a` and `review-b`)

```json
{
  "gate": "review-a",
  "revision": "<64-char-workspace-sha256>",
  "verdict": "pass",
  "actor": "gemini-4-carbon",
  "session": "critic-session-a",
  "summary": "Verified integer millisecond refill bounds and monotonic clock step.",
  "findings": [],
  "artifacts": [
    "evidence/review-a-notes.md"
  ],
  "adversarial": {
    "claims": [
      "[SOURCED] test_limiter.py passes 14/14 cases including zero-capacity burst rejection.",
      "[GENERATED] Integer millisecond division avoids IEEE-754 drift under sub-millisecond intervals."
    ],
    "counterexamples": [
      "Process suspension exceeding 2^63 ns would wrap fixed-width C timers, though Python int is arbitrary precision."
    ],
    "contradictions": [
      "! None found after checking src/limiter.py callers and public signature."
    ],
    "agreement_streak": 1
  }
}
```

When `agreement_streak` reaches `3` or higher, include `"streak_challenge"` (`>= 20` characters) presenting the strongest counter-argument before passing. Set `"require_adversarial_layers": false` in `plan.json` only when migrating legacy minimal fixtures.

## Approval and commit attestation

For `approval`, include `"authority": "human"` (or `"explicit-delegation"` naming the user's prior bounded instruction). Once closed, call `attest` to emit `.ratchet/receipts/<slug>.json` and attach a `refs/notes/ratchet` Git note verified in CI with `verify-receipt`.
