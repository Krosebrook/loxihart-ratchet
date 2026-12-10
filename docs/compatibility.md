# Host compatibility matrix

`scripts/install.py` places the canonical [Agent Skills](https://agentskills.io/specification) folders into each host's project-level discovery directory:

| Host surface | Target directory | Invocation pattern |
| :--- | :--- | :--- |
| Claude Code | `.claude/skills/` | `/loxihart-ratchet:ratchet` or natural language |
| Codex | `.agents/skills/` | `$ratchet` or bundled `.codex-plugin/plugin.json` |
| Gemini CLI | `.gemini/skills/` | Natural-language skill activation + CLI/MCP tools |
| Antigravity | `.agents/skills/` | Natural-language skill activation |
| GitHub Copilot | `.github/skills/` | Project skill context |
| OpenCode | `.opencode/skills/` | Project skill context |
| Grok Build | `.grok/skills/` | Project skill context |
| Kimi Code | `.agents/skills/` | Project skill context |
| Qwen Code | `.qwen/skills/` | Project skill context |

When multiple hosts share `.agents/skills/` (`codex`, `antigravity`, `kimi`), `scripts/install.py --agent all` deduplicates the destination automatically.

## Host capability fallbacks

On hosts without isolated subagents, prepare standalone review packets (see [examples/review-packet.md](../examples/review-packet.md)) and run `review-a` and `review-b` in two separate terminal sessions or with a human reviewer.

On hosts without browser capture tools, checkpoints with `"ui": true` stay `"blocked"` until baseline and candidate screenshots are placed into `.ratchet/checkpoints/<slug>/evidence/`.
