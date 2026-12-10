# Changelog

## 1.0.0 (2026-12-10)

Ground-up Loxihart Pawl Ledger v1.0.0 architecture release:

- Replaced the flat v0.1 JSON helper with `PawlLedger` (`schema: 2`), introducing an append-only SHA-256 hash-chained event log (`.ratchet/checkpoints/<id>/ledger.jsonl`) and tamper detection between `state.json`, archived reports, and evidence artifacts.
- Rewrote all six portable skills, project installer, repository validator, examples, and documentation for Loxihart brand isolation (`#026BD2` Blueprint / `#0A0A0C` Carbon) while preserving Claude marketplace rename continuity (`ratchet` -> `loxihart-ratchet`) and full MIT upstream copyright attribution.
- Removed unmaintained `README.es.md` translation drift and staged `.github/workflows-ready/validate.yml` with 40-char commit-SHA Action pins and SHA-256 verified Gitleaks binary extraction.

## 0.1.0-loxihart.2 (2026-09-25)

Consolidated marketplace packaging onto `plugins/loxihart-ratchet/`, added `renames` migration map, synced manifest versions, and added CI Gitleaks scanning.

## 0.1.0-loxihart.1 (2026-09-24)

Initial fork from `jaleco8/helix-skills@25ff07b` (MIT).
