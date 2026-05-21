#!/usr/bin/env python3
"""Generate a structured CHANGELOG.md from commits since the last git tag."""

from __future__ import annotations

import argparse
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path


CATEGORIES = ("Added", "Fixed", "Changed", "Removed")


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str


def run_git(args: list[str], repo: Path) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(completed.stderr.strip() or f"git {' '.join(args)} failed")
    return completed.stdout.strip()


def last_tag(repo: Path) -> str | None:
    try:
        return run_git(["describe", "--tags", "--abbrev=0"], repo)
    except SystemExit:
        return None


def commits_since_last_tag(repo: Path) -> tuple[str | None, list[Commit]]:
    tag = last_tag(repo)
    revision_range = f"{tag}..HEAD" if tag else "HEAD"
    output = run_git(["log", "--no-merges", "--format=%H%x1f%s", revision_range], repo)
    commits: list[Commit] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        sha, subject = line.split("\x1f", 1)
        commits.append(Commit(sha=sha[:7], subject=subject.strip()))
    return tag, commits


def classify(subject: str) -> str:
    lowered = subject.lower()
    commit_type = lowered.split(":", 1)[0].split("(", 1)[0].strip()

    if commit_type in {"feat", "feature", "add"}:
        return "Added"
    if commit_type in {"fix", "bugfix", "hotfix"}:
        return "Fixed"
    if commit_type in {"remove", "removed", "delete", "deleted", "deprecate"}:
        return "Removed"
    if commit_type in {"refactor", "perf", "style", "docs", "test", "build", "ci", "chore"}:
        return "Changed"

    if re.search(r"\b(add|added|new|introduce|create)\b", lowered):
        return "Added"
    if re.search(r"\b(fix|fixed|bug|repair|resolve|patch)\b", lowered):
        return "Fixed"
    if re.search(r"\b(remove|removed|delete|deleted|drop|deprecated?)\b", lowered):
        return "Removed"
    return "Changed"


def humanize_subject(subject: str) -> str:
    cleaned = re.sub(r"^[a-zA-Z]+(?:\([^)]+\))?!?:\s*", "", subject).strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else subject


def render_changelog(tag: str | None, commits: list[Commit], today: date | None = None) -> str:
    today = today or date.today()
    grouped = {category: [] for category in CATEGORIES}
    for commit in commits:
        grouped[classify(commit.subject)].append(commit)

    lines = [
        "# Changelog",
        "",
        "All notable changes are generated from git history since the last tag.",
        "",
        f"## Unreleased - {today.isoformat()}",
        "",
    ]

    if tag:
        lines.extend([f"_Changes since `{tag}`._", ""])
    else:
        lines.extend(["_No git tags found; using the full commit history._", ""])

    wrote_item = False
    for category in CATEGORIES:
        lines.extend([f"### {category}", ""])
        entries = grouped[category]
        if entries:
            wrote_item = True
            for commit in entries:
                lines.append(f"- {humanize_subject(commit.subject)} ({commit.sha})")
        else:
            lines.append("- None")
        lines.append("")

    if not wrote_item:
        lines.append("_No commits found for this range._")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def write_changelog(repo: Path, output: Path) -> str:
    tag, commits = commits_since_last_tag(repo)
    changelog = render_changelog(tag, commits)
    output.write_text(changelog, encoding="utf-8")
    return changelog


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Path to the git repository to inspect")
    parser.add_argument("--output", default="CHANGELOG.md", help="Path to write the changelog")
    parser.add_argument("--print", action="store_true", help="Print the generated changelog")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo = Path(args.repo).resolve()
    output = Path(args.output)
    if not output.is_absolute():
        output = repo / output
    output = output.resolve()
    changelog = write_changelog(repo, output)
    if args.print:
        print(changelog, end="")
    else:
        print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
