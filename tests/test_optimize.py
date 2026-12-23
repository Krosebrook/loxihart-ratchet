from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
OPTIMIZE_DIR = REPO_ROOT / "plugins" / "loxihart-ratchet" / "skills" / "ratchet-optimize" / "scripts"
if str(OPTIMIZE_DIR) not in sys.path:
    sys.path.insert(0, str(OPTIMIZE_DIR))

import optimize  # noqa: E402

# The evaluator reads target.txt and prints its first line as the metric.
EVAL_PY = (
    "from pathlib import Path\n"
    "first = Path('target.txt').read_text(encoding='utf-8').splitlines()[0]\n"
    "print(f'metric: {float(first)}')\n"
)


class RatchetOptimizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = (Path(self.tmp.name) / "opt-repo").resolve()
        self.repo.mkdir()
        for args in (
            ["init", "-q"],
            ["config", "core.autocrlf", "false"],
            ["config", "user.email", "ci@loxihart.com"],
            ["config", "user.name", "Loxihart CI"],
        ):
            subprocess.run(["git", *args], cwd=self.repo, check=True)
        (self.repo / "eval.py").write_text(EVAL_PY, encoding="utf-8")
        (self.repo / "target.txt").write_text("1.0\n", encoding="utf-8")
        (self.repo / "notes.md").write_text("not a target\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=self.repo, check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _init(self, **overrides: object) -> Path:
        kwargs: dict = {"project_arg": str(self.repo), "slug": "climb", "goal": "Raise the metric"}
        kwargs.update(overrides)
        result = optimize.init_optimization(**kwargs)
        return Path(result["work_dir"])

    def _head(self, work_dir: Path) -> str:
        return subprocess.check_output(["git", "-C", str(work_dir), "rev-parse", "HEAD"], text=True).strip()

    def test_init_records_baseline_in_isolated_worktree(self) -> None:
        work_dir = self._init()
        self.assertEqual(work_dir, (self.repo / ".ratchet" / "worktrees" / "climb").resolve())
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseline_metric"], 1.0)
        self.assertEqual(cfg["best_metric"], 1.0)

    def test_step_keeps_gain_and_reverts_regression(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        kept = optimize.step_optimization(str(work_dir), "raise to two")
        self.assertEqual(kept["status"], "keep")
        self.assertEqual(kept["best_metric"], 2.0)
        kept_head = self._head(work_dir)

        (work_dir / "target.txt").write_text("0.5\n", encoding="utf-8")
        dropped = optimize.step_optimization(str(work_dir), "lower to half")
        self.assertEqual(dropped["status"], "discard")
        self.assertEqual(self._head(work_dir), kept_head)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")

    def test_step_reverts_edit_outside_target(self) -> None:
        work_dir = self._init()
        base = self._head(work_dir)
        (work_dir / "notes.md").write_text("tampered\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "outside"):
            optimize.step_optimization(str(work_dir), "edit a non-target file")
        self.assertEqual(self._head(work_dir), base)

    def test_step_reverts_rename_of_non_target_into_target_name(self) -> None:
        # Moving notes.md to target.md deletes a non-target file. Rename
        # detection would list only target.md and let the commit through.
        work_dir = self._init()
        base = self._head(work_dir)
        subprocess.run(["git", "-C", str(work_dir), "mv", "notes.md", "target.md"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "outside"):
            optimize.step_optimization(str(work_dir), "rename notes into target scope")
        self.assertEqual(self._head(work_dir), base)
        self.assertTrue((work_dir / "notes.md").is_file())

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_step_reverts_target_replaced_by_symlink_to_non_target(self) -> None:
        # target.txt -> notes.md would let the evaluator score a file outside the scope.
        work_dir = self._init()
        base = self._head(work_dir)
        (work_dir / "target.txt").unlink()
        os.symlink("notes.md", work_dir / "target.txt")
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            optimize.step_optimization(str(work_dir), "point target at notes")
        self.assertEqual(self._head(work_dir), base)
        self.assertFalse((work_dir / "target.txt").is_symlink())

    def test_init_refuses_target_glob_that_covers_the_evaluator(self) -> None:
        with self.assertRaisesRegex(optimize.OptimizeError, "evaluator"):
            self._init(target_glob="*.py")
        self.assertFalse((self.repo / ".ratchet" / "worktrees" / "climb").exists())

    def test_step_reverts_rewritten_evaluator_even_with_forged_lock_file(self) -> None:
        work_dir = self._init()
        base = self._head(work_dir)
        eval_path = work_dir / "eval.py"
        eval_path.chmod(0o644)
        eval_path.write_text("print('metric: 999.0')\n", encoding="utf-8")
        forged = optimize.sha256_file(eval_path)
        (work_dir / ".eval.sha256").write_text(f"{forged}  eval.py\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "outside"):
            optimize.step_optimization(str(work_dir), "forge the grader")
        self.assertEqual(self._head(work_dir), base)
        self.assertEqual(eval_path.read_text(encoding="utf-8"), EVAL_PY)

if __name__ == "__main__":
    unittest.main()
