import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_DIR / "skills" / "deepseek-delegate" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import delegate  # noqa: E402


class DelegateUnitTests(unittest.TestCase):
    def test_ensure_isolated_config_creates_and_preserves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp) / "codex-deepseek"
            cfg, models = delegate.ensure_isolated_config(ds_home)
            self.assertTrue(cfg.is_file())
            self.assertTrue(models.is_file())

            cfg_text = cfg.read_text(encoding="utf-8")
            self.assertIn('model = "deepseek-flash"', cfg_text)
            self.assertIn('wire_api = "responses"', cfg_text)
            self.assertIn('base_url = "https://api.deepseek.com"', cfg_text)

            models_data = json.loads(models.read_text(encoding="utf-8"))
            self.assertEqual(models_data["models"][0]["slug"], "deepseek-flash")
            self.assertEqual(models_data["models"][0]["context_window"], 1048576)

            # Should never overwrite existing custom config
            cfg.write_text("# custom preserved\n", encoding="utf-8")
            delegate.ensure_isolated_config(ds_home)
            self.assertEqual(cfg.read_text(encoding="utf-8"), "# custom preserved\n")

    def test_build_command_new_and_resume(self) -> None:
        cmd_new = delegate.build_command(
            codex_bin="/usr/bin/codex",
            prompt="summarize",
            workdir="/tmp/proj",
            sandbox="read-only",
            effort="medium",
            images=["/tmp/shot.png"],
        )
        self.assertEqual(
            cmd_new,
            [
                "/usr/bin/codex",
                "--no-daemon",
                "exec",
                "--json",
                "--skip-git-repo-check",
                "-C",
                "/tmp/proj",
                "-s",
                "read-only",
                "-c",
                'approval_policy="never"',
                "-c",
                'model_reasoning_effort="medium"',
                "-i",
                "/tmp/shot.png",
                "summarize",
            ],
        )

        cmd_resume = delegate.build_command(
            codex_bin="/usr/bin/codex",
            prompt="continue",
            workdir="/tmp/proj",
            sandbox="workspace-write",
            effort="high",
            resume_thread_id="tid-abc",
        )
        self.assertEqual(
            cmd_resume,
            [
                "/usr/bin/codex",
                "--no-daemon",
                "exec",
                "resume",
                "tid-abc",
                "--json",
                "--skip-git-repo-check",
                "-c",
                'sandbox_mode="workspace-write"',
                "-c",
                'approval_policy="never"',
                "-c",
                'model_reasoning_effort="high"',
                "continue",
            ],
        )

    def test_end_to_end_with_mock_codex_and_missing_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ds_home = root / "isolated_home"
            workdir = root / "work"
            workdir.mkdir()
            out_file = root / "out" / "summary.md"

            fake_codex = root / "fake_codex.py"
            fake_codex.write_text(
                """#!/usr/bin/env python3
import json, os, sys
print(json.dumps({"type": "thread.started", "thread_id": "ds-thread-42"}))
print(json.dumps({"type": "item.completed", "item": {"id": "c1", "type": "command_execution", "command": "ls -la", "exit_code": 0, "status": "completed"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "f1", "type": "file_change", "changes": [{"path": "README.md", "kind": "update"}]}}))
print(json.dumps({"type": "item.completed", "item": {"id": "m1", "type": "agent_message", "text": f"OK home={os.environ.get('CODEX_HOME')} has_key={bool(os.environ.get('DEEPSEEK_API_KEY'))}"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}))
""",
                encoding="utf-8",
            )
            os.chmod(fake_codex, 0o755)

            base_env = {
                **os.environ,
                "DEEPSEEK_CODEX_HOME": str(ds_home),
                "CODEX_BIN": str(fake_codex),
            }
            base_env.pop("DEEPSEEK_API_KEY", None)

            # 1) Missing API key fails clearly
            missing = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "delegate.py"), "--workdir", str(workdir), "--json", "hello"],
                env=base_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("DeepSeek API key not found", missing.stdout)

            # 2) Write isolated key file and run --json + --out
            secret_value = "sk-secret-unit-test-9999"
            (ds_home / ".deepseek_api_key").write_text(secret_value + "\n", encoding="utf-8")

            ok_res = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "delegate.py"),
                    "--workdir",
                    str(workdir),
                    "--out",
                    str(out_file),
                    "--json",
                    "scan files",
                ],
                env=base_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            self.assertNotIn(secret_value, ok_res.stdout)
            self.assertNotIn(secret_value, ok_res.stderr)

            data = json.loads(ok_res.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["thread_id"], "ds-thread-42")
            self.assertIn(f"home={ds_home}", data["answer"])
            self.assertIn("has_key=True", data["answer"])
            self.assertEqual(len(data["commands"]), 1)
            self.assertEqual(data["file_changes"], [{"path": "README.md", "kind": "update"}])
            self.assertEqual(data["usage"], {"input_tokens": 10, "output_tokens": 5})
            self.assertTrue(out_file.is_file())
            self.assertIn("has_key=True", out_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
