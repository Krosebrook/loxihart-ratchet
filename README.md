# Loxihart Ratchet

**Pawl Ledger checkpoint governance for AI coding agents.**

Loxihart Ratchet locks high-risk refactors and multi-file migrations into small, auditable slices. Work advances to the next slice only when the current checkpoint seats cleanly against a SHA-256 hash-chained Pawl Ledger: captured runtime behavior, visual parity when UI changes, two isolated adversarial reviews, and explicit human approval.

[Install](docs/installation.md) | [Method](docs/method.md) | [Compatibility](docs/compatibility.md) | [Walkthrough](examples/checkpoint-walkthrough.md) | [Lineage](docs/sources.md)

![License: MIT](https://img.shields.io/badge/license-MIT-026BD2)
![Format: Agent Skills](https://img.shields.io/badge/format-Agent%20Skills-0A0A0C)
![Version: 1.0.0](https://img.shields.io/badge/version-1.0.0-026BD2)

## Quick start

Requirements: Python 3.10+ and Git. Zero external Python packages or API keys are required at runtime.

```bash
git clone https://github.com/Krosebrook/loxihart-ratchet.git
cd loxihart-ratchet
python3 scripts/install.py --agent claude --project /abs/path/to/your-repo
```

Replace `claude` with `codex`, `gemini`, `antigravity`, `copilot`, `opencode`, `grok`, `kimi`, `qwen`, or `all`.

Or install directly from the Claude Code plugin marketplace:

```text
/plugin marketplace add Krosebrook/loxihart-ratchet
/plugin install loxihart-ratchet@loxihart-ratchet
```

## Six coordinated skills

| Skill | Slash command | Role in the checkpoint cycle |
| :--- | :--- | :--- |
| [`ratchet`](plugins/loxihart-ratchet/skills/ratchet/SKILL.md) | `/loxihart-ratchet:ratchet` | Drive the full checkpoint state machine |
| [`ratchet-plan`](plugins/loxihart-ratchet/skills/ratchet-plan/SKILL.md) | `/loxihart-ratchet:ratchet-plan` | Define bounded scope, baseline reference, and falsifiable criteria |
| [`ratchet-behavior`](plugins/loxihart-ratchet/skills/ratchet-behavior/SKILL.md) | `/loxihart-ratchet:ratchet-behavior` | Capture test and runtime evidence against the active snapshot |
| [`ratchet-ui-review`](plugins/loxihart-ratchet/skills/ratchet-ui-review/SKILL.md) | `/loxihart-ratchet:ratchet-ui-review` | Verify baseline vs. candidate UI captures and zoom reflow |
| [`ratchet-adversarial-review`](plugins/loxihart-ratchet/skills/ratchet-adversarial-review/SKILL.md) | `/loxihart-ratchet:ratchet-adversarial-review` | Challenge the diff from two isolated reviewer sessions |
| [`ratchet-memory`](plugins/loxihart-ratchet/skills/ratchet-memory/SKILL.md) | `/loxihart-ratchet:ratchet-memory` | Record verified invariants and resumption handoffs |

## Verification commands

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

## License and lineage

MIT licensed. Loxihart Ratchet originated as a fork of [jaleco8/helix-skills](https://github.com/jaleco8/helix-skills) (`25ff07b`, MIT, Copyright (c) 2026 Jesus Leon) and was rewritten in v1.0.0 by Loxihart with the hash-chained Pawl Ledger (`schema: 2`), strict brand-lane validation, and SHA-pinned CI. Conceptually informed by [Shopify Engineering's published Helix article](https://shopify.engineering/helix) with no Shopify code or affiliation.
