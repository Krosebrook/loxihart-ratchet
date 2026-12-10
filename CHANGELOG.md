# Changelog

## 1.0.0 (2026-12-10)

Full Loxihart Pawl Ledger v1.0.0 architecture overhaul:

- Hash-chained Pawl Ledger (`schema: 2`) replacing the flat v0.1 JSON helper with an append-only SHA-256 hash-chained event ledger (`.ratchet/checkpoints/<id>/ledger.jsonl`) that verifies sequence continuity, workspace digests, archived report hashes, and evidence files.
- Executable gate runner (`run-gate`) providing live command execution with timeout bounds, workspace-mutation guards, high-confidence secret-leak detection, and optional `--check-slop` em-dash or placeholder scanning.
- Three-layer adversarial review validation enforcing `[SOURCED]` and `[GENERATED]` claim provenance, concrete counterexamples, `!` contradictions, Agreement Streak steelman challenges (`>= 3`), and cross-reviewer anti-rubber-stamp checks.
- Zero-dependency stdio MCP server (`pawl_mcp.py`, `7` JSON-RPC 2.0 tools) plus `attest` and `verify-receipt` (`refs/notes/ratchet` + `.ratchet/receipts/<slug>.json`) for downstream CI enforcement.
- Added [Operator Runbook](docs/operator-runbook.md), [End-User Guide](docs/end-user-guide.md), and [Common Questions](docs/faq.md); removed unmaintained `README.es.md`; enforced Loxihart brand isolation (`#026BD2` Blueprint / `#0A0A0C` Carbon); staged `.github/workflows-ready/validate.yml` with 40-char commit-SHA Action pins and SHA-256 verified Gitleaks binary extraction.

## 0.1.0-loxihart.2 (2026-09-25)

Consolidated marketplace packaging onto `plugins/loxihart-ratchet/`, added `renames` migration map, synced manifest versions, and added CI Gitleaks scanning.

## 0.1.0-loxihart.1 (2026-09-24)

Initial fork from `jaleco8/helix-skills@25ff07b` (MIT).
