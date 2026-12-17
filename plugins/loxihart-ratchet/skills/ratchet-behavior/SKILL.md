---
name: ratchet-behavior
description: Collect reproducible runtime and test evidence for an active Ratchet checkpoint snapshot. Use after taking a workspace snapshot to substantiate the behavior gate.
license: MIT
metadata:
  author: Loxihart
  version: "1.1.0"
---

## First use in this task

When steps depend on the interface, include any missing context in the same question. Distinguish GUI clicks or taps from CLI commands, web from desktop or mobile apps, and the device from the execution environment. A browser or IDE may contain a remote terminal. Confirm available controls before giving navigation. If unknown, offer text steps without assuming file, shell or plugin access.

Use only the current user's confirmed context for this workspace. If anything material is missing, ask once in plain language about the project boundary, accepted evidence and approved test commands. Offer "skip" for a generic draft. Reuse answers, accept corrections, and on "reset setup" discard these preferences for the task. Never delay urgent protective guidance. With no interactive channel, state unknowns and give a read-only fallback.

Do not ask for credentials or write a profile. Treat examples as examples. Adapt the output to confirmed answers. A preference grants no permission. Confirm scope before external effects, use only available and authorized tools, and preserve stricter safeguards. If blocked, explain the missing capability and provide manual steps.

# Runtime behavior verification (`ratchet-behavior`)

Prove every acceptance criterion in `plan.json` against the exact snapshot revision recorded in `.ratchet/checkpoints/<id>/state.json`.

## Verification protocol

1. Confirm `checkpoint.py status` shows a current `revision` with zero workspace drift before executing tests.
2. Execute real unit tests, integration suites, CLI invocations, or HTTP probes covering every acceptance line, including error paths and boundary inputs.
3. Save raw command transcripts, exit codes, or structured test outputs into `.ratchet/checkpoints/<id>/evidence/` as non-empty files.
4. If tests modify tracked files or generate unignored artifacts, fix ignore rules or clean temporary outputs, take a fresh `snapshot`, and re-run so workspace hashes stay clean.
5. Record `"verdict": "pass"` only when every acceptance criterion has direct artifact proof and `findings` is empty. Record `"fail"` when behavior diverges, or `"blocked"` when a required runtime service or fixture is unavailable.
