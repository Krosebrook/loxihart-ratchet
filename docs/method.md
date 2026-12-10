# How the Ratchet and Pawl method works

Large AI-generated diffs fail in predictable ways: tests assert the happy path while missing edge regressions, agents review their own code inside a single poisoned context window, and late edits slip in after tests already ran.

Loxihart Ratchet enforces mechanical convergence across small slices:

1. Bounded tooth size (`ratchet-plan`): Split migrations and features into slices small enough that one test run and two focused diff reviews verify every line.
2. Pre-evidence workspace lock (`snapshot`): Hash every tracked file, unignored new file, symlink, file mode, and plan field into a 64-character `revision` digest before collecting proof.
3. Append-only hash chain (`ledger.jsonl`): Every ledger transition links `prev_sha256` to `event_sha256`. Out-of-band edits to `state.json`, `ledger.jsonl`, archived gate reports, or evidence files fail verification immediately.
4. Dual isolated reviews (`review-a`, `review-b`): Two independent reviewer sessions audit the exact same snapshot without seeing each other's verdict first.
5. Human authority (`approval` -> `close`): Engineers stay in control of commits and scope tradeoffs, with optional bounded delegation for named slices.
