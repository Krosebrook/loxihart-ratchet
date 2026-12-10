# How the Ratchet and Pawl method works

Large AI-generated diffs fail in predictable ways: tests assert the happy path while missing edge regressions, agents review their own code inside a single poisoned context window, and late edits slip in after tests already ran.

Loxihart Ratchet enforces mechanical convergence across small slices:

1. Bounded tooth size (`ratchet-plan`): Split migrations and features into slices small enough that one test run and two focused diff reviews verify every line.
2. Pre-evidence workspace lock (`snapshot`): Hash every tracked file, unignored new file, symlink, file mode, and plan field into a 64-character `revision` digest before collecting proof.
3. Append-only hash chain (`ledger.jsonl`): Every ledger transition links `prev_sha256` to `event_sha256` and replays decision-bearing `state.json` fields. Out-of-band edits to `ledger.jsonl`, `state.json` decision fields, or active gate reports and referenced evidence files fail verification immediately.
4. Dual reviewer gates (`review-a`, `review-b`): Require two distinct reviewer session identifiers and non-duplicate summaries and claims on the active snapshot, paired with host-provided session isolation so reviewers do not inspect each other's verdict first.
5. Human authority (`approval` -> `close`): Engineers stay in control of commits and scope tradeoffs; delegated approval requires prior user authorization scoped to named checkpoints or a finite slice count.
