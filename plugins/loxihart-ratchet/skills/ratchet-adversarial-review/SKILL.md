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

- Audit `git status --short --untracked-files=all`, `git diff HEAD` (plus untracked files), `plan.json`, surrounding callers, and `.ratchet/checkpoints/<id>/evidence/` files without editing repository source files.
- Never inspect the sibling reviewer's verdict before submitting your own report.
- Target concrete failure modes: auth or tenant-isolation leaks, race conditions, swallowed errors, injection sinks, stale caches, broken public signatures, and acceptance checks lacking actual runtime artifacts.
- Save your review notes under `.ratchet/checkpoints/<id>/evidence/<gate>.md` and return a JSON gate report with `gate` (`review-a` or `review-b`), `revision`, `actor`, `session`, `verdict`, `summary`, `findings`, `artifacts`, and `adversarial`. If the host cannot create isolated sessions, supply the review packet for an external reviewer and leave the gate pending.

## Required 3-layer adversarial payload on passing reviews

When `"require_adversarial_layers": true` (default in v1.0.0), `checkpoint.py` enforces structural schema rules on the `"adversarial"` object while the reviewer supplies substantive technical content:

1. `claims`: Non-empty array where every assertion begins with `[SOURCED] ` (citing an exact file, line, or test log) or `[GENERATED] ` (marking reviewer inference).
2. `counterexamples`: Non-empty array naming concrete mechanical conditions or thresholds (`>= 15` characters each) where the implementation would break or an alternative approach wins.
3. `contradictions`: Non-empty array where every line begins with `! ` documenting tensions against repository invariants (or `! None found after checking <specific files>`).
4. `agreement_streak`: Reviewer-reported non-negative integer count of consecutive agreements in the review session. When reported at `3` or higher, `checkpoint.py` requires `streak_challenge` (`>= 20` characters) stating the strongest steelman case against merging.
