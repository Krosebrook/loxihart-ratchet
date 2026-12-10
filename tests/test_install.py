from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import install  # noqa: E402


class InstallerTests(unittest.TestCase):
    def test_dry_run_idempotency_dedup_and_collision_guard(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            project = (Path(tmp) / "target").resolve()
            project.mkdir()
            (project / ".claude").mkdir()
            (project / ".claude" / "settings.json").write_text('{"theme":"dark"}\n', encoding="utf-8")

            dry_logs = install.install_skills(project, ["claude", "codex", "kimi"], dry_run=True)
            self.assertTrue(all(line.startswith("would-install:") for line in dry_logs))
            self.assertFalse((project / ".claude" / "skills").exists())

            live_logs = install.install_skills(project, ["all"], dry_run=False)
            self.assertTrue(any("installed:" in line for line in live_logs))
            self.assertTrue((project / ".claude" / "settings.json").is_file())
            self.assertTrue(
                (project / ".gemini" / "skills" / "ratchet" / "scripts" / "checkpoint.py").is_file()
            )

            repeat_logs = install.install_skills(project, ["claude", "gemini"], dry_run=False)
            self.assertTrue(all(line.startswith("up-to-date:") for line in repeat_logs))

            tampered = project / ".claude" / "skills" / "ratchet-plan" / "SKILL.md"
            tampered.write_text("modified locally\n", encoding="utf-8")
            with self.assertRaises(install.InstallError):
                install.install_skills(project, ["claude"], dry_run=False, force=False)

            forced_logs = install.install_skills(project, ["claude"], dry_run=False, force=True)
            self.assertTrue(any("installed:" in line for line in forced_logs))

    def test_symlink_escape_outside_project_rejected(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            project = base / "project"
            outside = base / "outside-victim"
            project.mkdir()
            (outside / "skills" / "ratchet").mkdir(parents=True)
            victim_marker = outside / "skills" / "ratchet" / "keep.txt"
            victim_marker.write_text("must survive\n", encoding="utf-8")

            try:
                os.symlink(outside, project / ".claude", target_is_directory=True)
            except OSError:
                if os.name == "nt":
                    return
                raise

            with self.assertRaises(install.InstallError):
                install.install_skills(project, ["claude"], dry_run=False, force=True)
            self.assertTrue(victim_marker.is_file())


if __name__ == "__main__":
    unittest.main()
