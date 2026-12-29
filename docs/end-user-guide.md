# End-user guide

Loxihart Ratchet keeps AI coding agents honest on complex refactors and multi-file migrations. Instead of trusting a 900-line single-shot diff, you lock work into small checkpoints where every slice proves runtime behavior and survives two isolated adversarial reviews before advancing.

## 1. Choose how to install Ratchet

Requirements: Python 3.10+ and Git. No `pip` packages or API keys are required to run the installer or Pawl Ledger CLI and MCP server.

### Option A: Install skills into your project (`9` supported agent hosts)

```bash
git clone https://github.com/Krosebrook/loxihart-ratchet.git
cd loxihart-ratchet
python3 scripts/install.py --agent claude --project /abs/path/to/your-project
```

Supported `--agent` flags: `claude`, `codex`, `gemini`, `antigravity`, `copilot`, `opencode`, `grok`, `kimi`, `qwen`, or `all`. Add `--dry-run` to preview paths before writing, or `--force` when upgrading an older Ratchet release.

### Option B: Claude Code plugin marketplace

```text
/plugin marketplace add Krosebrook/loxihart-ratchet
/plugin install loxihart-ratchet@loxihart-ratchet
```

### Option C: Connect the Pawl MCP server

Point any MCP client (`claude mcp add`, Gemini CLI `settings.json`, or Codex MCP config) at `python3 -B /abs/path/to/loxihart-ratchet/scripts/pawl_mcp.py`. Your agent gains ten typed tools: `pawl_init`, `pawl_snapshot`, `pawl_run_gate`, `pawl_record`, `pawl_status`, `pawl_close`, `pawl_attest`, `pawl_optimize_init`, `pawl_optimize_step`, and `pawl_optimize_handoff`. If `ratchet-optimize` is not installed beside `ratchet`, the three `pawl_optimize_*` tools are left out and the other seven still work.

## 2. Add `.ratchet/` to `.gitignore`

Keep active workspace logs and local session IDs out of source control:

```bash
echo ".ratchet/" >> /abs/path/to/your-project/.gitignore
```

If your team verifies closed Pawl Receipts in CI, allowlist `.ratchet/receipts/*.json` with `!.ratchet/receipts/` or `git add -f .ratchet/receipts/<slug>.json`.

## 3. Run your first checkpoint from start to finish

### Step 1: Kick off via natural language or slash command

Open your coding agent inside your repository and prompt:

> Use Ratchet to migrate `src/auth/token.py` to constant-time HMAC comparison. Start with Checkpoint 1, run tests through `run-gate`, enforce the 3-layer adversarial contract across two isolated review sessions, and stop for my approval before committing.

In Claude Code, you can also invoke `/loxihart-ratchet:ratchet` directly (or `$ratchet` in Codex).

### Step 2: Plan and initialize (`init`)

The agent writes a small `plan.json` defining observable `acceptance` checks, `ui` boolean (`true` or `false` with `ui_skip_reason`), `implementer_session`, and `max_attempts` (default `3`), then initializes the hash-chained ledger:

```bash
python3 .claude/skills/ratchet/scripts/checkpoint.py \
  --project . --checkpoint hmac-constant-time init --plan /tmp/plan.json
```

### Step 3: Implement and freeze the workspace (`snapshot`)

After editing only the files needed for Checkpoint 1, freeze the revision hash before running tests:

```bash
python3 .claude/skills/ratchet/scripts/checkpoint.py \
  --project . --checkpoint hmac-constant-time snapshot
```

### Step 4: Execute the behavior gate (`run-gate`)

Run your real test suite through `run-gate`:

```bash
python3 .claude/skills/ratchet/scripts/checkpoint.py \
  --project . --checkpoint hmac-constant-time run-gate \
  --gate behavior --actor claude-code --session impl-01 \
  --cmd "python3 -m unittest discover -s tests -v" --check-slop
```

`run-gate` captures stdout/stderr streams and exit status into `evidence/`, scans changed files for accidentally pasted API keys or em-dash/placeholder slop, and records `pass` or `fail` into `ledger.jsonl`.

### Step 5: UI verification (when `plan.ui` is `true`)

Capture matching baseline and candidate screenshots (including mobile `320px` and `200%` zoom reflow for web changes) into `.ratchet/checkpoints/<slug>/evidence/` and record the `ui` report.

### Step 6: Two isolated 3-layer adversarial reviews (`review-a` and `review-b`)

Run two separate reviewer subagents (or two separate terminal sessions using [examples/review-packet.md](../examples/review-packet.md)). Each reviewer audits the diff and `evidence/` independently and submits:

- `claims` prefixed with `[SOURCED] ` or `[GENERATED] `
- `counterexamples` naming concrete mechanical failure conditions
- `contradictions` prefixed with `! `
- `agreement_streak` (plus `streak_challenge` whenever consecutive agreements reach `3+`)

If either reviewer finds a real bug, fix the code, run `snapshot` (incrementing the attempt counter), and re-run from `behavior`.

### Step 7: Approve, close, and attest

Review the concise diff summary and gate artifacts. Once satisfied, record `approval` (`"authority": "human"`), run `close`, optionally generate a commit receipt with `attest`, and commit the clean slice before moving to Checkpoint 2.

## 4. Delegating multiple checkpoints safely

When you want an agent to advance across two or three well-understood slices without pausing after each one, grant **explicit bounded delegation** in your prompt:

> I delegate approval for Checkpoints 1 and 2 (`schema-types` and `adapter-read-path`) up to 3 attempts each, provided `run-gate` and both independent adversarial reviews pass with zero findings. Stop for human approval before Checkpoint 3.

The agent archives your delegation quote inside `evidence/` and sets `"authority": "explicit-delegation"`. Passing tests or silence never count as delegation on their own.
