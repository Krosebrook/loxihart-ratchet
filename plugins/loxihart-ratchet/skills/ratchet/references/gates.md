# Gate contracts and report schema

Every checkpoint runs an ordered sequence of gates bound to a single workspace `revision` SHA-256 digest:

1. `behavior` (mandatory)
2. `ui` (mandatory when `plan.ui` is `true`; omitted only when `plan.ui` is `false` with `ui_skip_reason`)
3. `review-a` (mandatory, isolated session `!= implementer_session`)
4. `review-b` (mandatory, isolated session `!= implementer_session` and `!= review-a.session`)
5. `approval` (mandatory, `authority` in `["human", "explicit-delegation"]`)

## Standard gate report JSON

```json
{
  "gate": "behavior",
  "revision": "<64-char-workspace-sha256>",
  "verdict": "pass",
  "actor": "gemini-cli",
  "session": "impl-session-01",
  "summary": "All 14 rate-limiter unit and boundary tests passed on Python 3.12.",
  "findings": [],
  "artifacts": [
    "evidence/pytest-limiter.txt"
  ]
}
```

For `approval`, include `"authority": "human"` (or `"explicit-delegation"` referencing the user's bounded delegation message) and attach the approval note in `evidence/`.

## Invalidation rules

- Any change to tracked files, unignored untracked files, file executable permissions, symlinks, or `plan.json` changes the workspace digest and invalidates every gate.
- Editing or truncating any file inside `evidence/` or `reports/` breaks its stored SHA-256 digest and marks the gate stale.
- Recording a new report for an upstream gate (for example `behavior`) clears downstream verdicts (`ui`, `review-a`, `review-b`, `approval`) automatically.

## Manual fallback when Git or Python is absent

When working inside an restricted sandbox lacking Python 3.10+ or Git, maintain the exact same gate sequence in `.ratchet/manual-<slug>.md`, attach raw command transcripts, and label the ledger `MANUAL-UNHASHED` in the engineer handoff.
