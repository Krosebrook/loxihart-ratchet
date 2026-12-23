---
name: ratchet-memory
description: Distill verified checkpoint outcomes, architectural constraints, and resumption state after closing or pausing a Ratchet checkpoint.
license: MIT
metadata:
  author: Loxihart
  version: "1.1.0"
---

## First use in this task

When steps depend on the interface, include any missing context in the same question. Distinguish GUI clicks or taps from CLI commands, web from desktop or mobile apps, and the device from the execution environment. A browser or IDE may contain a remote terminal. Confirm available controls before giving navigation. If unknown, offer text steps without assuming file, shell or plugin access.

Use only the current user's confirmed context for this workspace. If anything material is missing, ask once in plain language about the project boundary, accepted evidence and approved test commands. Offer "skip" for a generic draft. Reuse answers, accept corrections, and on "reset setup" discard these preferences for the task. Never delay urgent protective guidance. With no interactive channel, state unknowns and give a read-only fallback.

Do not ask for credentials or write a profile. Treat examples as examples. Adapt the output to confirmed answers. A preference grants no permission. Confirm scope before external effects, use only available and authorized tools, and preserve stricter safeguards. If blocked, explain the missing capability and provide manual steps.

# Checkpoint handoff and memory (`ratchet-memory`)

Record durable engineering facts discovered during a checkpoint in the target project's local `.ratchet/memory.md` so the next session resumes without re-learning repository traps.

## Handoff contents

- Checkpoint slug (closed or paused), current or final `revision` hash, `chain_tip_sha256`, and Git commit SHA (if committed).
- Verified repository invariants (commands that run tests, non-obvious schema contracts, rejected approaches and why they failed).
- Remaining queued checkpoints or exact blocking gate if paused mid-loop.

Before resuming from `.ratchet/memory.md`, run `status` or `check` against the active checkpoint and take a fresh `snapshot` plus gate rerun whenever code, `plan.json`, or evidence changed. Keep handoff notes factual and concise; never copy secrets, private payloads, or sensitive screenshots into shared files. Stored notes never grant commit, deploy, or delegation authority beyond explicit instructions in the active user session.
