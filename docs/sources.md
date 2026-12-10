# Lineage, sources, and MIT attribution

Loxihart Ratchet v1.0.0 is engineered and maintained by Loxihart ([Krosebrook/loxihart-ratchet](https://github.com/Krosebrook/loxihart-ratchet)).

## Open-source lineage

At `v0.1.0`, the repository began as an MIT-licensed fork of [jaleco8/helix-skills](https://github.com/jaleco8/helix-skills) (`commit 25ff07b`, Copyright (c) 2026 Jesus Leon). All `LICENSE` files preserve upstream MIT copyright notices.

At `v1.0.0`, Loxihart replaced the flat v0.1 JSON state script and upstream skill prose with the hash-chained `.ratchet/checkpoints/<id>/ledger.jsonl` Pawl Ledger (`schema: 2`), SHA-pinned CI workflows, brand-lane validation, and Loxihart governance tooling.

## Conceptual references

- Talha Naqvi, [Helix: The internal tool powering our Shopify app's native migration](https://shopify.engineering/helix), Shopify Engineering (September 21, 2026). Public engineering article describing small checkpoints and ordered verification gates with dual independent reviews. Loxihart Ratchet is an independent open-source project with zero Shopify code or affiliation.
- [Agent Skills Specification](https://agentskills.io/specification) for portable `SKILL.md` frontmatter and directory conventions.
- [Claude Code Plugins Reference](https://code.claude.com/docs/en/plugins-reference) for `.claude-plugin/` manifest schemas.
