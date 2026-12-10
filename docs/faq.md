# Common questions on Loxihart Ratchet

## How does Loxihart Ratchet v1.0.0 differ from `jaleco8/helix-skills` and Shopify's Helix?

Shopify Engineering published an article in September 2026 describing their internal Helix workflow (small checkpoints, ordered verification gates, separate reviewers, and engineer sign-off). `jaleco8/helix-skills` (`0.1.0`) created an initial MIT-licensed community skill pack with a flat `state.json` helper.

Loxihart Ratchet `v1.0.0` replaces that flat helper and generic skill prose with the **Pawl Ledger architecture**:

- Append-only SHA-256 hash-chained `ledger.jsonl` (`schema: 2`) with `state.json` replay verification across archived gate reports and referenced evidence files.
- Executable `run-gate` command runner with process-tree timeout cleanup and built-in secret-leak plus prose-slop diff scanning instead of honor-system JSON claims alone.
- Enforced 3-layer adversarial review contract (`[SOURCED]`/`[GENERATED]` claims, mechanical counterexamples, `!` contradictions, Agreement Streak challenge, and cross-reviewer anti-rubber-stamp checks).
- Native zero-dependency Python stdlib MCP server (`pawl_mcp.py`) and commit-tree-bound Git attestation (`attest` / `verify-receipt`).

Neither project contains Shopify source code or internal prompts, and neither is affiliated with Shopify.

## Why is Jesus Leon's copyright line still in `LICENSE` after the v1.0.0 rewrite?

`Krosebrook/loxihart-ratchet` began as an MIT-licensed fork of `jaleco8/helix-skills@25ff07b`, and earlier commits in the repository history derive from that MIT release. Preserving `Copyright (c) 2026 Jesus Leon (original helix-skills)` alongside `Copyright (c) 2026 Kyle Rosebrook (Loxihart Ratchet)` honors the MIT License cleanly while giving users full open-source rights to every v1.0.0 Loxihart upgrade.

## Why use a SHA-256 hash chain (`ledger.jsonl`) for local files?

In flat JSON trackers, an over-eager coding agent that hits a failing gate often overwrites `state.json` directly to mark `"closed": true` or edits a saved report after changing a source file. In Pawl Ledger v1.0.0, every transition hashes the previous event's SHA-256, replays decision fields against `state.json`, and checks the Git working-tree digest. Modifying source code, `plan.json`, active `reports/` or referenced `evidence/` files, `state.json` decision fields, or `ledger.jsonl` breaks verification deterministically on `check` and `close`.

## Is the local ledger a security boundary against a malicious user with root shell access?

No. Any tool running locally under your own OS user account can be bypassed if someone deletes `.ratchet/` altogether and replays a brand-new chain. The Pawl Ledger stops **agent drift, context-window self-review, stale test claims, and accidental tampering**. Pair it with GitHub branch protection, required CI checks (`.github/workflows/validate.yml`), and `verify-receipt --require-hmac` in pull requests when you need remote enforcement.

## When should I skip Ratchet and just make a normal commit?

Skip Ratchet for single-line typo fixes, comment updates, dependency bumps already covered by CI, or exploratory throwaway prototypes. Use Ratchet when a change spans multiple callers, alters auth or data integrity logic, migrates an interface where parity matters, or carries real regression cost.

## What if my coding agent host cannot spawn isolated subagents for `review-a` and `review-b`?

Never let one session pretend to be two reviewers. Instead, have your active agent generate the review packet from [examples/review-packet.md](../examples/review-packet.md), open two fresh terminal tabs (for example one Gemini CLI session and one Claude Code or Codex session), run the reviews independently, and pass their JSON verdicts back to `checkpoint.py record`.

## What happens when `max_attempts` runs out?

`snapshot` refuses to increment past `max_attempts` (default `3`) and exits with code `2`. That hard stop prevents runaway token loops where an agent thrashes the codebase trying random fixes. Inspect the smallest failing reproduction in `evidence/`, decide whether to adjust the architecture or raise `max_attempts` in `plan.json`, and then take a new snapshot.

## How do I handle monorepos or Git submodules?

`checkpoint.py` requires `--project` to match `git rev-parse --show-toplevel`. Monorepos without submodules work out of the box from the top-level Git root. Tracked Git submodule directories are rejected during workspace fingerprinting, so in repositories that contain submodules run checkpoints inside each submodule's own Git root rather than at the parent repository root.
