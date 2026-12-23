# Changelog

## 1.1.0 (unreleased)

- Added the `ratchet-optimize` skill: bounded scalar-metric optimization loops in an isolated `.ratchet/worktrees/<slug>` worktree with a SHA-256-locked evaluator, target-scope enforcement, noise floors, and a `pawl-plan.json` handoff into a Pawl Ledger checkpoint.
- MCP server exposes three more tools (`pawl_optimize_init`, `pawl_optimize_step`, `pawl_optimize_handoff`); they are omitted when `ratchet-optimize` is not installed beside `ratchet`.
- Scope enforcement counts both sides of a rename, and `init` refuses a target glob that also matches the evaluator.
- Anti-cheat hardening from review: symlinked targets, evaluator edits committed outside `step`, evaluator-time writes to tracked files and non-finite metrics are all rejected; the evaluator is checked against the baseline commit, not only the writable lock file.
- Baseline Run 0 uses the same seeds as candidates; `best_metric` always records the kept commit's own score; timeouts kill evaluator child processes; the evaluator keeps its execute bit; paths with spaces work in the default command.
- `handoff --heldout-cmd` scores the heldout command on the baseline too and writes no `pawl-plan.json` when heldout regresses; the plan's `ui` flag follows the actual target files.
- Second review round: scope checks read Git paths NUL-delimited, so non-ASCII target names are no longer reverted as out of scope; a heldout regression deletes any plan left by an earlier handoff; heldout and promotion handoffs run only at the recorded best commit.
- Third review round: `init` refuses target paths that are already symlinks; the MCP server always puts its own folder first on `sys.path`, including when embedded in another process.
- Fourth review round: `init` refuses a symlinked evaluator and refuses to start when the project already tracks a file named like one of its run-state artifacts (`results.tsv`, `run.log`, `HANDOFF.md`, `.eval.sha256`, `.scalar_config.json`, `pawl-plan.json`); the check reads both `HEAD` and the index, ignores case and also catches folders with those names.
- The promotion plan's `ui` flag also counts target files the winner deleted, so removing the last UI file cannot skip the UI gate.
- Git calls and the evaluator run with inherited `GIT_DIR`, `GIT_WORK_TREE` and related variables removed, so those variables cannot redirect git to the primary checkout. This is not a sandbox: the evaluator runs with the caller's permissions and can still reach other paths directly, so only run evaluators you trust; `init` refuses a target glob that runs through a symlinked folder; an interrupted evaluation kills the evaluator and puts `HEAD` back on the recorded best commit; `.svg` targets count as UI. `init` refuses a symlinked `.gitignore` instead of appending through it.
- `init` refuses any tracked symlinked folder that the target glob can reach, including through wildcards in folder names (`t*/*.txt`, or `*.txt`, since `*` crosses `/`); an interrupted step resets to the recorded best commit even when a target-only commit made outside `step` sits in between; the optimizer tests run git with those location variables removed.
- Git calls also drop `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` and the other repository-local variables that `git rev-parse --local-env-vars` lists, so a caller cannot install hooks or config in the worktree; `init --in-place` refuses an existing `autoresearch/<slug>` branch instead of resetting it; `init` refuses an evaluator that leaves untracked files behind, and `step` stops before committing when an untracked non-target file would be staged, so the candidate's edits are not reset away.
- A discarded or crashed candidate is reset to the recorded best commit rather than its parent, so a target-only commit made outside `step` is dropped with it instead of becoming the new starting point.
- A step whose evaluation creates untracked files is recorded as a crash (`evaluator_created_untracked_files`) and reset to the best commit, instead of being kept with that output waiting to be staged into the next candidate. The created paths are recorded, and `step` refuses to stage them later even when they match the target glob.
- Scope rejections also reset to the recorded best commit, the symlink check covers the whole candidate tree (including symlinks committed outside `step`), and net line counts are measured against the best commit. Run-state files (`.eval.sha256`, `.scalar_config.json`, `results.tsv`, `run.log`, `HANDOFF.md`, `pawl-plan.json`) are never written through a symlink or into a hard-linked file (checked before a candidate is committed and again after evaluation), and neither is `.gitignore` when init appends its rules. Seed metrics are averaged without overflow, and a non-finite score or spread is a crash; a finite gain too large to express as a percentage still counts as a gain. Rounds are judged against the best score the run has reached, so cleanup wins inside the noise band cannot erode it. A failed or interrupted baseline says how to retry with the same slug, with commands quoted for the shell (POSIX, or cmd.exe on Windows) and, in `--in-place` mode, the run-state files and evaluator leftovers to move aside. Files an earlier evaluation created block `step` and the heldout check while they exist, even when staged, and a heldout command that leaves files behind, ignored ones included, is refused and the files recorded. `--in-place` init refuses a checkout that already holds another run's state. Any failed heldout or promotion request, including its prerequisite checks, deletes an earlier `pawl-plan.json`.
- A heldout check that fails (non-zero exit, timeout or no metric) deletes an earlier `pawl-plan.json`, as a heldout regression already did.
- Windows evaluator commands are split by the C runtime's rules, so a quoted argument ending in a backslash (as `subprocess.list2cmdline` writes it) no longer reads as an unterminated quote. The docs and the `init` message now say that an evaluator must never keep a score cache under an ignored path, since `init` and `step` cannot see it and later candidates could be scored from it.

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
