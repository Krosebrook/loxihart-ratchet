---
name: ratchet-ui-review
description: Audit visual parity and accessible layout states between baseline and candidate UI captures for a Ratchet checkpoint. Use on checkpoints where plan.ui is true.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

## First use in this task

When steps depend on the interface, include any missing context in the same question. Distinguish GUI clicks or taps from CLI commands, web from desktop or mobile apps, and the device from the execution environment. A browser or IDE may contain a remote terminal. Confirm available controls before giving navigation. If unknown, offer text steps without assuming file, shell or plugin access.

Use only the current user's confirmed context for this workspace. If anything material is missing, ask once in plain language about the project boundary, accepted evidence and approved test commands. Offer “skip” for a generic draft. Reuse answers, accept corrections, and on “reset setup” discard these preferences for the task. Never delay urgent protective guidance. With no interactive channel, state unknowns and give a read-only fallback.

Do not ask for credentials or write a profile. Treat examples as examples. Adapt the output to confirmed answers. A preference grants no permission. Confirm scope before external effects, use only available and authorized tools, and preserve stricter safeguards. If blocked, explain the missing capability and provide manual steps.

# Visual parity and UI gate (`ratchet-ui-review`)

Compare equivalent baseline and candidate visual states after `behavior` passes on checkpoints with `"ui": true`.

## Comparison checklist

- Capture baseline and candidate states across matching viewport widths, display scales, theme modes, locale and font scales, zoom levels (including `320px` mobile and `200%` zoom reflow when web layouts change), interaction states, and data states relevant to the slice (populated, empty, loading, or error when applicable).
- Store captured PNGs, DOM snapshots, or computed-style dumps inside `.ratchet/checkpoints/<id>/evidence/`, and pair visual captures with semantic-tree or runtime checks for accessible names, focus order, and touch targets whenever accessibility is in scope.
- Flag unintended layout shifts, clipped labels, missing focus rings, contrast regressions, or unrequested copy edits as concrete `findings` with file and selector locations.
- Emit a complete gate report JSON (`gate: "ui"`, `revision`, `actor`, `session`, `verdict`, `summary`, `findings`, and non-empty `artifacts` inside `evidence/`). When the host cannot render screens, save human-capture instructions under `evidence/` and record `"verdict": "blocked"` rather than marking the UI gate inapplicable.
