from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "generate_changelog.py"

spec = importlib.util.spec_from_file_location("generate_changelog", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules["generate_changelog"] = module
spec.loader.exec_module(module)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


class GenerateChangelogTests(unittest.TestCase):
    def test_classifies_conventional_and_plain_commits(self) -> None:
        cases = {
            "feat: add command parser": "Added",
            "fix(cli): repair tag lookup": "Fixed",
            "refactor: simplify renderer": "Changed",
            "remove legacy shell script": "Removed",
            "document setup flow": "Changed",
        }
        for subject, expected in cases.items():
            with self.subTest(subject=subject):
                self.assertEqual(module.classify(subject), expected)

    def test_renders_keep_a_changelog_sections(self) -> None:
        commits = [
            module.Commit("abc1234", "feat: add parser"),
            module.Commit("def5678", "fix: repair output path"),
            module.Commit("aaa0000", "remove legacy option"),
        ]
        output = module.render_changelog("v1.0.0", commits, today=date(2026, 5, 21))

        self.assertIn("## Unreleased - 2026-05-21", output)
        self.assertIn("_Changes since `v1.0.0`._", output)
        self.assertIn("### Added\n\n- Add parser (abc1234)", output)
        self.assertIn("### Fixed\n\n- Repair output path (def5678)", output)
        self.assertIn("### Removed\n\n- Remove legacy option (aaa0000)", output)

    def test_reads_commits_since_last_tag_from_real_repo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = Path(temp_dir)
            git(repo, "init")
            git(repo, "config", "user.name", "Test User")
            git(repo, "config", "user.email", "test@example.com")
            (repo / "file.txt").write_text("base\n", encoding="utf-8")
            git(repo, "add", "file.txt")
            git(repo, "commit", "-m", "chore: initial release")
            git(repo, "tag", "v1.0.0")
            (repo / "file.txt").write_text("base\nfeature\n", encoding="utf-8")
            git(repo, "add", "file.txt")
            git(repo, "commit", "-m", "feat: add generated changelog")
            (repo / "file.txt").write_text("base\nfeature\nfix\n", encoding="utf-8")
            git(repo, "add", "file.txt")
            git(repo, "commit", "-m", "fix: repair changelog grouping")

            output_path = repo / "CHANGELOG.md"
            module.write_changelog(repo, output_path)
            output = output_path.read_text(encoding="utf-8")

            self.assertIn("_Changes since `v1.0.0`._", output)
            self.assertIn("- Add generated changelog", output)
            self.assertIn("- Repair changelog grouping", output)
            self.assertNotIn("Initial release", output)


if __name__ == "__main__":
    unittest.main()
