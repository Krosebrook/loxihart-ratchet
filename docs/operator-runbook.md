# Operator runbook for Kyle (`Krosebrook/loxihart-ratchet`)

Operational manual for maintaining, releasing, securing, and enforcing `Krosebrook/loxihart-ratchet` (Pawl Ledger v1.0.0) across the Loxihart engineering estate.

## 1. Post-merge branch cleanup and remote hygiene

Four historical branches on `Krosebrook/loxihart-ratchet` predate the v1.0.0 overhaul and should be deleted once the v1.0.0 pull request merges into `main`:

- `backup/pre-squash` (`69` pre-squash commits from September 2026 containing `Claude-Session:` URLs)
- `chore/codespaces-and-governance` (merged in PR #2)
- `claude/busy-pasteur-fm0emt` (merged pre-squash in PR #1)
- `dependabot/github_actions/actions/checkout-7` (left behind after reverse-merge PR #7 and PR #8)

Run from a local authenticated terminal with `gh` CLI:

```bash
for BR in \
  "backup/pre-squash" \
  "chore/codespaces-and-governance" \
  "claude/busy-pasteur-fm0emt" \
  "dependabot/github_actions/actions/checkout-7"
do
  gh api -X DELETE "repos/Krosebrook/loxihart-ratchet/git/refs/heads/${BR}"
done
```

Turn on **Automatically delete head branches** under `Settings -> General -> Pull Requests` on GitHub so future Dependabot and feature branches clean up automatically on merge.

## 2. Promote SHA-pinned workflow from `.github/workflows-ready/`

GitHub OAuth app tokens without `workflow` scope cannot write directly to `.github/workflows/`. Promote and push the staged SHA-pinned and checksum-verified workflow from a local terminal with `workflow` scope:

```bash
cp .github/workflows-ready/validate.yml .github/workflows/validate.yml
git add .github/workflows/validate.yml && git commit -m "ci: promote SHA-pinned validate workflow" && git push
```

## 3. Optional root-commit session URL scrub

If you ever want to purge the historical `Claude-Session:` trailer embedded in `main`'s initial squash commit (`f7b9b65`), note that `main` enforces branch protection rules. Rewriting `main`'s root commit changes all commit SHAs and requires temporarily disabling force-push protection on `main`, creating a clean single-parent or squashed branch from the verified `v1.0.0` tree (retaining the dual MIT `LICENSE` notices), force-pushing `main`, and restoring branch protection rules right after. For normal public operation, deleting `backup/pre-squash` removes the 57 noisy 1-second commits without disrupting `main` tags or PR links.

## 4. Local validation and pre-release gate

Run the deterministic validation suite before merging any PR or cutting a tag. All commands must exit `0`:

```bash
python3 -m pip install -r requirements-dev.txt
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/validate.py
PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/pawl_mcp.py --self-test
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

What `scripts/validate.py` blocks automatically:

- Version, plugin name, or MIT license drift across `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and all seven `SKILL.md` frontmatter blocks.
- Missing MIT copyright attribution (`Jesus Leon` and `Kyle Rosebrook`) across all 8 `LICENSE` files.
- Cross-brand or legacy upstream token bleed enforced by `FORBIDDEN_BRAND_TOKENS` in `scripts/validate.py`.
- Any GitHub Action in `.github/workflows-ready/*.yml` not pinned to a full 40-character commit SHA.
- Any malformed JSON file or broken relative Markdown link outside fenced code blocks.

## 5. Wiring the Pawl MCP server across your local workstations

Register the zero-dependency `stdio` MCP server once so agents drive checkpoints through structured JSON-RPC calls instead of ad-hoc shell strings.

Claude Code CLI:

```bash
claude mcp add loxihart-ratchet -- python3 -B /abs/path/to/loxihart-ratchet/scripts/pawl_mcp.py
```

Gemini CLI (`~/.gemini/settings.json`):

```json
{
  "mcpServers": {
    "loxihart-ratchet": {
      "command": "python3",
      "args": ["-B", "/abs/path/to/loxihart-ratchet/scripts/pawl_mcp.py"]
    }
  }
}
```

## 6. Enforcing Pawl Receipts in downstream Loxihart repositories

`attest` binds the receipt directly to the committed Git tree (`compute_commit_digest`), and `verify-receipt` rejects self-signed JSON unless backed by either the closed `.ratchet/checkpoints/<slug>/` ledger bundle or an HMAC secret (`RATCHET_RECEIPT_KEY`) stored in protected CI secrets.

1. Commit the exact reviewed workspace after `close`, then run `attest` (setting `RATCHET_RECEIPT_KEY` when targeting stateless CI runners where `.ratchet/checkpoints/` remains gitignored):

```bash
git add -A && git commit -m "feat(auth): enforce dual RLS tenant isolation"
RATCHET_RECEIPT_KEY="$RATCHET_RECEIPT_KEY" python3 /abs/path/to/checkpoint.py \
  --project . --checkpoint auth-rls-lock attest
git add -f .ratchet/receipts/auth-rls-lock.json
git commit -m "chore(ratchet): attach signed Pawl receipt for auth-rls-lock"
```

2. Add a CI verification step in the downstream repository's PR workflow (using `--require-hmac` for stateless runners, or omitting `--require-hmac` when `.ratchet/checkpoints/<slug>/` is archived with the build):

```yaml
- name: Verify Pawl Receipt
  env:
    RATCHET_RECEIPT_KEY: ${{ secrets.RATCHET_RECEIPT_KEY }}
  run: |
    for r in .ratchet/receipts/*.json; do
      python3 -B /path/to/loxihart-ratchet/plugins/loxihart-ratchet/skills/ratchet/scripts/checkpoint.py \
        --project . verify-receipt --receipt "$r" --require-hmac
    done
```

## 7. Cutting a new SemVer release

When shipping a future release (`1.1.0` or `1.0.1`):

1. Update `"version"` in `plugins/loxihart-ratchet/.claude-plugin/plugin.json` and `plugins/loxihart-ratchet/.codex-plugin/plugin.json`.
2. Update `metadata.version` in all seven `plugins/loxihart-ratchet/skills/*/SKILL.md` files and `SERVER_VERSION` in `pawl_mcp.py`.
3. Update the version badge in `README.md` and add a dated entry at the top of `CHANGELOG.md`.
4. Run `scripts/validate.py` and the `unittest` suite (`0` failures), merge via PR into `main`, and tag the selected version:

```bash
RELEASE_VERSION="1.1.0"
git tag -a "v${RELEASE_VERSION}" -m "Loxihart Ratchet v${RELEASE_VERSION} (Pawl Ledger)"
git push origin "v${RELEASE_VERSION}"
```

## 8. Troubleshooting and incident playbook

- `Tamper check failed: event_sha256 mismatch` or `decision fields diverge`: Someone or an agent edited `state.json` or `ledger.jsonl` directly with a text editor. Do not patch `state.json` by hand; inspect `git diff`, initialize a fresh checkpoint slug (`<slug>-v2`), take a clean `snapshot`, and re-run the gates.
- `Target commit tree does not match verified checkpoint snapshot`: Either uncommitted changes remain in the working tree or untested edits were committed after `close`. Commit the exact reviewed workspace first, or re-open a new checkpoint slug for the post-close edits.
- `Verification command mutated tracked or unignored files`: The test command wrote build caches (`.pyc`, coverage DBs, temp logs) outside `.gitignore`. Add the cache path to `.gitignore`, clean the untracked file, run `snapshot`, and re-run `run-gate`.
- `Anti-rubber-stamp failure`: An orchestration script accidentally passed `review-a`'s output into `review-b` or reused the same prompt cache output verbatim. Run `review-b` in an unseeded, isolated session.
- Gitleaks SHA-256 mismatch in CI: Upstream rotated release assets or network download truncated. Verify `gitleaks_<ver>_checksums.txt` on `github.com/gitleaks/gitleaks/releases` from two networks before updating `GITLEAKS_SHA256` in `.github/workflows-ready/validate.yml`.
