from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import install  # noqa: E402


class InstallerTests(unittest.TestCase):
    def test_dry_run_idempotency_dedup_and_collision_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "target"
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


if __name__ == "__main__":
    unittest.main()
