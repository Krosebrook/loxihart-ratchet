from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = REPO_ROOT / "plugins" / "loxihart-ratchet" / "skills" / "ratchet" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import checkpoint  # noqa: E402


class PawlLedgerCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = (Path(self.tmp.name) / "sample-repo").resolve()
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "ci@loxihart.com"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Loxihart CI"], cwd=self.repo, check=True)
        (self.repo / ".gitignore").write_text(".ratchet/\n", encoding="utf-8")
        (self.repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=self.repo, check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _base_plan(self, ui: bool = False, max_attempts: int = 3) -> dict:
        plan = {
            "title": "Add integer clamp helper",
            "reference": "app.py arithmetic module",
            "acceptance": ["Values below floor return floor", "Values above ceiling return ceiling"],
            "ui": ui,
            "implementer_session": "impl-01",
            "max_attempts": max_attempts,
            "require_adversarial_layers": False,
        }
        if not ui:
            plan["ui_skip_reason"] = "Pure numeric helper with zero UI surface."
        return plan

    def _run_cli(self, *args: str) -> tuple[int, dict | str]:
        cp_script = SCRIPT_DIR / "checkpoint.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(cp_script), "--project", str(self.repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode in (0, 1) and proc.stdout.strip():
            return proc.returncode, json.loads(proc.stdout)
        return proc.returncode, proc.stderr.strip()

    def _write_evidence(self, slug: str, name: str, content: str = "verified output\n") -> str:
        rel = f"evidence/{name}"
        dest = self.repo / ".ratchet" / "checkpoints" / slug / rel
        dest.write_text(content, encoding="utf-8")
        return rel

    def test_full_logic_lifecycle_and_hash_chain_tamper_detection(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "clamp-slice")
        init_res = checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        self.assertEqual(init_res["schema"], 2)

        snap = checkpoint.snapshot_checkpoint(paths)
        rev = snap["revision"]
        self.assertEqual(snap["attempts"], 1)

        ev_b = self._write_evidence("clamp-slice", "pytest.log", "2 passed in 0.01s\n")
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "behavior",
                "revision": rev,
                "verdict": "pass",
                "actor": "tester",
                "session": "impl-01",
                "summary": "Unit tests green.",
                "findings": [],
                "artifacts": [ev_b],
            },
        )

        for idx, gate in enumerate(("review-a", "review-b"), start=1):
            ev_r = self._write_evidence("clamp-slice", f"{gate}.md", f"Independent review {idx} clean\n")
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": gate,
                    "revision": rev,
                    "verdict": "pass",
                    "actor": f"critic-{idx}",
                    "session": f"rev-session-{idx}",
                    "summary": f"Independent critic {idx} verified boundary conditions.",
                    "findings": [],
                    "artifacts": [ev_r],
                },
            )

        ev_a = self._write_evidence("clamp-slice", "approval.txt", "Approved by Kyle\n")
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "approval",
                "revision": rev,
                "verdict": "pass",
                "actor": "kyle",
                "session": "human-01",
                "authority": "human",
                "summary": "Approved for commit.",
                "findings": [],
                "artifacts": [ev_a],
            },
        )

        closed = checkpoint.close_checkpoint(paths)
        self.assertTrue(closed["closed"])
        st = checkpoint.status_checkpoint(paths)
        self.assertTrue(st["ready"])
        self.assertEqual(st["chain_length"], 7)

        state_file = paths.cp_dir / "state.json"
        orig_state_raw = state_file.read_text(encoding="utf-8")
        forged_state = json.loads(orig_state_raw)
        forged_state["attempts"] = 0
        state_file.write_text(json.dumps(forged_state), encoding="utf-8")
        st_state_tampered = checkpoint.status_checkpoint(paths)
        self.assertFalse(st_state_tampered["ready"])
        self.assertTrue(any("diverge from verified ledger.jsonl" in e for e in st_state_tampered["errors"]))
        state_file.write_text(orig_state_raw, encoding="utf-8")

        ledger_file = paths.cp_dir / "ledger.jsonl"
        lines = ledger_file.read_text(encoding="utf-8").splitlines()
        corrupted = json.loads(lines[2])
        corrupted["payload"]["verdict"] = "fail"
        lines[2] = json.dumps(corrupted)
        ledger_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        st_tampered = checkpoint.status_checkpoint(paths)
        self.assertFalse(st_tampered["ready"])
        self.assertTrue(any("Tamper check failed" in e for e in st_tampered["errors"]))

    def test_order_self_review_and_drift_invalidation(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "ui-slice")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=True, max_attempts=2))
        snap = checkpoint.snapshot_checkpoint(paths)
        rev = snap["revision"]
        ev = self._write_evidence("ui-slice", "proof.txt")

        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "ui",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "ui-bot",
                    "session": "impl-01",
                    "summary": "Skipped behavior.",
                    "findings": [],
                    "artifacts": [ev],
                },
            )

        checkpoint.record_gate_report(
            paths,
            {
                "gate": "behavior",
                "revision": rev,
                "verdict": "pass",
                "actor": "runner",
                "session": "impl-01",
                "summary": "Behavior ok.",
                "findings": [],
                "artifacts": [ev],
            },
        )
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "ui",
                "revision": rev,
                "verdict": "pass",
                "actor": "ui-bot",
                "session": "impl-01",
                "summary": "UI parity ok.",
                "findings": [],
                "artifacts": [ev],
            },
        )

        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "review-a",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "critic",
                    "session": "impl-01",
                    "summary": "Self review attempt.",
                    "findings": [],
                    "artifacts": [ev],
                },
            )

        (self.repo / "extra.py").write_text("X = 1\n", encoding="utf-8")
        code, status = self._run_cli("--checkpoint", "ui-slice", "check")
        self.assertEqual(code, 1)
        self.assertFalse(status["ready"])

        checkpoint.snapshot_checkpoint(paths)
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.snapshot_checkpoint(paths)

    def test_duplicate_reviewer_sessions_rejected(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "dup-rev")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_evidence("dup-rev", "ev.txt")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {"gate": "review-a", "revision": rev, "verdict": "pass", "actor": "r1", "session": "rev-same", "summary": "ok a", "findings": [], "artifacts": [ev]},
        )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {"gate": "review-b", "revision": rev, "verdict": "pass", "actor": "r2", "session": "rev-same", "summary": "ok b", "findings": [], "artifacts": [ev]},
            )

    def test_artifact_and_archived_report_edits_invalidate_gate(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "tamper-ev")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_evidence("tamper-ev", "run.log", "pass line 1\n")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        (paths.cp_dir / ev).write_text("edited after gate pass\n", encoding="utf-8")
        st = checkpoint.status_checkpoint(paths)
        self.assertTrue(any("behavior:" in err for err in st["errors"]))

    def test_downstream_gates_clear_when_upstream_replaced(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "clear-down")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_evidence("clear-down", "run.log")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {"gate": "review-a", "revision": rev, "verdict": "pass", "actor": "r1", "session": "rev-1", "summary": "ok a", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "rerun ok", "findings": [], "artifacts": [ev]},
        )
        st = checkpoint.status_checkpoint(paths)
        self.assertTrue(any("review-a:" in err for err in st["errors"]))

    def test_passing_verdict_rejects_nonempty_findings_and_invalid_authority(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "bad-pass")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_evidence("bad-pass", "run.log")
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": ["bug left open"], "artifacts": [ev]},
            )
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {"gate": "review-a", "revision": rev, "verdict": "pass", "actor": "ra", "session": "rev-a", "summary": "ok a", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {"gate": "review-b", "revision": rev, "verdict": "pass", "actor": "rb", "session": "rev-b", "summary": "ok b", "findings": [], "artifacts": [ev]},
        )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "approval",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "bot",
                    "session": "impl-01",
                    "authority": "self-approved",
                    "summary": "invalid authority",
                    "findings": [],
                    "artifacts": [ev],
                },
            )

    def test_tracked_deletion_and_executable_bit_change_revision(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "mode-del")
        plan = self._base_plan(ui=False)
        checkpoint.init_checkpoint(paths, plan)
        rev1 = checkpoint.snapshot_checkpoint(paths)["revision"]
        app_file = self.repo / "app.py"
        if os.name != "nt":
            app_file.chmod(0o755)
            rev2 = checkpoint.compute_workspace_digest(self.repo, plan)
            self.assertNotEqual(rev1, rev2)
        else:
            app_file.write_text("def add(a, b):\n    return int(a + b)\n", encoding="utf-8")
            rev2 = checkpoint.compute_workspace_digest(self.repo, plan)
            self.assertNotEqual(rev1, rev2)
        app_file.unlink()
        rev3 = checkpoint.compute_workspace_digest(self.repo, plan)
        self.assertNotEqual(rev2, rev3)

    def test_outside_or_empty_evidence_rejected(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "outside-ev")
        checkpoint.init_checkpoint(paths, self._base_plan(ui=False))
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        empty_rel = self._write_evidence("outside-ev", "empty.txt", "")
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": [empty_rel]},
            )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-01", "summary": "ok", "findings": [], "artifacts": ["../plan.json"]},
            )


if __name__ == "__main__":
    unittest.main()
