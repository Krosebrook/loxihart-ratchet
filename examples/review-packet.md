# External adversarial review packet template

Hand this packet to an isolated reviewer session (`review-a` or `review-b`) when the active host cannot spawn subagents automatically:

```text
Role: Independent Ratchet adversarial reviewer (assign gate: review-a OR review-b)
Constraint: Do not modify files and do not read any other reviewer report.

Checkpoint slug: <slug>
Snapshot revision: <64-char-sha256>
Reference contract: <plan.reference>
Acceptance criteria:
- <criterion 1>
- <criterion 2>

Inspect:
1. git status --short --untracked-files=all && git diff HEAD (plus open every untracked path listed)
2. .ratchet/checkpoints/<slug>/plan.json
3. .ratchet/checkpoints/<slug>/evidence/

Save your written review notes to .ratchet/checkpoints/<slug>/evidence/<gate>.md, then return JSON with:
- gate ("review-a" or "review-b"), revision, verdict ("pass" | "fail" | "blocked"), actor, session
- summary, findings (empty array on "pass"; file, line, trigger, impact on "fail")
- artifacts: ["evidence/<gate>.md"]
- adversarial (required on "pass"): claims ("[SOURCED] ..." / "[GENERATED] ..."), counterexamples (>= 15 chars), contradictions ("! ..."), agreement_streak, and streak_challenge (>= 20 chars when agreement_streak >= 3)
```
