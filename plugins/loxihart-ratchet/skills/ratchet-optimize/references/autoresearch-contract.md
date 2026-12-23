# Autoresearch and Guided Scorecard Contracts

## 1. Tech / CLI Mode: `program.md` Contract

Keep `program.md` and `eval.py` immutable at the start of the prompt prefix across rounds so prefix caching stays warm across sessions.

```markdown
# Autoresearch Loop Contract: <slug>

## Objective
Improve `<target-glob>` toward: <goal>
Direction: `<higher|lower>` is better | Cap: `<rounds>` rounds | Timeout: `60s`

## Scope Boundaries
- Mutable files: ONLY `<target-glob>`
- Immutable files: `eval.py` (locked in `.eval.sha256` and checked against the baseline commit). `optimize.py` enforces only the target glob, so keep fixtures, heldout data, and dependency manifests outside `<target-glob>`; any edit to them is then reverted as out of scope.
- Simplicity rule: Equal metric with deleted lines wins (`cleanup_win`). "Equal" and "better" are measured against the best score the run has reached (`peak_metric`), so repeated cleanups cannot walk the metric down; `best_metric` stays the kept commit's own score. Gain `< 0.2%` adding `>= 20` net lines loses (`bloat_hack_rejected`).

## Loop Discipline
1. Read `results.tsv` and failure tails from `run.log`.
2. Form one falsifiable hypothesis and edit ONLY `<target-glob>`.
3. Run `python3 -B <skill-dir>/scripts/optimize.py step --work-dir <worktree> --hypothesis "<hypothesis>"`.
4. Never inspect heldout cases until `python3 -B <skill-dir>/scripts/optimize.py handoff --heldout-cmd ...` runs at completion.
```

## 2. Tech / CLI Mode: `eval.py` Grader Contract

`eval.py` must run deterministic guardrails (100% unit tests or schema checks) and print `metric: <float>` plus optional `secondary: <text>` to stdout within 10s-45s:

```python
#!/usr/bin/env python3
"""Immutable scalar grader contract."""
from __future__ import annotations
import sys


def passes_hard_guardrails() -> bool:
    return True


def evaluate_target() -> tuple[float, str]:
    return 72.40, "p95=142ms;loc=84"


def main() -> int:
    if not passes_hard_guardrails():
        print("metric: 0.000000")
        print("secondary: guardrail_failed")
        return 1
    metric, secondary = evaluate_target()
    print(f"metric: {metric:.6f}")
    print(f"secondary: {secondary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## 3. Non-Tech / GUI Mode: 100-Point Guided Scorecard

When Git or Python execution is unavailable (or when a non-technical user is optimizing a prompt, SOP, email, or landing page draft in a chat client):

1. **Confirm a 100-Point Locked Scorecard Once**:
   - **Hard Pass/Fail Rules (score becomes 0 if violated)**: Word-count ceiling, banned jargon list, required factual claims, and exact call-to-action preservation.
   - **5 Binary Rubric Checks (20 points each across Practice Cases)**:
     1. Names the concrete reader problem in the opening sentence.
     2. Grounds claims in specific numbers or observable proof.
     3. Uses short, direct sentences without filler transitions.
     4. Answers the primary reader objection cleanly.
     5. Closes with one unmistakable next action.
2. **Hold Out 30% of Examples as a Hidden Final Exam**: Never optimize directly against the heldout examples during editing rounds.
3. **Run Bounded Champion vs. Challenger Rounds**: Change one structural angle per round, score objectively against the locked rubric, discard ties that add word bloat, and keep only higher-scoring or cleaner drafts.
4. **Deliver Plain-English Proof**: Output the copy-ready winning version, a 3-row Before vs. After table (Practice Score, Hidden Final-Exam Score, and word-count delta), and the top 3 edits that drove the gain.
