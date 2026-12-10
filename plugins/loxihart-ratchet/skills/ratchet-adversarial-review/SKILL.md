---
name: ratchet-adversarial-review
description: Run an independent 3-layer adversarial code and evidence audit (`review-a` or `review-b`) on a Ratchet checkpoint in an isolated reviewer session.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

# Independent 3-layer adversarial review (`ratchet-adversarial-review`)

Challenge a candidate checkpoint from a fresh session isolated from `implementer_session`. Two passes by the implementer fail the Pawl Ledger self-review guard, and duplicated `review-a` / `review-b` summaries or claims fail the anti-rubber-stamp guard.

## Review protocol

- Audit the exact `git diff`, `plan.json`, surrounding callers, and `.ratchet/checkpoints/<id>/evidence/` files without editing repository source files.
- Never inspect the sibling reviewer's verdict before submitting your own report.
- Target concrete failure modes: auth or tenant-isolation leaks, race conditions, swallowed errors, injection sinks, stale caches, broken public signatures, and acceptance checks lacking actual runtime artifacts.

## Required 3-layer adversarial payload on passing reviews

When `"require_adversarial_layers": true` (default in v1.0.0), every passing `review-a` and `review-b` report must include an `"adversarial"` object validated by `checkpoint.py`:

1. `claims`: Non-empty array where every assertion begins with `[SOURCED] ` (citing an exact file, line, or test log) or `[GENERATED] ` (marking reviewer inference).
2. `counterexamples`: Non-empty array naming concrete mechanical conditions or thresholds (`>= 15` characters each) where the implementation would break or an alternative approach wins.
3. `contradictions`: Non-empty array where every line begins with `! ` documenting tensions against repository invariants (or `! None found after checking <specific files>`).
4. `agreement_streak`: Non-negative integer count of consecutive agreements in the review session. At `3` or higher, `streak_challenge` (`>= 20` characters) is mandatory and must state the strongest steelman case against merging.
