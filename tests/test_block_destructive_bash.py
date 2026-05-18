from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = ROOT / "hooks" / "block_destructive_bash.py"

spec = importlib.util.spec_from_file_location("block_destructive_bash", HOOK_PATH)
assert spec and spec.loader
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class DangerousCommandTests(unittest.TestCase):
    def test_blocks_required_patterns(self) -> None:
        cases = {
            "rm -rf /tmp/example": "rm -rf",
            "sudo rm -fr /var/tmp/example": "rm -rf",
            "psql -c 'DROP TABLE users'": "DROP TABLE",
            "DROP TABLE users": "DROP TABLE",
            "mysql --execute='DROP TABLE users'": "DROP TABLE",
            "git push origin main --force": "force-pushing",
            "git push --force-with-lease origin main": "force-pushing",
            "git push -f origin main": "force-pushing",
            "mysql -e 'TRUNCATE sessions'": "TRUNCATE",
            "sqlite3 app.db 'DELETE FROM users'": "DELETE FROM without a WHERE",
            "DELETE FROM users": "DELETE FROM without a WHERE",
            "DELETE FROM users -- WHERE id = 1": "DELETE FROM without a WHERE",
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                reason = hook.dangerous_reason(command)
                self.assertIsNotNone(reason)
                self.assertIn(expected, reason)

    def test_allows_normal_commands(self) -> None:
        allowed = [
            "ls -la",
            "rm -r build",
            "git push origin main",
            "sqlite3 app.db 'DELETE FROM users WHERE id = 1'",
            "python -c \"print('DROP TABLE is only text')\"",
            "echo 'DELETE FROM users'",
            "echo rm -rf",
        ]
        for command in allowed:
            with self.subTest(command=command):
                self.assertIsNone(hook.dangerous_reason(command))

    def test_ignores_non_bash_tool(self) -> None:
        payload = {"tool_name": "Read", "tool_input": {"command": "rm -rf /"}}
        self.assertIsNone(hook.extract_command(payload))

    def test_hook_logs_and_blocks(self) -> None:
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": "rm -rf ./dist"},
            "cwd": "/workspace/example",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "blocked.log"
            env = os.environ.copy()
            env["BLOCKED_LOG_PATH"] = str(log_path)
            completed = subprocess.run(
                [sys.executable, str(HOOK_PATH)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                env=env,
                check=False,
            )

            self.assertEqual(completed.returncode, 2)
            self.assertIn("Blocked Bash command", completed.stderr)
            content = log_path.read_text(encoding="utf-8")
            self.assertIn("rm -rf ./dist", content)
            self.assertIn("/workspace/example", content)

    def test_install_updates_claude_settings_in_home(self) -> None:
        install_path = ROOT / "install.py"
        with tempfile.TemporaryDirectory() as temp_dir:
            env = os.environ.copy()
            env["USERPROFILE"] = temp_dir
            env["HOME"] = temp_dir
            completed = subprocess.run(
                [sys.executable, str(install_path)],
                text=True,
                capture_output=True,
                env=env,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            installed_hook = Path(temp_dir) / ".claude" / "hooks" / "block_destructive_bash.py"
            settings_path = Path(temp_dir) / ".claude" / "settings.json"
            self.assertTrue(installed_hook.exists())
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
            bash_hooks = settings["hooks"]["PreToolUse"][0]
            self.assertEqual(bash_hooks["matcher"], "Bash")
            self.assertEqual(bash_hooks["hooks"][0]["args"], [str(installed_hook)])


if __name__ == "__main__":
    unittest.main()
