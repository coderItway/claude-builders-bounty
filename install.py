#!/usr/bin/env python3
"""Install the destructive Bash blocker into ~/.claude/hooks."""

from __future__ import annotations

import shutil
import stat
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "hooks" / "block_destructive_bash.py"
DESTINATION = Path.home() / ".claude" / "hooks" / "block_destructive_bash.py"
SETTINGS = Path.home() / ".claude" / "settings.json"


def hook_entry() -> dict[str, object]:
    return {
        "type": "command",
        "command": sys.executable,
        "args": [str(DESTINATION)],
    }


def load_settings() -> dict:
    if not SETTINGS.exists():
        return {}

    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Could not parse {SETTINGS}: {exc}") from exc


def install_hook_config() -> None:
    settings = load_settings()
    hooks = settings.setdefault("hooks", {})
    pre_tool_use = hooks.setdefault("PreToolUse", [])

    bash_matcher = None
    for matcher in pre_tool_use:
        if isinstance(matcher, dict) and matcher.get("matcher") == "Bash":
            bash_matcher = matcher
            break

    if bash_matcher is None:
        bash_matcher = {"matcher": "Bash", "hooks": []}
        pre_tool_use.append(bash_matcher)

    existing_entries = [
        hook
        for hook in bash_matcher.setdefault("hooks", [])
        if isinstance(hook, dict) and hook.get("args") == [str(DESTINATION)]
    ]
    if not existing_entries:
        bash_matcher["hooks"].append(hook_entry())

    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, DESTINATION)
    DESTINATION.chmod(DESTINATION.stat().st_mode | stat.S_IXUSR)
    install_hook_config()
    print(f"Installed {DESTINATION}")
    print(f"Updated {SETTINGS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
