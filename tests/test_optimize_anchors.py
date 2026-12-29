"""Regression tests for immutable init anchors stored in the git common dir."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
OPT_SCRIPTS = ROOT / "plugins" / "loxihart-ratchet" / "skills" / "ratchet-optimize" / "scripts"
sys.path.insert(0, str(OPT_SCRIPTS))

import optimize  # noqa: E402

EVAL_PY = (
    "from pathlib import Path\n"
    "raw = Path('target.txt').read_text(encoding='utf-8').strip()\n"
    "print(f'metric: {float(raw)}')\n"
)


class OptimizeInitAnchorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.email", "test@example.com"], check=True)
        (self.repo / "target.txt").write_text("1.0\n", encoding="utf-8")
        (self.repo / "eval.py").write_text(EVAL_PY, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "initial"], check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _head(self, path: Path) -> str:
        return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()

    def _init(self, slug: str = "anchor-test", in_place: bool = False) -> Path:
        res = optimize.init_optimization(
            project_arg=str(self.repo),
            slug=slug,
            goal="raise target score",
            target_glob="target.*",
            eval_file="eval.py",
            in_place=in_place,
        )
        return Path(res["work_dir"])

    def test_step_refuses_tampered_config_and_lock_file(self) -> None:
        work_dir = self._init()
        eval_path = work_dir / "eval.py"
        os.chmod(eval_path, 0o644)
        eval_path.write_text("print('metric: 999.0')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work_dir), "add", "eval.py"], check=True)
        subprocess.run(["git", "-C", str(work_dir), "commit", "-qm", "forge eval"], check=True)
        forged_base = self._head(work_dir)
        forged_sha = optimize.sha256_file(eval_path)
        (work_dir / ".eval.sha256").write_text(f"{forged_sha}  eval.py\n", encoding="utf-8")
        cfg_path = work_dir / ".scalar_config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["target_glob"] = "*"
        cfg["base_commit"] = forged_base
        cfg["eval_sha256"] = forged_sha
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "does not match init anchor"):
            optimize.step_optimization(str(work_dir), "tampered config")

    def test_handoff_refuses_tampered_config_and_removes_stale_plan(self) -> None:
        work_dir = self._init()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        self.assertEqual(optimize.step_optimization(str(work_dir), "raise")["status"], "keep")
        optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue((work_dir / "pawl-plan.json").is_file())
        cfg_path = work_dir / ".scalar_config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["target_glob"] = "*"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "does not match init anchor"):
            optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertFalse((work_dir / "pawl-plan.json").exists())

    def test_missing_init_anchor_fails_closed_on_step_and_handoff(self) -> None:
        work_dir = self._init()
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        anchor_path = optimize.anchor_file_path(work_dir, cfg["slug"])
        self.assertTrue(anchor_path.is_file())
        os.chmod(anchor_path, 0o644)
        anchor_path.unlink()
        (work_dir / "target.txt").write_text("2.0\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "missing or symlinked init anchor"):
            optimize.step_optimization(str(work_dir), "missing anchor")
        with self.assertRaisesRegex(optimize.OptimizeError, "missing or symlinked init anchor"):
            optimize.handoff_optimization(str(work_dir))

    def test_anchor_target_glob_matching_eval_file_is_refused(self) -> None:
        work_dir = self._init()
        cfg_path = work_dir / ".scalar_config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        anchor_path = optimize.anchor_file_path(work_dir, cfg["slug"])
        os.chmod(anchor_path, 0o644)
        anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        anchor["target_glob"] = "*"
        anchor_path.write_text(json.dumps(anchor, indent=2) + "\n", encoding="utf-8")
        cfg["target_glob"] = "*"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(optimize.OptimizeError, "matches evaluator"):
            optimize.verify_anchors(work_dir, cfg)

    def test_in_place_mode_creates_and_verifies_init_anchor(self) -> None:
        work_dir = self._init(in_place=True)
        cfg = json.loads((work_dir / ".scalar_config.json").read_text(encoding="utf-8"))
        anchor_path = optimize.anchor_file_path(work_dir, cfg["slug"])
        self.assertTrue(anchor_path.is_file())
        (work_dir / "target.txt").write_text("3.0\n", encoding="utf-8")
        result = optimize.step_optimization(str(work_dir), "raise in place")
        self.assertEqual(result["status"], "keep", result)
        ho = optimize.handoff_optimization(str(work_dir), emit_pawl_plan=True)
        self.assertTrue(Path(ho["pawl_plan_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
