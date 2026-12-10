# Pawl Ledger CLI and MCP reference

`plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py` and `pawl_mcp.py` run on the Python 3.10+ standard library and `git`.

## Directory layout in target project

```text
.ratchet/
  checkpoints/
    <slug>/
      plan.json        # Validated checkpoint scope and acceptance contract
      state.json       # Active snapshot revision, attempt counter, and chain tip
      ledger.jsonl     # Append-only SHA-256 hash-chained event log
      evidence/        # Non-empty test logs, screenshots, and review artifacts
      reports/         # Archived immutable JSON gate verdicts
  receipts/
    <slug>.json        # Signed Pawl Receipt emitted by 'attest' for CI verification
```

## CLI commands

- `init --plan <plan.json>`: Create a checkpoint and write genesis block `seq=1` to `ledger.jsonl`.
- `snapshot`: Hash workspace files, modes, and plan into a 64-hex `revision` and increment attempt count.
- `run-gate --gate behavior --actor <id> --session <sid> --cmd "<command>" [--check-slop]`: Execute command, run diff secret/slop checks, archive logs, and record verdict.
- `record --report <report.json>`: Validate and record `behavior`, `ui`, `review-a`, `review-b`, or `approval`.
- `status` / `check`: Verify `ledger.jsonl` hash chain, workspace freshness, and gate completion (`check` exits `1` when incomplete, `2` on tamper or schema error).
- `close`: Seal the checkpoint once every required gate passes.
- `attest [--commit HEAD] [--no-git-note]`: Emit `.ratchet/receipts/<slug>.json` and attach `refs/notes/ratchet`.
- `verify-receipt --receipt <path> [--require-git-note]`: Verify a Pawl Receipt signature and gate set in CI.

## Stdio MCP server (`pawl_mcp.py`)

Register `scripts/pawl_mcp.py` in any MCP-capable host to expose `pawl_init`, `pawl_snapshot`, `pawl_run_gate`, `pawl_record`, `pawl_status`, `pawl_close`, and `pawl_attest` over JSON-RPC 2.0 `stdio`.
