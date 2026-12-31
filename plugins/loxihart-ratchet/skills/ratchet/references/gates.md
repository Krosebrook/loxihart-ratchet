# Gate contracts and report schema

Every checkpoint runs an ordered sequence of gates bound to a single workspace `revision` SHA-256 digest:

1. `behavior` (mandatory; prefer `run-gate` so command exit status, output logs, and hygiene checks are archived automatically, or `record` with captured runtime output files)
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

`run-gate` executes the command in an isolated process group, verifies that no tracked or unignored files mutated during test execution, scans dirty and untracked files for high-confidence secrets (and em-dashes or bracket placeholders when `--check-slop` is set), writes command logs into `evidence/`, and appends the `pass`, `fail`, or `blocked` event into `ledger.jsonl`.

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

For `approval`, include `"authority": "human"` (or `"explicit-delegation"` naming the user's prior bounded instruction in `summary` and attached `evidence/`). After closing the checkpoint and committing the reviewed slice, call `attest` to emit `.ratchet/receipts/<slug>.json` (HMAC-signed when `RATCHET_RECEIPT_KEY` is set) and attach a `refs/notes/ratchet` Git note verified with `verify-receipt --require-git-note` (or `--require-hmac` in stateless CI).

### Node behavior checks

For Node 24 flat node:test suites, add this property to the approved plan
before snapshotting. The two names below are the complete expected set.

```json
{
  "node_tests": {
    "file": "tests/bounds.test.mjs",
    "names": ["clamps high", "keeps low"]
  }
}
```

Use run-gate with the normal actor and session arguments and
`--gate behavior --cmd "node --test tests/bounds.test.mjs"`. Direct node --test
behavior commands require a plan entry. The only supported extra option is
--test-reporter=tap before the file. Use one project-relative path without
spaces. With node_tests present the behavior gate runs the bundled guard,
rejects other commands and shell mode, and refuses manually recorded passes.
Review the command log for observed names, states, counts and block reasons.

Any missing, skipped, TODO, cancelled, failing, duplicate, unexpected,
nested or imported-helper case blocks a match; planned tests must be
registered directly in the approved file. Use t.plan and t.assert in reviewed tests.
On Node 24.22.3 the bundled preload records method names and outcomes without operands. Every passing test must complete at least one t.assert call. Caught failures, pending assertions and external assertion libraries alone block a match. Review the checks for business relevance.
The guard runs trusted code and does not provide isolation or authorize release.
Other plans using shell wrappers or package scripts retain exit-code semantics.
When delegating to an external verifier, require that verifier to enforce its
own approved test list. UI, independent reviews and approval remain separate.

Each guarded test must include at least one completed assertion beyond
`t.assert.ok`. A truthiness-only test blocks with `TRUTHINESS_ONLY`, even
for a real predicate. Compare the observed outcome with a reviewed expected
value or check an expected exception. Constant comparisons can still pass.
Use fault injection to check that the assertion detects a changed outcome.
