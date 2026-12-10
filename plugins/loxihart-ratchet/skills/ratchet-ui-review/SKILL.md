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

- Capture baseline and candidate states across matching viewport widths, display scales, theme modes, locale and font scales, zoom levels (including `320px` mobile and `200%` zoom reflow when web layouts change), interaction states, and data states relevant to the slice (populated, empty, loading, or error when applicable).
- Store captured PNGs, DOM snapshots, or computed-style dumps inside `.ratchet/checkpoints/<id>/evidence/`, and pair visual captures with semantic-tree or runtime checks for accessible names, focus order, and touch targets whenever accessibility is in scope.
- Flag unintended layout shifts, clipped labels, missing focus rings, contrast regressions, or unrequested copy edits as concrete `findings` with file and selector locations.
- Emit a complete gate report JSON (`gate: "ui"`, `revision`, `actor`, `session`, `verdict`, `summary`, `findings`, and non-empty `artifacts` inside `evidence/`). When the host cannot render screens, save human-capture instructions under `evidence/` and record `"verdict": "blocked"` rather than marking the UI gate inapplicable.
