from __future__ import annotations

import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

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
        # Inherited GIT_DIR / GIT_WORK_TREE would point the fixture's git calls at another repository.
        env_patch = mock.patch.dict(os.environ)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        for name in optimize.GIT_LOCATION_VARS:
            os.environ.pop(name, None)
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
        with self.assertRaisesRegex(optimize.OptimizeError, "differs from the base commit"):
            optimize.step_optimization(str(work_dir), "forge the grader")
        self.assertEqual(self._head(work_dir), base)

    # Codex review on PR 14 (af24f9f): one test per finding, each fails on that commit.

    @unittest.skipIf(os.name == "nt", "process groups are POSIX-only")
    def test_timeout_kills_child_that_outlives_the_evaluator(self) -> None:
        import time
        (self.repo / "slow.py").write_text(
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            "print('metric: 1.0')\n",
            encoding="utf-8",
        )
        started = time.monotonic()
        result = optimize.run_eval_once(self.repo, f'"{Path(sys.executable).as_posix()}" slow.py', timeout_sec=1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(result.timed_out)

    def test_baseline_uses_the_same_seeds_as_candidates(self) -> None:
        # Seeded runs score 5.0, an unseeded run scores 1.0; an untouched edit must not read as a gain.
        (self.repo / "eval.py").write_text(
            "import os\nprint('metric: ' + ('5.0' if 'AUTORESEARCH_SEED' in os.environ else '1.0'))\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "seeded eval"], check=True)
        work_dir = self._init(seeds=2)
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseline_metric"], 5.0)
        (work_dir / "target.txt").write_text("1.0\n\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "no-op edit")["status"], "discard")

    def test_init_rejects_evaluator_that_rewrites_tracked_files(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "Path('target.txt').write_text('0.0\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "mutating eval"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "changed tracked files"):
            self._init()

    def test_step_rejects_candidate_whose_evaluation_rewrites_tracked_files(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "if float(first) > 1.5:\n    Path('notes.md').write_text('rewritten\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "eval rewrites notes on a gain"], check=True)
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "raise")
        self.assertEqual(result["status"], "crash", result)
        self.assertEqual(result["reason"], "evaluator_changed_tracked_files", result)
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "notes.md").read_text(encoding="utf-8"), "not a target\n")

    def test_repeated_cleanup_wins_cannot_erode_the_best_score(self) -> None:
        (self.repo / "target.txt").write_text("1.0\na\nb\nc\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "longer target"], check=True)
        work_dir = self._init(noise_floor=0.01)
        (work_dir / "target.txt").write_text("0.995\na\nb\n", encoding="utf-8")
        first = optimize.step_optimization(str(work_dir), "trim, inside the noise band")
        self.assertEqual((first["status"], first["reason"]), ("keep", "cleanup_win"), first)
        kept = self._head(work_dir)
        # 0.989 is within 0.01 of the kept 0.995 but not of the 1.0 the run had reached.
        (work_dir / "target.txt").write_text("0.989\na\n", encoding="utf-8")
        second = optimize.step_optimization(str(work_dir), "trim again, a little lower")
        self.assertEqual((second["status"], second["reason"]), ("discard", "no_gain"), second)
        self.assertEqual(self._head(work_dir), kept)
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["best_metric"], 0.995)

    def test_cleanup_win_records_the_kept_commits_metric(self) -> None:
        (self.repo / "target.txt").write_text("100.0\nextra\nlines\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "longer target"], check=True)
        work_dir = self._init(noise_floor=2.0)
        (work_dir / "target.txt").write_text("99.0\n", encoding="utf-8")
        kept = optimize.step_optimization(str(work_dir), "shorter, slightly lower")
        self.assertEqual((kept["status"], kept["reason"]), ("keep", "cleanup_win"))
        self.assertEqual(kept["best_metric"], 99.0)

    @unittest.skipIf(os.name == "nt", "POSIX file modes only")
    def test_read_only_lock_keeps_the_evaluators_execute_bit(self) -> None:
        (self.repo / "eval.py").chmod(0o755)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "exec eval"], check=True)
        work_dir = self._init()
        self.assertTrue(os.access(work_dir / "eval.py", os.X_OK))
        status = subprocess.check_output(["git", "-C", str(work_dir), "status", "--porcelain"], text=True)
        self.assertEqual(status.strip(), "")

    def test_handoff_marks_html_target_as_ui_with_default_glob(self) -> None:
        (self.repo / "target.txt").unlink()
        (self.repo / "eval.py").write_text("print('metric: 1.0')\n", encoding="utf-8")
        (self.repo / "target.html").write_text("<p>hi</p>\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "html target"], check=True)
        work_dir = self._init()
        result = optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        plan = json.loads(Path(result["pawl_plan_path"]).read_text(encoding="utf-8"))
        self.assertTrue(plan["ui"])

    def test_default_command_handles_evaluator_path_with_space(self) -> None:
        (self.repo / "test tools").mkdir()
        subprocess.run(["git", "-C", str(self.repo), "mv", "eval.py", "test tools/eval.py"], check=True)
        (self.repo / "test tools" / "eval.py").write_text(
            "print('metric: 3.0')\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "spaced eval"], check=True)
        work_dir = self._init(eval_file="test tools/eval.py")
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseline_metric"], 3.0)

    # cubic and Graphify review on PR 14 (af24f9f).

    def test_step_refuses_evaluator_edited_in_an_earlier_manual_commit(self) -> None:
        # Commit an evaluator change outside step, forge the ignored lock, then step a target edit.
        work_dir = self._init()
        eval_path = work_dir / "eval.py"
        eval_path.chmod(0o644)
        eval_path.write_text("print('metric: 999.0')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qam", "sneak"], check=True)
        (work_dir / ".eval.sha256").write_text(f"{optimize.sha256_file(eval_path)}  eval.py\n", encoding="utf-8")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "base commit"):
            optimize.step_optimization(str(work_dir), "looks like a target edit")

    def test_non_finite_metric_counts_as_a_crash(self) -> None:
        (self.repo / "eval.py").write_text("print('metric: 1e9999')\n", encoding="utf-8")
        result = optimize.run_eval_once(self.repo, f'"{Path(sys.executable).as_posix()}" eval.py', timeout_sec=30)
        self.assertIsNone(result.metric)

    def test_init_rejects_non_finite_noise_floor(self) -> None:
        with self.assertRaisesRegex(optimize.OptimizeError, "noise_floor"):
            self._init(noise_floor=float("nan"))

    def test_init_leaves_primary_checkout_clean(self) -> None:
        self._init()
        status = subprocess.check_output(["git", "-C", str(self.repo), "status", "--porcelain"], text=True)
        self.assertEqual(status.strip(), "")

    def test_handoff_withholds_plan_when_heldout_regresses_against_baseline(self) -> None:
        # Heldout reads heldout.txt minus the target: improving the target makes heldout worse.
        (self.repo / "heldout.py").write_text(
            "from pathlib import Path\n"
            "t = float(Path('target.txt').read_text().split()[0])\n"
            "print(f'metric: {10.0 - t}')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "add", "heldout.py"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "heldout"], check=True)
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        cmd = f'"{Path(sys.executable).as_posix()}" heldout.py'
        result = optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertTrue(result["heldout_regressed"])
        self.assertEqual(result["heldout_baseline_metric"], 9.0)
        self.assertNotIn("pawl_plan_path", result)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "5.0\n")

    def _commit_heldout_reversed(self) -> str:
        # Heldout prints 10 minus the target: improving the target makes heldout worse.
        (self.repo / "heldout.py").write_text(
            "from pathlib import Path\n"
            "t = float(Path('target.txt').read_text().split()[0])\n"
            "print(f'metric: {10.0 - t}')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "add", "heldout.py"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "heldout"], check=True)
        return f'"{Path(sys.executable).as_posix()}" heldout.py'

    def test_heldout_command_that_caches_its_score_is_refused(self) -> None:
        # The cache would carry the winner's heldout score into the baseline run and hide a regression.
        (self.repo / "heldout.py").write_text(
            "from pathlib import Path\n"
            "cache = Path('heldout-score.txt')\n"
            "if not cache.exists():\n"
            "    cache.write_text(str(10.0 - float(Path('target.txt').read_text().split()[0])))\n"
            "print(f'metric: {float(cache.read_text())}')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "add", "heldout.py"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "caching heldout"], check=True)
        cmd = f'"{Path(sys.executable).as_posix()}" heldout.py'
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        with self.assertRaisesRegex(optimize.OptimizeError, "heldout-score.txt"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        # The leftover cache is recorded, so a second attempt cannot quietly reuse it.
        with self.assertRaisesRegex(optimize.OptimizeError, "heldout-score.txt"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def _commit_heldout(self, source: str, extra: dict[str, str] | None = None) -> str:
        (self.repo / "heldout.py").write_text(source, encoding="utf-8")
        for name, text in (extra or {}).items():
            (self.repo / name).write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "heldout"], check=True)
        return f'"{Path(sys.executable).as_posix()}" heldout.py'

    def test_heldout_cache_in_an_ignored_folder_is_refused(self) -> None:
        cmd = self._commit_heldout(
            "from pathlib import Path\n"
            "cache = Path('heldout-cache/score.txt')\n"
            "if not cache.exists():\n"
            "    cache.parent.mkdir(exist_ok=True)\n"
            "    cache.write_text(str(10.0 - float(Path('target.txt').read_text().split()[0])))\n"
            "print(f'metric: {float(cache.read_text())}')\n",
            {".gitignore": "heldout-cache/\n"},
        )
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        with self.assertRaisesRegex(optimize.OptimizeError, "heldout-cache/score.txt"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def _assert_heldout_cache_refused(self, cache_path: str) -> None:
        cmd = self._commit_heldout(
            "from pathlib import Path\n"
            f"cache = Path('{cache_path}')\n"
            "if not cache.exists():\n"
            "    cache.parent.mkdir(parents=True, exist_ok=True)\n"
            "    cache.write_text(str(10.0 - float(Path('target.txt').read_text().split()[0])))\n"
            "print(f'metric: {float(cache.read_text())}')\n"
        )
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        with self.assertRaisesRegex(optimize.OptimizeError, re.escape(cache_path)):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_heldout_cache_in_a_pycache_folder_is_refused(self) -> None:
        # Only bytecode is skipped there; a score file beside it is heldout output.
        self._assert_heldout_cache_refused("__pycache__/score.txt")

    def test_heldout_cache_under_ratchet_worktrees_is_refused(self) -> None:
        # Only an actual linked worktree there is skipped; a loose file is heldout output.
        self._assert_heldout_cache_refused(".ratchet/worktrees/score.txt")

    def _other_worktree(self, work_dir: Path) -> Path:
        other = work_dir / ".ratchet" / "worktrees" / "other"
        subprocess.run(["git", "-C", str(work_dir), "worktree", "add", "-q", "--detach", str(other)], check=True)
        return other

    def test_in_place_heldout_accepts_a_worktree_that_existed_before(self) -> None:
        # Another run's worktree under .ratchet/worktrees/ is in both snapshots, so it is not heldout output.
        cmd = self._commit_heldout(
            "from pathlib import Path\n"
            "print(f\"metric: {float(Path('target.txt').read_text().split()[0])}\")\n"
        )
        work_dir = self._init(in_place=True)
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        self._other_worktree(work_dir)
        result = optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse(result.get("heldout_regressed"))
        self.assertTrue((work_dir / "pawl-plan.json").exists())

    def test_in_place_heldout_cache_inside_a_worktree_it_creates_is_refused(self) -> None:
        cmd = self._commit_heldout(
            "import subprocess\n"
            "from pathlib import Path\n"
            "hide = Path('.ratchet/worktrees/hide')\n"
            "if not hide.exists():\n"
            "    subprocess.run(['git', 'worktree', 'add', '-q', '--detach', str(hide)], check=True)\n"
            "    (hide / 'score.txt').write_text(Path('target.txt').read_text())\n"
            "print(f\"metric: {float((hide / 'score.txt').read_text().split()[0])}\")\n"
        )
        work_dir = self._init(in_place=True)
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        with self.assertRaisesRegex(optimize.OptimizeError, re.escape(".ratchet/worktrees/hide")):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_in_place_heldout_cache_inside_an_existing_worktree_is_refused(self) -> None:
        cmd = self._commit_heldout(
            "from pathlib import Path\n"
            "cache = Path('.ratchet/worktrees/other/score.txt')\n"
            "if not cache.exists():\n"
            "    cache.write_text(Path('target.txt').read_text())\n"
            "print(f'metric: {float(cache.read_text().split()[0])}')\n"
        )
        work_dir = self._init(in_place=True)
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        self._other_worktree(work_dir)
        with self.assertRaisesRegex(optimize.OptimizeError, re.escape(".ratchet/worktrees/other/score.txt")):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_files_under_fails_closed_when_a_folder_cannot_be_read(self) -> None:
        # os.walk skips unreadable folders silently; a skipped folder could hide heldout output.
        with self.assertRaisesRegex(optimize.OptimizeError, "Could not list files"):
            optimize.files_under(self.repo, "vanished/")

    @unittest.skipIf(os.name == "nt", "creating symlinks on Windows needs extra privileges")
    def test_files_under_lists_a_symlinked_folder(self) -> None:
        # os.walk does not descend into a linked folder, so the link itself must show up as new output.
        outside = Path(self.tmp.name) / "outside-cache"
        outside.mkdir()
        (outside / "score.txt").write_text("5.0\n", encoding="utf-8")
        nested = self.repo / "nested"
        nested.mkdir()
        (nested / "plain.txt").write_text("x\n", encoding="utf-8")
        (nested / "cache").symlink_to(outside, target_is_directory=True)
        listed = optimize.files_under(self.repo, "nested/")
        self.assertIn("nested/cache", listed)
        self.assertIn("nested/plain.txt", listed)

    def test_heldout_cache_named_like_bytecode_is_refused(self) -> None:
        # Evaluations run with PYTHONDONTWRITEBYTECODE, so a new .pyc is output the command wrote itself.
        self._assert_heldout_cache_refused("__pycache__/score.cpython-313.pyc")

    def test_heldout_cache_under_the_ratchet_folder_is_refused(self) -> None:
        # Only .ratchet/worktrees/ (an in-place run's worktrees) is skipped.
        self._assert_heldout_cache_refused(".ratchet/score.txt")

    def test_interrupted_heldout_records_the_cache_it_left(self) -> None:
        # Interrupted after writing its cache: the retry must refuse the cache, not read it on both sides.
        cmd = self._commit_heldout("print('metric: 1.0')\n")
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")

        def interrupted(cwd, *args, **kwargs):
            (Path(cwd) / "heldout-score.txt").write_text("5.0\n", encoding="utf-8")
            raise KeyboardInterrupt

        with mock.patch.object(optimize, "run_eval_once", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "heldout-score.txt"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_heldout_cache_left_by_a_run_that_rewrote_tracked_files_is_recorded(self) -> None:
        # The first run writes a cache and rewrites notes.md; a retry would read the cache and pass.
        cmd = self._commit_heldout(
            "from pathlib import Path\n"
            "cache = Path('heldout-score.txt')\n"
            "if not cache.exists():\n"
            "    cache.write_text(str(10.0 - float(Path('target.txt').read_text().split()[0])))\n"
            "    Path('notes.md').write_text('rewritten\\n')\n"
            "print(f'metric: {float(cache.read_text())}')\n"
        )
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        with self.assertRaisesRegex(optimize.OptimizeError, "changed tracked files"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "heldout-score.txt"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_in_place_init_refuses_a_checkout_that_already_holds_run_state(self) -> None:
        first = self._init(in_place=True)
        cfg_before = (first / ".scalar_config.json").read_text(encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, ".scalar_config.json"):
            self._init(in_place=True, slug="climb-two")
        self.assertEqual((first / ".scalar_config.json").read_text(encoding="utf-8"), cfg_before)
        branches = subprocess.check_output(["git", "-C", str(self.repo), "branch", "--list", "autoresearch/climb-two"], text=True)
        self.assertEqual(branches.strip(), "")

    def test_regressed_heldout_removes_an_earlier_promotion_plan(self) -> None:
        cmd = self._commit_heldout_reversed()
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        first = optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue((work_dir / "pawl-plan.json").is_file(), first)
        second = optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertTrue(second["heldout_regressed"])
        self.assertFalse((work_dir / "pawl-plan.json").exists(), "stale promotion plan survived a heldout regression")

    def test_failed_heldout_removes_an_earlier_promotion_plan(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue((work_dir / "pawl-plan.json").is_file())
        failing = f'"{Path(sys.executable).as_posix()}" -c "raise SystemExit(1)"'
        with self.assertRaises(optimize.OptimizeError):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=failing, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists(), "promotion plan survived a failed heldout check")

    def test_handoff_refuses_when_head_is_not_the_recorded_best_commit(self) -> None:
        cmd = self._commit_heldout_reversed()
        work_dir = self._init()
        base = self._head(work_dir)
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        subprocess.run(["git", "-C", str(work_dir), "checkout", "-q", "--detach", base], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertIn("best commit", str(ctx.exception))
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_non_ascii_target_name_is_not_treated_as_out_of_scope(self) -> None:
        name = "targ\u00e9.txt"
        (self.repo / name).write_text("1.0\n", encoding="utf-8")
        (self.repo / "eval_u.py").write_text(
            "from pathlib import Path\n"
            f"value = float(Path({name!r}).read_text(encoding='utf-8').split()[0])\n"
            "print('metric: ' + str(value))\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "unicode target"], check=True)
        work_dir = self._init(target_glob="targ\u00e9.*", eval_file="eval_u.py")
        (work_dir / name).write_text("2.0\n", encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "raise the accented target")
        self.assertEqual(result["status"], "keep", result)

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_init_refuses_target_that_is_already_a_symlink(self) -> None:
        # A committed symlink target lets the evaluator read a file the scope check never sees.
        outside = Path(self.tmp.name) / "outside.txt"
        outside.write_text("1.0\n", encoding="utf-8")
        (self.repo / "target.txt").unlink()
        os.symlink(str(outside), self.repo / "target.txt")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "symlinked target"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init()

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_init_refuses_evaluator_that_is_a_symlink(self) -> None:
        # init would hash the link's destination while later steps compare the link blob itself.
        (self.repo / "graders").mkdir()
        (self.repo / "graders" / "real_eval.py").write_text(EVAL_PY, encoding="utf-8")
        (self.repo / "eval.py").unlink()
        os.symlink("graders/real_eval.py", self.repo / "eval.py")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "symlinked evaluator"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init()

    def test_init_refuses_tracked_file_named_like_an_optimizer_artifact(self) -> None:
        # A tracked results.tsv would be dirtied by Run 0 and drag every candidate out of scope.
        (self.repo / "results.tsv").write_text("kept by the project\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "results.tsv"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "tracked results"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "results.tsv"):
            self._init()
        self.assertFalse((self.repo / ".ratchet" / "worktrees" / "climb").exists())

    def _commit_paths(self, *rel_paths: str) -> None:
        for rel in rel_paths:
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("kept by the project\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "project files"], check=True)

    def test_init_refuses_artifact_clash_hidden_by_a_staged_deletion(self) -> None:
        # The worktree is built from HEAD, so a deletion staged only in the index must not hide the clash.
        self._commit_paths("results.tsv")
        subprocess.run(["git", "-C", str(self.repo), "rm", "-q", "--cached", "results.tsv"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "results.tsv"):
            self._init()

    def test_init_refuses_artifact_clash_that_differs_only_in_case(self) -> None:
        # Results.tsv and results.tsv are the same file once the repo is checked out on Windows or macOS.
        self._commit_paths("Results.tsv")
        with self.assertRaisesRegex(optimize.OptimizeError, "Results.tsv"):
            self._init()

    def test_init_refuses_tracked_directory_named_like_an_artifact(self) -> None:
        self._commit_paths("results.tsv/old")
        with self.assertRaisesRegex(optimize.OptimizeError, "results.tsv/old"):
            self._init()

    # Codex review on PR 14 (6062bc4).

    def test_evaluator_path_with_a_parent_step_is_stored_canonical(self) -> None:
        # git rev-parse <commit>:graders/../eval.py finds nothing, so every step would fail the integrity check.
        self._commit_paths("graders/readme.txt")
        work_dir = self._init(eval_file="graders/../eval.py")
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["eval_file"], "eval.py")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise to two")["status"], "keep")

    def test_scope_check_sees_through_a_parent_step_in_the_evaluator_path(self) -> None:
        # "graders/../eval.py" does not match the glob "eval.*" as written, but it names eval.py.
        self._commit_paths("graders/readme.txt")
        with self.assertRaisesRegex(optimize.OptimizeError, "also matches the evaluator"):
            self._init(eval_file="graders/../eval.py", target_glob="eval.*")

    def _commit_gitlink(self, repo: Path, rel: str) -> None:
        # A checked-out repository committed inside another is recorded as a gitlink, as a submodule is.
        nested = repo / rel
        nested.mkdir()
        subprocess.run(["git", "init", "-q", str(nested)], check=True)
        (nested / "lib.txt").write_text("1.0\n", encoding="utf-8")
        for args in (
            ["add", "lib.txt"],
            ["-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "lib"],
        ):
            subprocess.run(["git", "-C", str(nested), *args], check=True)
        subprocess.run(["git", "-C", str(repo), "add", rel], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "submodule target"], check=True)

    def test_init_refuses_a_submodule_inside_the_target_scope(self) -> None:
        # Rejecting a candidate resets the gitlink but not the submodule checkout, so later rounds
        # would start from the rejected revision.
        self._commit_gitlink(self.repo, "target.lib")
        with self.assertRaisesRegex(optimize.OptimizeError, "submodule"):
            self._init()

    def test_step_reverts_a_submodule_added_inside_the_target_scope(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        self._commit_gitlink(work_dir, "target.lib")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "submodule"):
            optimize.step_optimization(str(work_dir), "pin a library revision")
        self.assertEqual(self._head(work_dir), best)

    def test_rejected_submodule_checkout_is_named_to_move_aside(self) -> None:
        # The reset drops the gitlink but leaves the nested checkout, which would block every later round.
        work_dir = self._init()
        self._commit_gitlink(work_dir, "target.lib")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, r"move these out of the worktree.*target\.lib"):
            optimize.step_optimization(str(work_dir), "pin a library revision")
        self.assertTrue((work_dir / "target.lib" / "lib.txt").is_file(), "the checkout is listed, never deleted")

    @unittest.skipIf(os.name == "nt", "Windows worker cleanup needs Job Objects (one of Kyle's design calls)")
    def test_worker_left_by_a_successful_evaluation_is_stopped(self) -> None:
        # The evaluator exits 0 at once; a detached child sleeps, then would write a file after the
        # score was accepted.
        late = self.repo / "late.txt"
        script = self.repo / "spawn_eval.py"
        script.write_text(
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(1.5); open(\"late.txt\", \"w\").write(\"0\")'], "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('metric: 2.0')\n",
            encoding="utf-8",
        )
        result = optimize.run_eval_once(
            self.repo, f'"{Path(sys.executable).as_posix()}" spawn_eval.py', timeout_sec=30, write_run_log=False
        )
        self.assertEqual(result.metric, 2.0)
        time.sleep(3)
        self.assertFalse(late.exists(), "a worker the evaluator started kept running after the score was taken")

    @unittest.skipIf(os.name == "nt", "a colon cannot appear in a Windows file name")
    def test_posix_evaluator_name_that_looks_like_a_drive_is_accepted(self) -> None:
        # On POSIX "C:eval.py" is an ordinary file name, not a drive-relative path.
        subprocess.run(["git", "-C", str(self.repo), "mv", "eval.py", "C:eval.py"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "colon eval"], check=True)
        work_dir = self._init(eval_file="C:eval.py")
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["eval_file"], "C:eval.py")

    def test_init_refuses_an_evaluator_path_outside_the_repository(self) -> None:
        with self.assertRaisesRegex(optimize.OptimizeError, "inside the repository"):
            self._init(eval_file="../eval.py")

    @unittest.skipIf(os.name == "nt", "a backslash is a separator on Windows and symlinks need extra privileges")
    def test_init_refuses_symlinked_evaluator_whose_name_has_a_backslash(self) -> None:
        (self.repo / "graders").mkdir()
        (self.repo / "graders" / "real_eval.py").write_text(EVAL_PY, encoding="utf-8")
        os.symlink("graders/real_eval.py", self.repo / "ev\\al.py")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "backslash evaluator"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init(eval_file="ev\\al.py")

    def test_handoff_marks_plan_as_ui_when_winner_deletes_the_last_ui_target(self) -> None:
        # Deleting the only HTML target must still route the promotion through the UI gate.
        self._commit_paths("target.html")
        work_dir = self._init()
        (work_dir / "target.html").unlink()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "drop the page, raise the metric")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        plan = json.loads((work_dir / "pawl-plan.json").read_text(encoding="utf-8"))
        self.assertTrue(plan["ui"], plan)

    def test_step_ignores_inherited_git_location_variables(self) -> None:
        # GIT_DIR / GIT_WORK_TREE from the caller must not redirect git away from the worktree.
        work_dir = self._init()
        primary_head = self._head(self.repo)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        hostile = {"GIT_DIR": str(self.repo / ".git"), "GIT_WORK_TREE": str(self.repo)}
        with mock.patch.dict(os.environ, hostile):
            result = optimize.step_optimization(str(work_dir), "raise under hostile env")
        self.assertEqual(result["status"], "keep", result)
        self.assertEqual(self._head(self.repo), primary_head)
        self.assertEqual((self.repo / "target.txt").read_text(encoding="utf-8"), "1.0\n")

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_init_refuses_target_glob_that_traverses_a_symlinked_folder(self) -> None:
        outside = Path(self.tmp.name) / "outside-dir"
        outside.mkdir()
        (outside / "target.txt").write_text("1.0\n", encoding="utf-8")
        os.symlink(str(outside), self.repo / "targets")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "symlinked folder"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init(target_glob="targets/*.txt")

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_init_refuses_wildcard_folder_glob_that_reaches_a_symlinked_folder(self) -> None:
        outside = Path(self.tmp.name) / "outside-dir"
        outside.mkdir()
        (outside / "target.txt").write_text("1.0\n", encoding="utf-8")
        os.symlink(str(outside), self.repo / "targets")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "symlinked folder"], check=True)
        for i, glob in enumerate(("t*/*.txt", "*/target.txt", "[t]argets/*.txt", "*.txt")):
            with self.subTest(glob=glob):
                with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
                    self._init(slug=f"wild{i}", target_glob=glob)

    def test_init_allows_glob_that_cannot_reach_a_symlinked_folder(self) -> None:
        if os.name == "nt":
            self.skipTest("symlinks need extra privileges on Windows")
        outside = Path(self.tmp.name) / "outside-dir"
        outside.mkdir()
        os.symlink(str(outside), self.repo / "vendor")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "unrelated symlink"], check=True)
        work_dir = self._init(target_glob="target.*")
        self.assertTrue((work_dir / ".scalar_config.json").is_file())

    @unittest.skipIf(os.name == "nt", "process-group kill is POSIX-specific")
    def test_interrupted_evaluation_kills_the_evaluator(self) -> None:
        work_dir = self._init()
        spawned: list[subprocess.Popen] = []
        real_popen = subprocess.Popen

        class InterruptingPopen(real_popen):  # type: ignore[misc, valid-type]
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                spawned.append(self)

            def communicate(self, input=None, timeout=None):
                if timeout and timeout > 10 and not getattr(self, "_interrupted", False):
                    self._interrupted = True
                    raise KeyboardInterrupt
                return super().communicate(input, timeout)

        cmd = f'"{Path(sys.executable).as_posix()}" -c "import time; time.sleep(30)"'
        with mock.patch("subprocess.Popen", InterruptingPopen):
            with self.assertRaises(KeyboardInterrupt):
                optimize.run_eval_once(work_dir, cmd, 20, write_run_log=False)
        self.assertTrue(spawned)
        self.addCleanup(lambda: spawned[0].poll() is None and spawned[0].kill())
        try:
            spawned[0].wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.fail("evaluator survived the interrupt")

    def test_interrupted_step_restores_the_recorded_best_commit(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with mock.patch.object(optimize, "run_eval_seeds", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                optimize.step_optimization(str(work_dir), "interrupted")
        self.assertEqual(self._head(work_dir), best)
        # The candidate edit is kept as an uncommitted change so the next step can retry it.
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")

    def test_interrupted_step_after_an_outside_commit_restores_the_recorded_best_commit(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        # A target-only commit made outside step sits between the champion and the candidate.
        (work_dir / "target.txt").write_text("1.5\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qam", "manual target edit"], check=True)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with mock.patch.object(optimize, "run_eval_seeds", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                optimize.step_optimization(str(work_dir), "interrupted")
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")

    @unittest.skipIf(os.name == "nt", "shell hooks need sh on Windows")
    def test_step_ignores_inherited_git_config_overrides(self) -> None:
        # GIT_CONFIG_COUNT/KEY/VALUE from the caller must not install hooks or other config in the worktree.
        work_dir = self._init()
        hooks = Path(self.tmp.name) / "hostile-hooks"
        hooks.mkdir()
        marker = Path(self.tmp.name) / "hook-ran"
        hook = hooks / "pre-commit"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        hostile = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(hooks)}
        with mock.patch.dict(os.environ, hostile):
            result = optimize.step_optimization(str(work_dir), "raise under hostile config")
        self.assertEqual(result["status"], "keep", result)
        self.assertFalse(marker.exists())

    def test_in_place_init_refuses_an_existing_experiment_branch(self) -> None:
        start = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", "-b", "autoresearch/climb"], check=True)
        (self.repo / "target.txt").write_text("9.0\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "earlier winner"], check=True)
        winner = self._head(self.repo)
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", start], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "already exists"):
            self._init(in_place=True)
        ref = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "autoresearch/climb"], text=True).strip()
        self.assertEqual(ref, winner)

    def test_init_refuses_evaluator_that_leaves_untracked_files(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "Path('evaluation-report.json').write_text('{}', encoding='utf-8')\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "reporting eval"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "evaluation-report.json"):
            self._init()

    def test_step_refuses_untracked_non_target_file_and_keeps_the_candidate(self) -> None:
        work_dir = self._init()
        base = self._head(work_dir)
        (work_dir / "stray-report.json").write_text("{}", encoding="utf-8")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "stray-report.json"):
            optimize.step_optimization(str(work_dir), "raise beside a stray file")
        self.assertEqual(self._head(work_dir), base)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")

    def test_discard_after_an_outside_commit_restores_the_recorded_best_commit(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("0.5\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qam", "manual target edit"], check=True)
        (work_dir / "target.txt").write_text("0.0\n", encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "lower")
        self.assertEqual(result["status"], "discard", result)
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "1.0\n")

    def test_step_rejects_candidate_whose_evaluation_leaves_untracked_files(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "if float(first) > 1.5:\n    Path('late-report.json').write_text('{}', encoding='utf-8')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "conditional report"], check=True)
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "raise")
        self.assertEqual(result["status"], "crash", result)
        self.assertEqual(result["reason"], "evaluator_created_untracked_files")
        self.assertIn("late-report.json", result["changed"])
        self.assertEqual(self._head(work_dir), best)

    def test_evaluator_output_matching_the_target_glob_blocks_the_next_step(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "if float(first) > 1.5:\n    Path('target.extra').write_text('x', encoding='utf-8')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "target-shaped output"], check=True)
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "crash")
        (work_dir / "target.txt").write_text("3.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "target.extra"):
            optimize.step_optimization(str(work_dir), "raise again")
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "3.0\n")

    def test_staged_evaluator_output_still_blocks_the_next_step(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "if float(first) > 1.5:\n    Path('target.extra').write_text('x', encoding='utf-8')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "target-shaped output"], check=True)
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "crash")
        # Staging hides the file from `git ls-files --others`, which the guard used to rely on.
        subprocess.run(["git", "-C", str(work_dir), "add", "target.extra"], check=True)
        (work_dir / "target.txt").write_text("3.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "target.extra"):
            optimize.step_optimization(str(work_dir), "raise again")
        self.assertEqual(self._head(work_dir), best)

    def test_in_place_failed_baseline_recovery_lets_the_same_slug_retry(self) -> None:
        start = subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "--abbrev-ref", "HEAD"], text=True
        ).strip()
        (self.repo / "eval.py").write_text("print('no metric here')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "silent eval"], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            self._init(in_place=True)
        message = str(ctx.exception)
        command = message.split("first run: ", 1)[1].splitlines()[0]
        subprocess.run(command, shell=True, check=True, capture_output=True)
        self.assertIn("which hold this failed run's state: ", message)
        leftovers = message.split("which hold this failed run's state: ", 1)[1].splitlines()[0].split(", ")
        self.assertIn(".eval.sha256", leftovers)
        aside = Path(self.tmp.name) / "aside"
        aside.mkdir()
        for name in leftovers:
            shutil.move(str(self.repo / name), str(aside / name))
        self.assertEqual(
            subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip(),
            start,
        )
        os.chmod(self.repo / "eval.py", 0o644)
        (self.repo / "eval.py").write_text(EVAL_PY, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "working eval"], check=True)
        work_dir = self._init(in_place=True)
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseline_metric"], 1.0)

    @unittest.skipIf(os.name == "nt", "the branch name below is a POSIX shell injection")
    def test_recovery_command_quotes_a_branch_name_with_shell_characters(self) -> None:
        branch = "topic;touch${IFS}pwned;#"
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-qb", branch], check=True)
        (self.repo / "eval.py").write_text("print('no metric here')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "silent eval"], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            self._init(in_place=True)
        command = str(ctx.exception).split("first run: ", 1)[1].splitlines()[0]
        subprocess.run(command, shell=True, check=True, capture_output=True, cwd=self.tmp.name)
        self.assertFalse((Path(self.tmp.name) / "pwned").exists())
        current = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "--abbrev-ref", "HEAD"], text=True)
        self.assertEqual(current.strip(), branch)

    @unittest.skipUnless(os.name == "nt", "the branch name below is a cmd.exe injection")
    def test_recovery_command_quotes_a_branch_name_for_cmd(self) -> None:
        # Windows forbids > in ref file names, so the proof is the exact branch coming back: unquoted,
        # cmd.exe would run `git checkout topic`, which fails, then `cd` as a second command.
        branch = "topic&cd"
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-qb", branch], check=True)
        (self.repo / "eval.py").write_text("print('no metric here')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "silent eval"], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            self._init(in_place=True)
        command = str(ctx.exception).split("first run: ", 1)[1].splitlines()[0]
        subprocess.run(command, shell=True, check=True, capture_output=True, cwd=self.tmp.name)
        current = subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", "--abbrev-ref", "HEAD"], text=True)
        self.assertEqual(current.strip(), branch)

    def test_shell_command_quotes_cmd_metacharacters_on_windows(self) -> None:
        with mock.patch.object(optimize.os, "name", "nt"):
            line = optimize.shell_command(["git", "-C", r"C:\repo&x", "checkout", "topic&cd>pwned", "50%off"])
        self.assertEqual(line, '"git" "-C" "C:\\repo&x" "checkout" "topic&cd>pwned" "50"^%"off"')

    def test_windows_split_matches_list2cmdline_backslash_rules(self) -> None:
        # list2cmdline doubles a backslash run before a quote; the split must undo that, not read
        # the last backslash as escaping the closing quote.
        cases = [
            ["python", "eval.py", "--data", "C:\\benchmark data\\"],
            ["python", "-c", 'print("hi")', "a\\\\b", "x\\\\"],
            ["tool", 'say \\"quoted\\"', "C:\\", "plain\\path"],
        ]
        for args in cases:
            with self.subTest(args=args):
                line = subprocess.list2cmdline(args)
                self.assertEqual(optimize.split_command_args(line, is_windows=True), args)

    @unittest.skipUnless(os.name == "nt", "compares against the C runtime's own argument split")
    def test_windows_split_matches_the_c_runtime(self) -> None:
        tail = '"C:\\data dir\\\\" a\\\\b "x\\"y" "say ""hi""" \\"bare'
        line = f'"{sys.executable}" -c "import json, sys; print(json.dumps(sys.argv[1:]))" {tail}'
        out = subprocess.run(line, check=True, capture_output=True, text=True)
        expected = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *json.loads(out.stdout)]
        self.assertEqual(optimize.split_command_args(line, is_windows=True), expected)

    def test_shell_command_doubles_backslashes_before_a_closing_quote_on_windows(self) -> None:
        # Unpaired, the final \\" of "C:\\" would reach the program as a literal quote.
        with mock.patch.object(optimize.os, "name", "nt"):
            line = optimize.shell_command(["git", "-C", "C:\\", "a\\\\b\\"])
        self.assertEqual(line, '"git" "-C" "C:\\\\" "a\\\\b\\\\"')

    @unittest.skipUnless(os.name == "nt", "checks how cmd.exe and the C runtime split the quoted line")
    def test_shell_command_round_trips_through_cmd(self) -> None:
        values = ["C:\\", "a&b|c<d>e^f", "50%off", "%PATH%", 'say "hi"&x', "trailing\\"]
        probe = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *values]
        out = subprocess.run(optimize.shell_command(probe), shell=True, check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(out.stdout), values)

    def test_in_place_recovery_lists_files_the_baseline_evaluator_left(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "Path('out.txt').write_text('x', encoding='utf-8')\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "eval leaves output"], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            self._init(in_place=True)
        message = str(ctx.exception)
        leftovers = message.split("which hold this failed run's state: ", 1)[1].splitlines()[0].split(", ")
        self.assertIn("out.txt", leftovers)
        command = message.split("first run: ", 1)[1].splitlines()[0]
        subprocess.run(command, shell=True, check=True, capture_output=True)
        aside = Path(self.tmp.name) / "aside"
        aside.mkdir()
        for name in leftovers:
            shutil.move(str(self.repo / name), str(aside / name))
        os.chmod(self.repo / "eval.py", 0o644)
        (self.repo / "eval.py").write_text(EVAL_PY, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "working eval"], check=True)
        work_dir = self._init(in_place=True)
        self.assertEqual(json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))["baseline_metric"], 1.0)

    def test_step_refuses_a_linked_config_before_committing_the_candidate(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        os.link(work_dir / ".scalar_config.json", Path(self.tmp.name) / "config-copy.json")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "hard link"):
            optimize.step_optimization(str(work_dir), "raise")
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")

    def test_step_recovers_when_the_evaluator_links_the_config(self) -> None:
        (self.repo / "eval.py").write_text(
            EVAL_PY + "import os\nif float(first) > 1.5:\n    os.link('.scalar_config.json', '../linked-config.json')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "eval links config on a gain"], check=True)
        work_dir = self._init()
        best = self._head(work_dir)
        rows_before = (work_dir / "results.tsv").read_text(encoding="utf-8")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "hard link"):
            optimize.step_optimization(str(work_dir), "raise")
        self.assertEqual(self._head(work_dir), best)
        self.assertEqual((work_dir / "target.txt").read_text(encoding="utf-8"), "2.0\n")
        self.assertEqual((work_dir / "results.tsv").read_text(encoding="utf-8"), rows_before)

    def test_unreadable_config_still_removes_an_earlier_promotion_plan(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue((work_dir / "pawl-plan.json").is_file())
        (work_dir / ".scalar_config.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_scope_rejection_after_an_outside_commit_restores_the_recorded_best_commit(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "notes.md").write_text("drift\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qam", "non-target drift"], check=True)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "changed since the base commit"):
            optimize.step_optimization(str(work_dir), "raise beside drift")
        self.assertEqual(self._head(work_dir), best)

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_step_rejects_a_target_symlink_committed_outside_step(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        outside = Path(self.tmp.name) / "outside-metric.txt"
        outside.write_text("9.0\n", encoding="utf-8")
        (work_dir / "target.txt").unlink()
        os.symlink(str(outside), work_dir / "target.txt")
        subprocess.run(["git", "-C", str(work_dir), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qm", "manual symlink"], check=True)
        (work_dir / "target.md").write_text("new target\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            optimize.step_optimization(str(work_dir), "add a target beside the link")
        self.assertEqual(self._head(work_dir), best)

    def test_net_lines_are_measured_against_the_recorded_best_commit(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("1.0\n" + "".join(f"pad {i}\n" for i in range(25)), encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qam", "manual padding"], check=True)
        (work_dir / "target.txt").write_text("1.0\n" + "".join(f"pad {i}\n" for i in range(24)), encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "trim one line")
        self.assertEqual(result["net_lines"], 24, result)
        self.assertEqual(result["status"], "discard", result)

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_in_place_init_refuses_a_symlinked_run_state_file(self) -> None:
        (self.repo / ".gitignore").write_text(".eval.sha256\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "ignore lock"], check=True)
        outside = Path(self.tmp.name) / "victim.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        os.symlink(str(outside), self.repo / ".eval.sha256")
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init(in_place=True)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me\n")

    def test_failed_baseline_explains_how_to_retry_with_the_same_slug(self) -> None:
        (self.repo / "eval.py").write_text("print('no metric here')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "silent eval"], check=True)
        with self.assertRaises(optimize.OptimizeError) as ctx:
            self._init()
        # On Windows each argument is double-quoted for cmd.exe, so compare the words without quotes.
        words = str(ctx.exception).replace('"', "")
        self.assertIn("worktree remove --force", words)
        self.assertIn("branch -D autoresearch/climb", words)

    def test_step_survives_metrics_whose_spread_overflows(self) -> None:
        work_dir = self._init()
        best = self._head(work_dir)
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        runs = [
            optimize.ScalarEvalResult(metric=m, secondary="", duration_ms=1, exit_code=0, timed_out=False, log_tail="")
            for m in (0.0, 1e200)
        ]
        with mock.patch.object(optimize, "run_eval_seeds", return_value=runs):
            result = optimize.step_optimization(str(work_dir), "huge spread")
        # The spread is as wide as the mean, so the candidate sits inside the noise band.
        self.assertEqual(result["status"], "discard", result)
        self.assertEqual(result["reason"], "no_gain", result)
        self.assertEqual(self._head(work_dir), best)

    def test_step_keeps_a_finite_gain_whose_percentage_overflows(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        runs = [
            optimize.ScalarEvalResult(metric=1.7e308, secondary="", duration_ms=1, exit_code=0, timed_out=False, log_tail="")
            for _ in range(2)
        ]
        with mock.patch.object(optimize, "run_eval_seeds", return_value=runs):
            result = optimize.step_optimization(str(work_dir), "huge but finite gain")
        self.assertEqual(result["status"], "keep", result)
        self.assertEqual(result["reason"], "metric_gain", result)

    def test_interrupted_baseline_explains_how_to_retry_with_the_same_slug(self) -> None:
        with mock.patch.object(optimize, "run_eval_seeds", side_effect=KeyboardInterrupt):
            with self.assertRaises(optimize.OptimizeError) as ctx:
                self._init()
        message = str(ctx.exception)
        self.assertIn("interrupted", message)
        command = message.split("first run: ", 1)[1].splitlines()[0]
        subprocess.run(command, shell=True, check=True, capture_output=True)
        work_dir = self._init()
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseline_metric"], 1.0)

    def test_in_place_init_refuses_a_hard_linked_gitignore(self) -> None:
        shared = Path(self.tmp.name) / "shared-ignore.txt"
        shared.write_text("*.tmp\n", encoding="utf-8")
        os.link(shared, self.repo / ".gitignore")
        subprocess.run(["git", "-C", str(self.repo), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "shared ignore"], check=True)
        start = self._head(self.repo)
        with self.assertRaisesRegex(optimize.OptimizeError, "hard link"):
            self._init(in_place=True)
        self.assertEqual(shared.read_text(encoding="utf-8"), "*.tmp\n")
        self.assertEqual(self._head(self.repo), start)
        branches = subprocess.check_output(["git", "-C", str(self.repo), "branch", "--list", "autoresearch/*"], text=True)
        self.assertEqual(branches.strip(), "")

    def test_in_place_init_refuses_a_hard_linked_run_state_file(self) -> None:
        (self.repo / ".gitignore").write_text("results.tsv\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "ignore results"], check=True)
        outside = Path(self.tmp.name) / "shared.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        os.link(outside, self.repo / "results.tsv")
        with self.assertRaisesRegex(optimize.OptimizeError, "hard link"):
            self._init(in_place=True)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me\n")

    def test_failed_promotion_prerequisite_removes_an_earlier_promotion_plan(self) -> None:
        cmd = self._commit_heldout_reversed()
        work_dir = self._init()
        (work_dir / "target.txt").write_text("5.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue((work_dir / "pawl-plan.json").is_file())
        (work_dir / "target.txt").write_text("6.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "Commit or discard"):
            optimize.handoff_optimization(str(work_dir), heldout_cmd=cmd, emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_handoff_marks_svg_target_as_ui(self) -> None:
        self._commit_paths("target.svg")
        work_dir = self._init()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        plan = json.loads((work_dir / "pawl-plan.json").read_text(encoding="utf-8"))
        self.assertTrue(plan["ui"], plan)

    @unittest.skipIf(os.name == "nt", "symlinks need extra privileges on Windows")
    def test_init_refuses_symlinked_gitignore_and_writes_nothing_outside(self) -> None:
        outside = Path(self.tmp.name) / "unrelated.txt"
        outside.write_text("someone else's file\n", encoding="utf-8")
        os.symlink(str(outside), self.repo / ".gitignore")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "symlinked gitignore"], check=True)
        with self.assertRaisesRegex(optimize.OptimizeError, "symlink"):
            self._init()
        self.assertEqual(outside.read_text(encoding="utf-8"), "someone else's file\n")

if __name__ == "__main__":
    unittest.main()
