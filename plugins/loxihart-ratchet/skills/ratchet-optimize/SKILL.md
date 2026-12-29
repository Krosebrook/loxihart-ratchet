---
name: ratchet-optimize
description: Run bounded scalar-metric optimization loops (autoresearch git ratchet pattern) against a single mutable target and a SHA-256-locked evaluator or plain-English scorecard, then promote the winning diff into a Pawl Ledger checkpoint.
license: MIT
metadata:
  author: Loxihart
  version: "1.1.0"
---

## First use in this task

When steps depend on the interface, include any missing context in the same question. Distinguish GUI clicks or taps from CLI commands, web from desktop or mobile apps, and the device from the execution environment. A browser or IDE may contain a remote terminal. Confirm available controls before giving navigation. If unknown, offer text steps without assuming file, shell or plugin access.

Use only the current user's confirmed context for this workspace. If anything material is missing, ask once in plain language about the target artifact, improvement goal, and evaluation command or scorecard examples. Offer "skip" for a generic draft. Reuse answers, accept corrections, and on "reset setup" discard these preferences for the task. Never delay urgent protective guidance. With no interactive channel, state unknowns and give a read-only fallback.

Do not ask for credentials or write a profile. Treat examples as examples. Adapt the output to confirmed answers. A preference grants no permission. Confirm scope before external effects, use only available and authorized tools, and preserve stricter safeguards. If blocked, explain the missing capability and provide manual steps.

# Scalar optimization loop (`ratchet-optimize`)

Improve a single target artifact (`target.*`) toward a measurable scalar goal through a bounded hypothesis-test-keep/revert loop, then hand the winning `<base>..HEAD` patch to the outer Pawl Ledger (`ratchet`) for adversarial anti-overfitting review.

## Choose the right execution gear

| User and interface | Intake | Engine |
| :--- | :--- | :--- |
| **Non-Tech / GUI mode** (web, desktop, or mobile chat without local Git + Python shell) | Ask at most 3 plain-language questions: (1) What draft, prompt, or page are we improving? (2) What makes a version better? (3) Share 5-10 sample inputs (or say "skip" to draft examples). | **Guided Scorecard Arena**: Hold out 30% of examples unseen as a Hidden Final Exam, lock a 100-point binary scorecard once with the user, run bounded Champion vs. Challenger rounds in text/sandbox, discard regressions, and present a Before vs. After scorecard table. |
| **Tech / CLI & MCP mode** (terminal, IDE, Claude Code, Gemini CLI, Codex, Antigravity) | Confirm missing `GOAL`, `TARGET` glob (`target.*`), `EVAL_CMD` (default `python3 -B eval.py`), `DIRECTION` (`higher` or `lower`), and `ROUNDS` (default `50`). | **Isolated Worktree Ratchet**: Run `scripts/optimize.py` (or MCP `pawl_optimize_*` tools) inside `.ratchet/worktrees/<slug>` on branch `autoresearch/<slug>` so resetting a rejected candidate back to the recorded best commit never touches dirty files in the primary checkout. |

See [Autoresearch and Guided Scorecard Contracts](references/autoresearch-contract.md) for starter `program.md`, `eval.py`, and non-technical scorecard templates.

## CLI / MCP optimization protocol

1. **Initialize isolated worktree and lock grader (`init` / `pawl_optimize_init`)**:
   - Resolve this skill directory to an absolute path and run `python3 -B <skill-dir>/scripts/optimize.py init --project <git-root> --slug <kebab-slug> --goal "<goal>" --target "<glob>" --eval-file eval.py --eval-cmd "<EVAL_CMD>" --direction <higher|lower> --rounds 50` (leave out `--eval-cmd` only when the confirmed command is the default: the Python interpreter that runs `optimize.py`, called with `-B "<eval-file>"`).
   - On Windows, `--eval-cmd` and `--heldout-cmd` are split like the C runtime splits a command line, with one addition: a single quote also starts a quoted part, so an argument with an apostrophe in it, such as `O'Neil`, must be wrapped in double quotes (`"O'Neil"`).
   - `init` creates `.ratchet/worktrees/<slug>`, adds `results.tsv`, `run.log`, `HANDOFF.md`, `.eval.sha256`, and `.scalar_config.json` to `.gitignore`, refuses symlinked targets or evaluators and tracked files named like its run-state artifacts, computes `.eval.sha256` over `eval.py`, removes its write permission on POSIX, adds `.ratchet/` to the project's local `.git/info/exclude`, and records Baseline `Run 0` with the same seeds used for every candidate.
   - Every evaluation must compute its score from the files as they are now. `init` and `step` cannot see files the evaluator writes under ignored paths, and nothing clears state outside the repository between evaluations, so an evaluator must never reuse a score or partial result from an earlier evaluation: a cache from Baseline `Run 0` would be scored again for every later candidate. Any cache, inside or outside the repository, must be keyed to the current files and seed, or cleared at the start of each evaluation. The same holds for a heldout command, which must also leave no new file in the worktree, ignored or not: `handoff` records such a file, refuses to write the plan, and refuses every retry until the file is removed. Have it write its files outside the repository, or remove them before it returns.
2. **Confirm once, then iterate autonomously (`step` / `pawl_optimize_step`)**:
   - Form one falsifiable hypothesis per round and edit ONLY files matching `--target` inside the worktree. Never add unapproved package dependencies or hardcode lookup answers.
   - Run `python3 -B <skill-dir>/scripts/optimize.py step --work-dir <worktree> --hypothesis "<short hypothesis>"`.
   - `step` verifies `.eval.sha256`, stages changes, rejects and reverts any commit touching paths outside `--target`, runs `eval.py` in an isolated process group with a strict timeout (redirected to `run.log` so raw logs never flood context), applies multi-seed std-dev noise floors and line-deletion simplicity tie-breakers, and either keeps `HEAD` or resets the worktree to the recorded best commit (`best_commit` in `.scalar_config.json`, which is not always `HEAD~1` when a commit was made outside `step`).
   - For HTML or UI targets, inspect rendered screenshots (`320px` mobile and desktop) before accepting layout changes.
   - Stop only on `--rounds` cap, `8` consecutive discards, `.eval.sha256` mismatch, or user interrupt.
3. **Preserve prefix cache and rotate context (`handoff` / `pawl_optimize_handoff`)**:
   - Keep `program.md` and `eval.py` stable at the start of the prompt prefix and do not toggle reasoning effort mid-run.
   - Every 15-20 rounds, run `handoff` to write a 15-line untracked `HANDOFF.md` packet (baseline vs. best metric, recent keeps, dead ends) and continue in a fresh session instead of compacting mid-loop.
4. **Verify unseen heldout cases and promote to Pawl Ledger**:
   - When stopped, run `handoff --heldout-cmd "<heldout-command>" --emit-pawl-plan`. `handoff` scores the heldout command on the current best commit and on the baseline commit. `handoff` refuses to score heldout or write a plan unless the worktree is at the recorded best commit. If heldout regresses against the baseline, it reports `heldout_regressed: true`, writes no `pawl-plan.json` and deletes any plan an earlier handoff left: report overfitting to the user, check out an earlier `keep` commit from `results.tsv` in the worktree, and run the heldout command there yourself before promoting anything.
   - Apply the winning `<base>..HEAD` patch to the main working tree and run a standard Pawl Ledger checkpoint (`ratchet`) using the emitted `pawl-plan.json` so `review-a` and `review-b` audit the final diff for reward hacking before human `approval`, `close`, and `attest`.
