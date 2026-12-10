---
name: ratchet
description: Execute migrations and high-blast-radius refactors through Pawl Ledger checkpoints and ordered verification gates. Activate when the user asks for Ratchet, Pawl checkpoints, or gated step-by-step code convergence.
license: MIT
metadata:
  author: Loxihart
  version: "1.0.0"
---

# Loxihart Ratchet

Advance risky engineering work one bounded checkpoint at a time. Like a mechanical ratchet and pawl, progress locks forward only when the active tooth seats against hard proof: reproducible runtime behavior, visual parity when screens change, two independent adversarial reviews, and explicit engineer sign-off.

## Grounding before code

Read the target codebase and existing test suites alongside repository rules first. When migrating or refactoring, treat current production behavior as the baseline contract. When building net-new functionality, anchor against the user's written specification. Log deliberate behavior changes in the checkpoint plan instead of smuggling silent product alterations into a refactor.

Draft the slice with `ratchet-plan` and initialize the ledger from [the starter plan schema](assets/plan.json). Resolve this skill directory to an absolute path before calling `scripts/checkpoint.py`, and always pass `--project` pointing to the target repository root. See [Pawl Ledger CLI reference](references/ledger.md) and [Gate contracts](references/gates.md) for exact schemas. Keep `.ratchet/` out of public commits unless sanitized on purpose.

## Ordered checkpoint cycle

1. Define a single reviewable slice with observable acceptance checks, affected paths, baseline reference, and retry ceiling (default `3` snapshots). Write zero speculative scaffolding for future slices.
2. Take a workspace `snapshot` after editing code and before running verification. Every tracked file, unignored new file, executable bit, deletion, and plan field hashes into the snapshot revision.
3. Prove runtime behavior with `ratchet-behavior`. Type-checking or syntax compilation alone never satisfies the behavior gate.
4. Run `ratchet-ui-review` whenever rendered markup, styling, terminal layout, or user-visible state changes. Logic-only slices set `"ui": false` with a concrete `ui_skip_reason`. Missing screenshot tooling records `blocked`, never `pass`.
5. Run two independent `ratchet-adversarial-review` passes (`review-a` and `review-b`) in separate reviewer contexts against the same revision diff and captured test artifacts. Never share one reviewer's conclusions with the other before both verdicts land, and never simulate two reviewers inside a single agent session.
6. Fix every defect reported by tests or reviewers, take a new `snapshot`, and rerun the gate chain from `behavior`. Any file or plan edit invalidates earlier gate approvals. If attempts hit `max_attempts`, halt and present the smallest reproducible blocker to the engineer.
7. Present the diff summary and artifact receipts alongside open tradeoffs for `approval`. Human sign-off is required unless the user granted bounded prior delegation naming exact checkpoints or a finite slice count.
8. Run `check` and `close` on the ledger. Commit only the files belonging to the closed slice when the user authorized commits, then hand off context via `ratchet-memory`.

## Capability boundaries

Skills supply deterministic rules and local scripts; the host runtime supplies shell execution and subagent isolation alongside browser capture and Git credentials. Never claim a subagent or external tool executed when it did not. The Pawl Ledger chains every event with SHA-256 hashes to catch stale evidence or out-of-band file edits. Remote CI workflows and branch protection enforce repository boundaries outside the local workspace.
