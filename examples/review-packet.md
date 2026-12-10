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
1. git status --short && git diff
2. .ratchet/checkpoints/<slug>/plan.json
3. .ratchet/checkpoints/<slug>/evidence/

Return JSON matching the Ratchet gate report schema with verdict ("pass" | "fail" | "blocked"),
your distinct session identifier, concrete findings (file, line, trigger, impact), and saved
review artifact path under .ratchet/checkpoints/<slug>/evidence/.
```
