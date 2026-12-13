---
name: ratchet-plan
description: Decompose a migration, refactor, or feature into minimal Pawl Ledger checkpoints with falsifiable acceptance criteria. Use before editing code in a Ratchet workflow or when scoping checkpoints alone.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

## First use in this task

When steps depend on the interface, include any missing context in the same question. Distinguish GUI clicks or taps from CLI commands, web from desktop or mobile apps, and the device from the execution environment. A browser or IDE may contain a remote terminal. Confirm available controls before giving navigation. If unknown, offer text steps without assuming file, shell or plugin access.

Use only the current user's confirmed context for this workspace. If anything material is missing, ask once in plain language about the project boundary, accepted evidence and approved test commands. Offer “skip” for a generic draft. Reuse answers, accept corrections, and on “reset setup” discard these preferences for the task. Never delay urgent protective guidance. With no interactive channel, state unknowns and give a read-only fallback.

Do not ask for credentials or write a profile. Treat examples as examples. Adapt the output to confirmed answers. A preference grants no permission. Confirm scope before external effects, use only available and authorized tools, and preserve stricter safeguards. If blocked, explain the missing capability and provide manual steps.

# Checkpoint decomposition (`ratchet-plan`)

Scope the smallest change that leaves the codebase in a runnable, testable state and proves a real requirement.

## Scoping rules

- Inspect callers, schemas, and existing test suites before writing the plan.
- Pick a concrete `reference`: the legacy module path and test suite for refactors, or the approved spec section for new features.
- Write `acceptance` items as observable inputs and outputs (HTTP status codes, CLI exit codes, returned payloads, DOM states, or SQL row invariants) instead of vague implementation intentions.
- Set `"ui": true` if any rendered component, stylesheet, CLI table formatting, or visual state can change; otherwise set `"ui": false` and record a specific `ui_skip_reason`.
- Record the real `implementer_session` identifier, keep `"require_adversarial_layers": true`, and set `max_attempts` (default `3`, maximum `20`).

## Output

Write `plan.json` for Checkpoint 1 and initialize it with `python3 <ratchet-skill-dir>/scripts/checkpoint.py --project <git-root> --checkpoint <kebab-slug> init --plan <path>`. Sketch later checkpoints as a short ordered queue of titles without locking brittle details before Checkpoint 1 closes.
