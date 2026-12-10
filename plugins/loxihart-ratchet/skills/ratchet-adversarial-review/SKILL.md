---
name: ratchet-adversarial-review
description: Run an independent adversarial code and evidence audit (`review-a` or `review-b`) on a Ratchet checkpoint in a separate reviewer session.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

# Independent adversarial review (`ratchet-adversarial-review`)

Challenge a candidate checkpoint from a fresh session isolated from the implementer. Running two passes inside the implementer's own context is self-review and fails the Pawl Ledger session check.

## Reviewer protocol

- Inspect the exact `git diff`, `plan.json`, surrounding callers, and `.ratchet/checkpoints/<id>/evidence/` artifacts without editing repository files.
- Do not inspect the sibling reviewer's report (`review-a` vs `review-b`) prior to submitting your initial verdict.
- Hunt for high-consequence defects: auth or tenant-isolation gaps, race conditions, silent error swallowing, injection sinks, stale cache paths, broken public contracts, and acceptance claims lacking actual evidence in `evidence/`.
- Separate actionable defects (placed in `findings`, forcing `"verdict": "fail"`) from conscious scope tradeoffs documented in `summary`. Never fabricate nitpicks to appear thorough, and never rubber-stamp unverified diffs.
- If the host cannot spawn isolated subagent sessions, generate a standalone review packet so the user can run `review-a` and `review-b` in separate agent terminals or human reviews.
