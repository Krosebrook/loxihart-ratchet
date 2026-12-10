---
name: ratchet-ui-review
description: Audit visual parity and accessible layout states between baseline and candidate UI captures for a Ratchet checkpoint. Use on checkpoints where plan.ui is true.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

# Visual parity and UI gate (`ratchet-ui-review`)

Compare equivalent baseline and candidate visual states after `behavior` passes on checkpoints with `"ui": true`.

## Comparison checklist

- Capture baseline and candidate states at matching viewport widths, theme modes, zoom levels (including `320px` mobile and `200%` zoom reflow when web layouts change), and data states (populated, empty, loading, error).
- Store captured PNGs, DOM snapshots, or computed-style dumps inside `.ratchet/checkpoints/<id>/evidence/`.
- Flag unintended layout shifts, clipped labels, missing focus rings, contrast regressions, or unrequested copy edits as concrete `findings` with file and selector locations.
- If the host environment cannot render or inspect screens, record `"verdict": "blocked"` with instructions for human capture rather than marking the UI gate inapplicable.
