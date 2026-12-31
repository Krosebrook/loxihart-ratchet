from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = REPO_ROOT / "plugins" / "loxihart-ratchet" / "skills" / "ratchet" / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import checkpoint  # noqa: E402
import pawl_mcp  # noqa: E402


class LoxihartOverhaulTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = (Path(self.tmp.name) / "overhaul-repo").resolve()
        self.repo.mkdir()
        self._py = f'"{Path(sys.executable).as_posix()}"'
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "ci@loxihart.com"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Loxihart CI"], cwd=self.repo, check=True)
        (self.repo / ".gitignore").write_text(".ratchet/\n__pycache__/\n", encoding="utf-8")
        (self.repo / "calc.py").write_text("def clamp(v, lo, hi):\n    return max(lo, min(hi, v))\n", encoding="utf-8")
        (self.repo / "test_calc.py").write_text(
            "import unittest\nfrom calc import clamp\n"
            "class T(unittest.TestCase):\n"
            "    def test_ok(self):\n"
            "        self.assertEqual(clamp(15, 0, 10), 10)\n"
            "if __name__ == '__main__':\n    unittest.main()\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=self.repo, check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _strict_plan(self) -> dict:
        return {
            "title": "Verify clamp bounds with strict 3-layer adversarial contract",
            "reference": "calc.py baseline spec",
            "acceptance": ["Values exceeding hi clamp to hi"],
            "ui": False,
            "ui_skip_reason": "Pure Python function.",
            "implementer_session": "impl-strict-01",
            "max_attempts": 3,
            "require_adversarial_layers": True,
        }

    def _write_ev(self, slug: str, filename: str, body: str = "evidence body\n") -> str:
        rel = f"evidence/{filename}"
        (self.repo / ".ratchet" / "checkpoints" / slug / rel).write_text(body, encoding="utf-8")
        return rel

    def test_starter_plan_enforces_adversarial_layers_by_default(self) -> None:
        starter_path = REPO_ROOT / "plugins" / "loxihart-ratchet" / "skills" / "ratchet" / "assets" / "plan.json"
        starter_plan = json.loads(starter_path.read_text(encoding="utf-8"))
        self.assertIs(starter_plan.get("require_adversarial_layers"), True)

    def test_windows_and_posix_command_tokenizer(self) -> None:
        win_tokens = checkpoint.split_command_args(
            r"C:\hostedtoolcache\windows\Python\3.13.9\x64\python.exe -B -m unittest test_calc.py",
            is_windows=True,
        )
        self.assertEqual(
            win_tokens,
            [r"C:\hostedtoolcache\windows\Python\3.13.9\x64\python.exe", "-B", "-m", "unittest", "test_calc.py"],
        )
        quoted_win = checkpoint.split_command_args(
            '"C:\\Program Files\\Python313\\python.exe" -c "import sys; sys.exit(0)"',
            is_windows=True,
        )
        self.assertEqual(quoted_win, [r"C:\Program Files\Python313\python.exe", "-c", "import sys; sys.exit(0)"])
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.split_command_args('python -c "unterminated', is_windows=True)

    def test_node_contract_rejects_unplanned_evidence(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "node-contract")
        plan = self._strict_plan()
        for bad_spec in (
            {"file": "case.mjs", "names": ["one", "one"]},
            {"file": ".", "names": ["one"]},
            {"file": "./case.mjs", "names": ["one"]},
            {"file": "tests//case.mjs", "names": ["one"]},
        ):
            plan["node_tests"] = bad_spec
            with self.assertRaises(checkpoint.PawlError):
                checkpoint.validate_plan_schema(plan)
        (self.repo / "runner.mjs").write_text("console.log(process.argv.slice(2).join(','));\n", encoding="utf-8")
        unguarded_paths = checkpoint.resolve_paths(str(self.repo), "node-unguarded")
        checkpoint.init_checkpoint(unguarded_paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(unguarded_paths)
        for bypass_cmd in (
            "node --test case.mjs",
            "node --test=true case.mjs",
            "node --no-warnings --test case.mjs",
            "node '--test' case.mjs",
            'node --no-warnings "--test" case.mjs',
            "node --import hook.mjs --test case.mjs",
            "node --snapshot-blob snap.blob --test case.mjs",
            "node --unhandled-rejections strict --test case.mjs",
            "node --experimental-policy policy.json --test case.mjs",
            "node --policy-integrity sha256-abc --test case.mjs",
            "node --experimental-specifier-resolution --test case.mjs",
            "node -p --test case.mjs",
            "node --test-name-pattern foo --test case.mjs",
            "node --test-reporter tap --test case.mjs",
            "/usr/bin/node --test case.mjs",
            "env node --test case.mjs",
            "env -i NODE_BIN=/usr/bin/node node --test case.mjs",
            "env -u node node --test case.mjs",
            "env --unset=node node --test case.mjs",
            "env -iu node node --test case.mjs",
            "env --block-signal node --test case.mjs",
            "env --default-signal node --test case.mjs",
            "env --ignore-signal node --test case.mjs",
            "env -S node --test case.mjs",
            "env --split-string=node --test case.mjs",
            "env -iS node --test case.mjs",
            "env -Snode --test case.mjs",
            "/usr/bin/time -f node node --test case.mjs",
            "timeout 60 node --test case.mjs",
            "timeout -k 5 60 env -u node node --test case.mjs",
            "sh -c 'node --test case.mjs'",
            "bash -c 'exec -a node node --test case.mjs'",
            'bash -lc "node --test case.mjs"',
        ):
            with self.assertRaisesRegex(checkpoint.PawlError, "node_tests", msg=bypass_cmd):
                checkpoint.run_executable_gate(unguarded_paths, "behavior", "runner", "impl", bypass_cmd)
        for shell_bypass in (
            "node --test case.mjs",
            "node --test=true case.mjs",
            "node --snapshot-blob snap.blob --test case.mjs",
            "node --unhandled-rejections strict --test case.mjs",
            "node --experimental-policy policy.json --test case.mjs",
            "node --policy-integrity sha256-abc --test case.mjs",
            "node --experimental-specifier-resolution --test case.mjs",
            "node -p --test case.mjs",
            "node --no-warnings 2>/dev/null --test case.mjs",
            "node --no-warnings 2> /dev/null --test case.mjs",
            "node --no-warnings >/dev/null 2>&1 --test case.mjs",
            "node --no-warnings &>/dev/null --test case.mjs",
            "node runner.mjs 2>$(node --test case.mjs)",
            "node${IFS}--test case.mjs",
            "node$IFS--test case.mjs",
            "n'o'de --'t'est case.mjs",
            "a=--test; node $a case.mjs",
            'OPT=--test; node "$OPT" case.mjs',
            'OPT=test; node "--$OPT" case.mjs',
            'VAL="x --test"; node --title=$VAL case.mjs',
            'VAL="x --test"; node --title $VAL case.mjs',
            "n=node; $n --test case.mjs",
            "env -u node node --test case.mjs",
            "env --block-signal node --test case.mjs",
            "env -S node --test case.mjs",
            "env --split-string=node --test case.mjs",
            "env -iS node --test case.mjs",
            "/usr/bin/time -f node node --test case.mjs",
            "node --test-name-pattern foo --test case.mjs",
            "sh -c 'node --test case.mjs'",
            "sh -c -- 'node --test case.mjs'",
            "bash -c 'exec -a node node --test case.mjs'",
            'CMD="node --test case.mjs"; sh -c "$CMD"',
        ):
            with self.assertRaisesRegex(checkpoint.PawlError, "node_tests", msg=shell_bypass):
                checkpoint.run_executable_gate(
                    unguarded_paths, "behavior", "runner", "impl", shell_bypass, use_shell=True
                )
        for allowed_cmd in (
            "node runner.mjs --test",
            "node runner.mjs node --test",
            'node -e "console.log(\' --test \')"',
            "node --test-reporter=tap runner.mjs",
            'node --title="behavior" runner.mjs',
        ):
            self.assertFalse(
                checkpoint._has_unguarded_node_test(
                    checkpoint.split_command_args(allowed_cmd), allowed_cmd, False
                ),
                msg=allowed_cmd,
            )
            self.assertFalse(checkpoint._has_unguarded_node_test(allowed_cmd, allowed_cmd, True), msg=allowed_cmd)
            if shutil.which("node"):
                res = checkpoint.run_executable_gate(unguarded_paths, "behavior", "runner", "impl", allowed_cmd)
                self.assertEqual(res["verdict"], "pass", msg=allowed_cmd)
        for separate_val_test_tok in (
            "node --title --test runner.mjs",
            "node --test-name-pattern --test runner.mjs",
        ):
            self.assertFalse(
                checkpoint._has_unguarded_node_test(
                    checkpoint.split_command_args(separate_val_test_tok), separate_val_test_tok, False
                ),
                msg=separate_val_test_tok,
            )
            self.assertFalse(
                checkpoint._has_unguarded_node_test(separate_val_test_tok, separate_val_test_tok, True),
                msg=separate_val_test_tok,
            )
        allowed_posix_shell = (
            'TITLE=behavior; node --title="$TITLE" runner.mjs',
            'TITLE="my --test title"; node --title="$TITLE" runner.mjs',
            'TITLE=behavior; node "--title=$TITLE" runner.mjs',
            'TITLE=behavior; node --title "$TITLE" runner.mjs',
            'MSG=ok; node -e "console.log(\'$MSG\')"',
            "env -u node node runner.mjs --test",
            'env -S "node runner.mjs" --test',
            "node runner.mjs 2>/dev/null --test",
            "sh -c 'TITLE=behavior; node --title=\"$TITLE\" runner.mjs'",
        )
        for shell_cmd in allowed_posix_shell:
            self.assertFalse(checkpoint._has_unguarded_node_test(shell_cmd, shell_cmd, True), msg=shell_cmd)
        if shutil.which("node"):
            for allowed_shell in ("node runner.mjs --test", 'node -e "console.log(\' --test \')"'):
                res = checkpoint.run_executable_gate(
                    unguarded_paths, "behavior", "runner", "impl", allowed_shell, use_shell=True
                )
                self.assertEqual(res["verdict"], "pass", msg=allowed_shell)
            if os.name != "nt":
                for shell_cmd in allowed_posix_shell:
                    res = checkpoint.run_executable_gate(
                        unguarded_paths, "behavior", "runner", "impl", shell_cmd, use_shell=True
                    )
                    self.assertEqual(res["verdict"], "pass", msg=shell_cmd)
        if os.name != "nt":
            nested_dir = self.repo / "nested_tests"
            nested_dir.mkdir()
            real_case = nested_dir / "real_case.mjs"
            real_case.write_text(
                "import test from 'node:test';test('one',t=>{t.plan(1);t.assert.strictEqual(1,1)});\n",
                encoding="utf-8",
            )
            os.symlink("real_case.mjs", nested_dir / "linked_case.mjs")
            os.symlink(nested_dir, self.repo / "linked_dir", target_is_directory=True)
            for idx, sym_rel in enumerate(("nested_tests/linked_case.mjs", "linked_dir/real_case.mjs")):
                sym_plan = self._strict_plan()
                sym_plan["node_tests"] = {"file": sym_rel, "names": ["one"]}
                sym_paths = checkpoint.resolve_paths(str(self.repo), f"node-symlink-{idx}")
                checkpoint.init_checkpoint(sym_paths, sym_plan)
                checkpoint.snapshot_checkpoint(sym_paths)
                with self.assertRaisesRegex(checkpoint.PawlError, "symlinked", msg=sym_rel):
                    checkpoint.run_executable_gate(
                        sym_paths, "behavior", "runner", "impl", f"node --test {sym_rel}"
                    )
            (self.repo / "linked_dir").unlink()
            shutil.rmtree(nested_dir)
        plan["node_tests"] = {"file": "case.mjs", "names": ["one"]}
        checkpoint.init_checkpoint(paths, plan)
        checkpoint.snapshot_checkpoint(paths)
        for command in ("node --test other.mjs", "echo ok"):
            with self.assertRaisesRegex(checkpoint.PawlError, "node_tests"):
                checkpoint.run_executable_gate(paths, "behavior", "runner", "impl", command)
        with self.assertRaisesRegex(checkpoint.PawlError, "node_tests"):
            checkpoint.record_gate_report(paths, {"gate": "behavior", "verdict": "pass"})

    @unittest.skipUnless(shutil.which("node"), "Node required for node:test")
    def test_node_behavior_evidence(self) -> None:
        major = int(subprocess.check_output(["node", "-p", "process.versions.node.split('.')[0]"]))
        if major < 24:
            self.skipTest("Node 24+ required")
        (self.repo / "imported_helper.mjs").write_text(
            "import test from 'node:test';test('one',t=>{t.plan(1);t.assert.strictEqual([1].length,1)});\n",
            encoding="utf-8",
        )
        for label, body, verdict in [
            ("empty", "", "fail"),
            ("skip", "test.skip('one',()=>{});", "fail"),
            ("noop", "test('one',()=>{});", "fail"),
            ("caught", "test('one',t=>{try{t.assert.ok(false)}catch{}});", "fail"),
            ("async", "test('one',async t=>{await t.assert.rejects(Promise.reject(Error()))});", "pass"),
            ("destructured", "test('one',t=>{t.plan(1);const {strictEqual}=t.assert;strictEqual([1].length,1)});", "pass"),
            ("floating", "test('one',t=>{t.assert.rejects(new Promise(()=>{}))});", "fail"),
            ("imported", "import './imported_helper.mjs';", "fail"),
            ("wrong", "test('other',()=>{});", "fail"),
            ("mixed", "test('one',()=>{});test.skip('two',()=>{});", "fail"),
            ("failed", "test('one',t=>t.assert.ok(false));", "fail"),
            ("trivial", "test('one',t=>{t.plan(1);t.assert.ok(true)});", "fail"),
            ("pass", "test('one',t=>{t.plan(1);t.assert.strictEqual([1].length,1)});", "pass"),
        ]:
            with self.subTest(label=label):
                (self.repo / "case.mjs").write_text("import test from 'node:test';" + body, encoding="utf-8")
                paths = checkpoint.resolve_paths(str(self.repo), "node-" + label)
                plan = self._strict_plan()
                names = ["one", "two"] if label == "mixed" else ["one"]
                plan["node_tests"] = {"file": "case.mjs", "names": names}
                checkpoint.init_checkpoint(paths, plan)
                checkpoint.snapshot_checkpoint(paths)
                res = checkpoint.run_executable_gate(paths, "behavior", "runner", "impl", "node --test case.mjs")
                self.assertEqual(res["verdict"], verdict)
                log = (paths.cp_dir / res["artifacts"][0]).read_text(encoding="utf-8")
                if label == "trivial":
                    self.assertIn("TRUTHINESS_ONLY", log)
                if label == "imported":
                    self.assertIn("UNSUPPORTED_EVENT", log)
                self.assertIn('"coverage":"' + ("MATCH" if verdict == "pass" else "BLOCK") + '"', log)

    def test_executable_run_gate_passes(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-pass")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(paths)
        res = checkpoint.run_executable_gate(
            paths,
            gate_name="behavior",
            actor="runner",
            session="impl-strict-01",
            command_str=f"{self._py} -B -m unittest test_calc.py",
            check_slop=True,
        )
        self.assertEqual(res["verdict"], "pass")
        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(len(res["artifacts"]), 2)

    def test_executable_run_gate_missing_command_records_blocked(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-missing")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(paths)
        res = checkpoint.run_executable_gate(
            paths,
            gate_name="behavior",
            actor="runner",
            session="impl-strict-01",
            command_str="nonexistent_ratchet_binary_xyz --version",
        )
        self.assertEqual(res["verdict"], "blocked")
        self.assertEqual(res["exit_code"], 127)

    def test_executable_run_gate_blocks_secrets_in_nested_untracked_dirs_and_slop(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-hygiene")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        (self.repo / "NOTES.md").write_text("Bad prose \u2014 in markdown\n", encoding="utf-8")
        nested_dir = self.repo / "new_untracked_dir"
        nested_dir.mkdir()
        (nested_dir / "key.txt").write_text("leaked AKIA1234567890ABCDEF\n", encoding="utf-8")
        checkpoint.snapshot_checkpoint(paths)
        bad = checkpoint.run_executable_gate(
            paths,
            gate_name="behavior",
            actor="runner",
            session="impl-strict-01",
            command_str=f"{self._py} -B -m unittest test_calc.py",
            check_slop=True,
        )
        self.assertEqual(bad["verdict"], "fail")
        self.assertTrue(any("secret-hygiene" in f and "new_untracked_dir/key.txt" in f for f in bad["findings"]))
        self.assertTrue(any("prose-hygiene" in f for f in bad["findings"]))

    def test_executable_run_gate_nonzero_exit_records_fail(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-fail")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(paths)
        res = checkpoint.run_executable_gate(
            paths,
            gate_name="behavior",
            actor="runner",
            session="impl-strict-01",
            command_str=f"{self._py} -c 'import sys; sys.exit(3)'",
        )
        self.assertEqual(res["verdict"], "fail")
        self.assertEqual(res["exit_code"], 3)

    def test_executable_run_gate_rejects_mutating_command(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-mutate")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(paths)
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.run_executable_gate(
                paths,
                gate_name="behavior",
                actor="runner",
                session="impl-strict-01",
                command_str=f"{self._py} -c \"open('dirty.txt','w').write('mutated')\"",
            )

    def test_executable_run_gate_timeout_kills_descendant_workers(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "exec-timeout")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        checkpoint.snapshot_checkpoint(paths)
        spawner_script = Path(self.tmp.name) / "spawn_worker.py"
        spawner_script.write_text(
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', \"import time; time.sleep(1.8); open('late_worker.txt','w').write('x')\"])\n"
            "time.sleep(5)\n",
            encoding="utf-8",
        )
        res = checkpoint.run_executable_gate(
            paths,
            gate_name="behavior",
            actor="runner",
            session="impl-strict-01",
            command_str=f'{self._py} "{spawner_script.as_posix()}"',
            timeout_sec=1,
        )
        self.assertEqual(res["verdict"], "fail")
        self.assertEqual(res["exit_code"], 124)
        time.sleep(1.2)
        self.assertFalse((self.repo / "late_worker.txt").exists())

    def test_adversarial_rejects_missing_payload_and_unlabeled_claims(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "adv-missing")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_ev("adv-missing", "b.log")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-strict-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {"gate": "review-a", "revision": rev, "verdict": "pass", "actor": "c", "session": "rev-1", "summary": "ok", "findings": [], "artifacts": [ev]},
            )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "review-a",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "c",
                    "session": "rev-1",
                    "summary": "ok",
                    "findings": [],
                    "artifacts": [ev],
                    "adversarial": {
                        "claims": ["No tag here"],
                        "counterexamples": ["Concrete failure threshold above 10k items."],
                        "contradictions": ["! None found after checking calc.py."],
                    },
                },
            )

    def test_adversarial_streak_challenge_and_rubber_stamp_guards(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "adv-streak")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_ev("adv-streak", "b.log")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "a", "session": "impl-strict-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "review-a",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "c",
                    "session": "rev-1",
                    "summary": "Checked bounds.",
                    "findings": [],
                    "artifacts": [ev],
                    "adversarial": {
                        "claims": ["[SOURCED] test_calc.py passes clamp ceiling check."],
                        "counterexamples": ["NaN inputs bypass min/max numerical ordering expectations."],
                        "contradictions": ["! None found after checking calc.py."],
                        "agreement_streak": 3,
                    },
                },
            )

        adv_a = {
            "claims": ["[SOURCED] test_calc.py passes clamp ceiling check."],
            "counterexamples": ["NaN inputs bypass min/max numerical ordering expectations."],
            "contradictions": ["! None found after checking calc.py."],
            "agreement_streak": 3,
            "streak_challenge": "Passing lo > hi silently returns lo instead of raising ValueError.",
        }
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "review-a",
                "revision": rev,
                "verdict": "pass",
                "actor": "critic-a",
                "session": "rev-a-01",
                "summary": "Critic A verified ceiling behavior.",
                "findings": [],
                "artifacts": [ev],
                "adversarial": adv_a,
            },
        )

        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "review-b",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "critic-b",
                    "session": "rev-b-02",
                    "summary": "critic a verified ceiling behavior.",
                    "findings": [],
                    "artifacts": [ev],
                    "adversarial": {
                        "claims": ["[GENERATED] Distinct claim from B."],
                        "counterexamples": ["Float infinity clamps cleanly to finite hi."],
                        "contradictions": ["! None found after checking callers."],
                    },
                },
            )

        with self.assertRaises(checkpoint.PawlError):
            checkpoint.record_gate_report(
                paths,
                {
                    "gate": "review-b",
                    "revision": rev,
                    "verdict": "pass",
                    "actor": "critic-b",
                    "session": "rev-b-02",
                    "summary": "Distinct summary from Critic B.",
                    "findings": [],
                    "artifacts": [ev],
                    "adversarial": adv_a,
                },
            )

    def test_commit_bound_attestation_and_forged_receipt_rejection(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "attest-flow")
        plan = self._strict_plan()
        checkpoint.init_checkpoint(paths, plan)
        (self.repo / "calc.py").write_text(
            "def clamp(v, lo, hi):\n    assert lo <= hi\n    return max(lo, min(hi, v))\n",
            encoding="utf-8",
        )
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_ev("attest-flow", "proof.txt", "verified\n")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "runner", "session": "impl-strict-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "review-a",
                "revision": rev,
                "verdict": "pass",
                "actor": "ca",
                "session": "ra",
                "summary": "Review A ok.",
                "findings": [],
                "artifacts": [ev],
                "adversarial": {
                    "claims": ["[SOURCED] test_calc.py passed."],
                    "counterexamples": ["NaN inputs bypass numeric ordering checks."],
                    "contradictions": ["! None found after checking calc.py."],
                },
            },
        )
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "review-b",
                "revision": rev,
                "verdict": "pass",
                "actor": "cb",
                "session": "rb",
                "summary": "Review B ok.",
                "findings": [],
                "artifacts": [ev],
                "adversarial": {
                    "claims": ["[GENERATED] Return type matches input numeric type."],
                    "counterexamples": ["Mixed Decimal and float arguments raise TypeError."],
                    "contradictions": ["! None found after checking imports."],
                },
            },
        )
        checkpoint.record_gate_report(
            paths,
            {
                "gate": "approval",
                "revision": rev,
                "verdict": "pass",
                "actor": "delegated-agent",
                "session": "impl-strict-01",
                "authority": "explicit-delegation",
                "summary": "Delegated for checkpoint 1.",
                "findings": [],
                "artifacts": [ev],
            },
        )
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.attest_checkpoint(paths)

        checkpoint.close_checkpoint(paths)

        with self.assertRaises(checkpoint.PawlError):
            checkpoint.attest_checkpoint(paths)

        subprocess.run(["git", "add", "calc.py"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "feat: verified clamp assert"], cwd=self.repo, check=True)

        att = checkpoint.attest_checkpoint(paths)
        self.assertTrue(att["git_note"])
        r_path = Path(att["receipt_path"])
        verified = checkpoint.verify_receipt_file(self.repo, r_path, require_git_note=True)
        self.assertTrue(verified["valid"])

        (self.repo / "calc.py").write_text("def clamp(v, lo, hi):\n    return 0\n", encoding="utf-8")
        subprocess.run(["git", "add", "calc.py"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "sneaky untested commit"], cwd=self.repo, check=True)
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.attest_checkpoint(paths)

        head_sha = checkpoint.current_head_commit(self.repo)
        forged_payload = {
            "schema": 2,
            "checkpoint": "forged-slice",
            "title": plan["title"],
            "plan": plan,
            "revision": checkpoint.compute_commit_digest(self.repo, head_sha, plan),
            "attempts": 1,
            "chain_length": 7,
            "chain_tip_sha256": "a" * 64,
            "gates_passed": ["behavior", "review-a", "review-b", "approval"],
            "attested_commit": head_sha,
            "attested_at": "2026-12-10T00:00:00+00:00",
        }
        forged_payload["receipt_sha256"] = checkpoint.sha256_json(forged_payload)
        forged_path = self.repo / ".ratchet" / "receipts" / "forged-slice.json"
        forged_path.write_text(json.dumps(forged_payload), encoding="utf-8")
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.verify_receipt_file(self.repo, forged_path)

        shutil.rmtree(paths.cp_dir)
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.verify_receipt_file(self.repo, r_path)

    def test_plan_modification_and_archived_report_edit_invalidate_checkpoint(self) -> None:
        paths = checkpoint.resolve_paths(str(self.repo), "plan-edit")
        checkpoint.init_checkpoint(paths, self._strict_plan())
        rev = checkpoint.snapshot_checkpoint(paths)["revision"]
        ev = self._write_ev("plan-edit", "proof.txt")
        checkpoint.record_gate_report(
            paths,
            {"gate": "behavior", "revision": rev, "verdict": "pass", "actor": "r", "session": "impl-strict-01", "summary": "ok", "findings": [], "artifacts": [ev]},
        )
        state = json.loads((paths.cp_dir / "state.json").read_text(encoding="utf-8"))
        rep_file = paths.cp_dir / state["gates"]["behavior"]["report"]
        rep_obj = json.loads(rep_file.read_text(encoding="utf-8"))
        rep_obj["summary"] = "altered after archive"
        rep_file.write_text(json.dumps(rep_obj), encoding="utf-8")
        st = checkpoint.status_checkpoint(paths)
        self.assertTrue(any("behavior:" in e for e in st["errors"]))

        plan_file = paths.cp_dir / "plan.json"
        plan_obj = json.loads(plan_file.read_text(encoding="utf-8"))
        plan_obj["title"] = "Expanded scope secretly"
        plan_file.write_text(json.dumps(plan_obj), encoding="utf-8")
        st2 = checkpoint.status_checkpoint(paths)
        self.assertTrue(any("drifted" in e for e in st2["errors"]))

    def test_symlink_fingerprinting_and_slug_validation(self) -> None:
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.resolve_paths(str(self.repo), "../escape")
        with self.assertRaises(checkpoint.PawlError):
            checkpoint.resolve_paths(str(self.repo), "Bad_Uppercase")

        link_path = self.repo / "calc_link.py"
        try:
            os.symlink("calc.py", link_path)
        except OSError:
            if os.name == "nt":
                return
            raise
        digest1 = checkpoint.compute_workspace_digest(self.repo, self._strict_plan())
        link_path.unlink()
        os.symlink("test_calc.py", link_path)
        digest2 = checkpoint.compute_workspace_digest(self.repo, self._strict_plan())
        self.assertNotEqual(digest1, digest2)

    def test_cli_exit_codes_for_init_check_run_gate_and_verify_receipt(self) -> None:
        cp_cli = SCRIPT_DIR / "checkpoint.py"
        plan_file = Path(self.tmp.name) / "cli-plan.json"
        plan_file.write_text(json.dumps(self._strict_plan()), encoding="utf-8")

        p_init = subprocess.run(
            [sys.executable, "-B", str(cp_cli), "--project", str(self.repo), "--checkpoint", "cli-run", "init", "--plan", str(plan_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(p_init.returncode, 0)

        p_chk_fail = subprocess.run(
            [sys.executable, "-B", str(cp_cli), "--project", str(self.repo), "--checkpoint", "cli-run", "check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(p_chk_fail.returncode, 1)

        p_bad = subprocess.run(
            [sys.executable, "-B", str(cp_cli), "--project", str(self.repo), "--checkpoint", "BAD SLUG", "status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(p_bad.returncode, 2)

    def test_mcp_stdio_newline_transport_full_lifecycle(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "pawl_init",
                    "arguments": {"project": str(self.repo), "checkpoint": "mcp-e2e", "plan": self._strict_plan()},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "pawl_snapshot", "arguments": {"project": str(self.repo), "checkpoint": "mcp-e2e"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "pawl_run_gate",
                    "arguments": {
                        "project": str(self.repo),
                        "checkpoint": "mcp-e2e",
                        "actor": "mcp-bot",
                        "session": "impl-strict-01",
                        "command": f"{self._py} -B -m unittest test_calc.py",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "pawl_status", "arguments": {"project": str(self.repo), "checkpoint": "mcp-e2e"}},
            },
        ]
        raw_in = "\n".join(json.dumps(r) for r in requests).encode("utf-8") + b"\n"
        in_buf = io.BufferedReader(io.BytesIO(raw_in))
        out_raw = io.BytesIO()
        out_buf = io.BufferedWriter(out_raw)
        pawl_mcp.serve_stdio(in_buf, out_buf)
        responses = [json.loads(line) for line in out_raw.getvalue().decode("utf-8").splitlines() if line.strip()]
        self.assertEqual(len(responses), 6)
        self.assertEqual(
            sorted(t["name"] for t in responses[1]["result"]["tools"]),
            sorted([
                "pawl_init", "pawl_snapshot", "pawl_run_gate", "pawl_record",
                "pawl_status", "pawl_close", "pawl_attest",
                "pawl_optimize_init", "pawl_optimize_step", "pawl_optimize_handoff",
            ]),
        )
        self.assertFalse(responses[4]["result"]["isError"])

    def test_mcp_server_runs_without_ratchet_optimize_installed(self) -> None:
        # A host may install the ratchet skill on its own; the Pawl Ledger tools must still load.
        solo = Path(self.tmp.name) / "solo-skills" / "ratchet"
        shutil.copytree(SCRIPT_DIR.parent, solo, ignore=shutil.ignore_patterns("__pycache__"))
        # An unrelated optimize.py on the import path must not be mistaken for ratchet-optimize.
        (solo / "scripts" / "optimize.py").write_text("raise SystemExit('decoy optimize imported')\n", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-B", str(solo / "scripts" / "pawl_mcp.py"), "--self-test"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("(7 tools)", proc.stdout)

    def test_mcp_server_ignores_decoy_checkpoint_in_ratchet_optimize(self) -> None:
        # A checkpoint.py beside optimize.py must not replace ratchet's own checkpoint module.
        skills = Path(self.tmp.name) / "decoy-skills"
        shutil.copytree(SCRIPT_DIR.parent, skills / "ratchet", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(
            SCRIPT_DIR.parent.parent / "ratchet-optimize",
            skills / "ratchet-optimize",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        (skills / "ratchet-optimize" / "scripts" / "checkpoint.py").write_text(
            "raise SystemExit('decoy checkpoint imported')\n", encoding="utf-8"
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(skills / "ratchet" / "scripts" / "pawl_mcp.py"), "--self-test"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("(10 tools)", proc.stdout)

    def test_mcp_server_keeps_its_checkpoint_when_embedded_behind_a_decoy_path(self) -> None:
        # Imported into a process whose sys.path already holds a decoy dir ahead of ratchet's own folder.
        decoy = Path(self.tmp.name) / "decoy-path"
        decoy.mkdir()
        (decoy / "checkpoint.py").write_text("raise SystemExit('decoy checkpoint imported')\n", encoding="utf-8")
        code = (
            "import sys\n"
            f"sys.path[:0] = [{str(decoy)!r}, {str(SCRIPT_DIR)!r}]\n"
            "import pawl_mcp, checkpoint\n"
            "print(checkpoint.__file__)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertEqual(Path(proc.stdout.strip()).resolve().parent, SCRIPT_DIR.resolve())

    def test_mcp_content_length_framing_batch_and_error_codes(self) -> None:
        ping_bytes = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}).encode("utf-8")
        framed = f"Content-Length: {len(ping_bytes)}\r\n\r\n".encode("ascii") + ping_bytes
        f_in = io.BufferedReader(io.BytesIO(framed))
        f_out_raw = io.BytesIO()
        f_out_buf = io.BufferedWriter(f_out_raw)
        pawl_mcp.serve_stdio(f_in, f_out_buf)
        wire = f_out_raw.getvalue()
        self.assertTrue(wire.startswith(b"Content-Length:"))
        _, body = wire.split(b"\r\n\r\n", 1)
        self.assertEqual(json.loads(body.decode("utf-8"))["id"], 99)

        batch_res = pawl_mcp.handle_rpc_message(
            [{"jsonrpc": "2.0", "id": 10, "method": "ping"}, {"jsonrpc": "1.0", "id": 11, "method": "ping"}]
        )
        self.assertIsInstance(batch_res, list)
        self.assertEqual(len(batch_res), 2)
        self.assertEqual(batch_res[1]["error"]["code"], -32600)

        unk = pawl_mcp.handle_rpc_message({"jsonrpc": "2.0", "id": 7, "method": "unknown/method"})
        self.assertEqual(unk["error"]["code"], -32601)

        bad_tool = pawl_mcp.handle_rpc_message(
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {"project": str(self.repo), "checkpoint": "x"}}}
        )
        self.assertTrue(bad_tool["result"]["isError"])

        bad_in = io.BufferedReader(io.BytesIO(b"Content-Length: invalid\r\n\r\n{not-valid-json\n"))
        bad_out_raw = io.BytesIO()
        bad_out_buf = io.BufferedWriter(bad_out_raw)
        pawl_mcp.serve_stdio(bad_in, bad_out_buf)
        self.assertIn(b"-32700", bad_out_raw.getvalue())

    def test_repository_validator_ignores_binary_ratchet_artifacts(self) -> None:
        local_ratchet_dir = REPO_ROOT / ".ratchet" / "checkpoints" / "local-ui" / "evidence"
        local_ratchet_dir.mkdir(parents=True, exist_ok=True)
        png_stub = local_ratchet_dir / "shot.png"
        png_stub.write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\xfd")
        try:
            val_script = REPO_ROOT / "scripts" / "validate.py"
            proc = subprocess.run(
                [sys.executable, "-B", str(val_script)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        finally:
            shutil.rmtree(REPO_ROOT / ".ratchet", ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
