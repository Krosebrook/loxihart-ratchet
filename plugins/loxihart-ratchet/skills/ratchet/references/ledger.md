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
    <slug>.json        # Commit-bound Pawl Receipt (SHA-256 + optional HMAC-SHA256)
```

## CLI commands

Prefix checkpoint commands with `python3 <ratchet-skill-dir>/scripts/checkpoint.py --project <repo> --checkpoint <slug>`:

- `... init --plan <plan.json>`: Create a checkpoint and write genesis block `seq=1` to `ledger.jsonl`.
- `... snapshot`: Hash workspace files, modes, and plan into a 64-hex `revision` and increment attempt count.
- `... run-gate --gate behavior --actor <id> --session <sid> --cmd "<command>" [--check-slop]`: Execute command, run diff secret/slop checks, archive logs, and record verdict.
- `... record --report <report.json>`: Validate and record `behavior`, `ui`, `review-a`, `review-b`, or `approval`.
- `... status` / `... check`: Verify `ledger.jsonl` hash chain, `state.json` replay, workspace freshness, and gate completion (`check` exits `1` when incomplete, `2` on tamper or schema error).
- `... close`: Seal the checkpoint once every required gate passes.
- `... attest [--commit HEAD] [--no-git-note]`: Verify committed Git tree matches the sealed snapshot, emit `.ratchet/receipts/<slug>.json`, and attach `refs/notes/ratchet`.
- `python3 <ratchet-skill-dir>/scripts/checkpoint.py --project <repo> verify-receipt --receipt <path> [--require-git-note] [--require-hmac]`: Verify a Pawl Receipt against the committed Git tree and closed checkpoint ledger (or `RATCHET_RECEIPT_KEY` HMAC).

## Stdio MCP server (`pawl_mcp.py`)
Register `scripts/pawl_mcp.py` in any MCP-capable host to expose `pawl_init`, `pawl_snapshot`, `pawl_run_gate`, `pawl_record`, `pawl_status`, `pawl_close`, and `pawl_attest` over JSON-RPC 2.0 `stdio`.
