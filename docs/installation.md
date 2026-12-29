# Installation and upgrades

Loxihart Ratchet requires Python 3.10+ and Git. Neither `scripts/install.py` nor `checkpoint.py` installs third-party runtime packages.

## Install into a project repository

Clone `Krosebrook/loxihart-ratchet` once and install the seven skills into your target repository:

```bash
git clone https://github.com/Krosebrook/loxihart-ratchet.git
cd loxihart-ratchet
python3 scripts/install.py --agent claude --project /abs/path/to/your-repo
```

Supported `--agent` values: `antigravity`, `claude`, `codex`, `copilot`, `gemini`, `grok`, `kimi`, `opencode`, `qwen`, or `all`.

- Preview file writes without touching disk: add `--dry-run`.
- Upgrade an older Ratchet version in place: add `--force`. Without `--force`, `install.py` runs a preflight tree diff and aborts cleanly before writing any file if a destination skill differs.
- Repeating the same install command on an up-to-date target is an idempotent no-op.

## Claude Code plugin marketplace

Inside Claude Code, register the repository marketplace and install `loxihart-ratchet`:

```text
/plugin marketplace add Krosebrook/loxihart-ratchet
/plugin install loxihart-ratchet@loxihart-ratchet
```

Existing installs of the legacy `ratchet` plugin name migrate automatically through the `.claude-plugin/marketplace.json` `renames` map.
