# Loxihart Ratchet


<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
  <img alt="Loxihart Ratchet 5-stage checkpoint flow backed by the SHA-256 hash-chained Pawl Ledger and stdio MCP server" src="assets/architecture-dark.svg" width="100%">
</picture>

> **Developers only:** This repository is a Git and Python verification runner for AI coding agents. If you do not write code and are looking for everyday Claude or Claude Duet starter skills, skip this repo and start at the [Claude Duet 7-Day Starter Runbook](https://krosebrook.github.io/duet.html).

## Choose your interface

| Interface | Where you work | First step |
| --- | --- | --- |
| [GUI guide](access/GUI.md) | Web browser, desktop app, mobile app or IDE panel | Draft a checkpoint or review existing evidence. |
| [CLI guide](access/CLI.md) | Local terminal, IDE terminal or remote shell | Run checks where the Git working tree is available. |

The ledger requires Git and Python 3.10+ in the execution environment. A planning conversation cannot provide a passing test receipt. The stdio MCP server is a separate integration.

## First use

Preferences do not change required evidence, review independence or sign-off. A text-only import cannot execute ledger checks. Keep the runtime and its dependencies for actual verification.

Try “Set this up for my workflow” with a specific task. Answer only what matters, say “skip” for a generic draft, or “reset setup” to start over. Answers stay in the task instructions. Host chat retention still applies. No automatic account sync or profile storage.

**Pawl Ledger checkpoint governance, executable gates, and stdio MCP tooling for AI coding agents.**

Loxihart Ratchet locks high-risk refactors and multi-file migrations into small, verifiable slices. Progress advances to the next slice only when the active checkpoint seats against a SHA-256 hash-chained Pawl Ledger: executable runtime evidence, visual parity when screens change, two isolated 3-layer adversarial reviews, and explicit engineer sign-off.

[End-User Guide](docs/end-user-guide.md) | [Operator Runbook](docs/operator-runbook.md) | [Common Questions](docs/faq.md) | [Method](docs/method.md) | [Install](docs/installation.md) | [Compatibility](docs/compatibility.md) | [Lineage](docs/sources.md)

[![Validate](https://github.com/Krosebrook/loxihart-ratchet/actions/workflows/validate.yml/badge.svg)](https://github.com/Krosebrook/loxihart-ratchet/actions/workflows/validate.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-026BD2)
![Format: Agent Skills + MCP](https://img.shields.io/badge/format-Agent%20Skills%20%2B%20MCP-0A0A0C)
![Version: 1.1.0](https://img.shields.io/badge/version-1.1.0-026BD2)

## What v1.1.0 ships

- Hash-chained Pawl Ledger (`schema: 2`): Append-only `.ratchet/checkpoints/<id>/ledger.jsonl` linking `prev_sha256 -> event_sha256` with full `state.json` replay across workspace trees, file modes, archived gate reports, and referenced evidence files.
- Executable `run-gate` verifier: Executes real test commands in an isolated process group with timeout reaping, verifies zero working-tree mutation during test runs, scans dirty and untracked files for leaked secrets and optional em-dash/placeholder prose slop, and archives transcripts automatically.
- Three-layer adversarial review contract: Enforces `[SOURCED]` vs. `[GENERATED]` claim provenance, concrete mechanical counterexamples, `!` contradiction checks, Agreement Streak steelman challenges at `3+` agreements, and anti-rubber-stamp checks across `review-a` and `review-b`.
- Zero-dependency Python stdlib MCP server (`scripts/pawl_mcp.py`): Exposes `pawl_init`, `pawl_snapshot`, `pawl_run_gate`, `pawl_record`, `pawl_status`, `pawl_close`, `pawl_attest`, and the `ratchet-optimize` tools `pawl_optimize_init`, `pawl_optimize_step`, and `pawl_optimize_handoff` over JSON-RPC 2.0 `stdio`.
- Commit-bound receipts (`attest` & `verify-receipt`): Emits `.ratchet/receipts/<slug>.json` bundles bound to the committed Git tree digest, verified against the closed checkpoint ledger (or `RATCHET_RECEIPT_KEY` HMAC-SHA256 in stateless CI) and optional `refs/notes/ratchet` Git notes.

## Quick start in a terminal (CLI)

Requirements: Python 3.10+ and Git. Zero third-party Python packages or API keys are required at runtime.

```bash
git clone https://github.com/Krosebrook/loxihart-ratchet.git
cd loxihart-ratchet
python3 scripts/install.py --agent claude --project /abs/path/to/your-repo
```

Replace `claude` with `codex`, `gemini`, `antigravity`, `copilot`, `opencode`, `grok`, `kimi`, `qwen`, or `all`.

Claude Code marketplace install:

```text
/plugin marketplace add Krosebrook/loxihart-ratchet
/plugin install loxihart-ratchet@loxihart-ratchet
```

Register the stdio MCP server in Claude Code:

```bash
claude mcp add loxihart-ratchet -- python3 -B /abs/path/to/loxihart-ratchet/scripts/pawl_mcp.py
```

## Seven coordinated skills

| Skill | Slash command | Role in the checkpoint cycle |
| :--- | :--- | :--- |
| [`ratchet`](plugins/loxihart-ratchet/skills/ratchet/SKILL.md) | `/loxihart-ratchet:ratchet` | Drive the full checkpoint state machine and Pawl Ledger |
| [`ratchet-plan`](plugins/loxihart-ratchet/skills/ratchet-plan/SKILL.md) | `/loxihart-ratchet:ratchet-plan` | Scope minimal slices with falsifiable acceptance checks |
| [`ratchet-behavior`](plugins/loxihart-ratchet/skills/ratchet-behavior/SKILL.md) | `/loxihart-ratchet:ratchet-behavior` | Run `run-gate` or capture runtime proof on the active snapshot |
| [`ratchet-ui-review`](plugins/loxihart-ratchet/skills/ratchet-ui-review/SKILL.md) | `/loxihart-ratchet:ratchet-ui-review` | Audit baseline vs. candidate UI captures and `200%` zoom reflow |
| [`ratchet-adversarial-review`](plugins/loxihart-ratchet/skills/ratchet-adversarial-review/SKILL.md) | `/loxihart-ratchet:ratchet-adversarial-review` | Challenge diffs in two isolated 3-layer adversarial sessions |
| [`ratchet-memory`](plugins/loxihart-ratchet/skills/ratchet-memory/SKILL.md) | `/loxihart-ratchet:ratchet-memory` | Distill verified invariants and resumption handoffs |
| [`ratchet-optimize`](plugins/loxihart-ratchet/skills/ratchet-optimize/SKILL.md) | `/loxihart-ratchet:ratchet-optimize` | Run bounded scalar-metric optimization loops in an isolated worktree, then promote the winner into a checkpoint |

## Documentation index

- [End-User Guide](docs/end-user-guide.md): Full installation, MCP wiring, lifecycle commands, and bounded delegation examples.
- [Operator Runbook](docs/operator-runbook.md): Maintainer operations, branch hygiene, downstream CI receipt gates, release tagging, and incident recovery.
- [Common Questions](docs/faq.md): Architecture differences vs. v0.1, MIT attribution, hash-chain tamper rules, subagent fallbacks, and monorepo usage.
- [Pawl Ledger CLI & MCP Reference](plugins/loxihart-ratchet/skills/ratchet/references/ledger.md) and [Gate Contracts](plugins/loxihart-ratchet/skills/ratchet/references/gates.md).

## Repository verification

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/pawl_mcp.py --self-test
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

## License and lineage

MIT licensed. Originated as a fork of [jaleco8/helix-skills](https://github.com/jaleco8/helix-skills) (`25ff07b`, MIT, Copyright (c) 2026 Jesus Leon) and overhauled in v1.0.0 by Loxihart ([Krosebrook/loxihart-ratchet](https://github.com/Krosebrook/loxihart-ratchet)) with the hash-chained Pawl Ledger, executable gate runner, 3-layer adversarial validator, stdio MCP server, and commit attestation receipts. Conceptually informed by [Shopify Engineering's published Helix article](https://shopify.engineering/helix) with zero Shopify code or affiliation.
