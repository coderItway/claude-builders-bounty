#!/usr/bin/env python3
"""Claude Code PreToolUse hook that blocks destructive Bash commands."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_LOG_PATH = Path.home() / ".claude" / "hooks" / "blocked.log"
SQL_CLIENTS = {
    "clickhouse-client",
    "duckdb",
    "mariadb",
    "mysql",
    "psql",
    "snowql",
    "sqlite3",
    "sqlcmd",
}


def strip_sql_comments_and_strings(command: str) -> str:
    """Remove SQL strings/comments so keyword checks are less noisy."""
    result: list[str] = []
    i = 0
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False

    while i < len(command):
        ch = command[i]
        nxt = command[i + 1] if i + 1 < len(command) else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                result.append(ch)
            else:
                result.append(" ")
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                result.extend("  ")
                i += 2
            else:
                result.append(" ")
                i += 1
            continue

        if in_single:
            if ch == "'" and nxt == "'":
                result.extend("  ")
                i += 2
                continue
            if ch == "'":
                in_single = False
            result.append(" ")
            i += 1
            continue

        if in_double:
            if ch == '"':
                in_double = False
            result.append(" ")
            i += 1
            continue

        if ch == "-" and nxt == "-":
            in_line_comment = True
            result.extend("  ")
            i += 2
            continue

        if ch == "/" and nxt == "*":
            in_block_comment = True
            result.extend("  ")
            i += 2
            continue

        if ch == "'":
            in_single = True
            result.append(" ")
            i += 1
            continue

        if ch == '"':
            in_double = True
            result.append(" ")
            i += 1
            continue

        result.append(ch)
        i += 1

    return "".join(result)


def split_sql_statements(command: str) -> list[str]:
    sanitized = strip_sql_comments_and_strings(command)
    return [statement.strip() for statement in sanitized.split(";") if statement.strip()]


def has_delete_without_where(command: str, *, sanitize: bool = True) -> bool:
    statements = split_sql_statements(command) if sanitize else command.split(";")
    for statement in statements:
        if re.search(r"\bdelete\s+from\b", statement, re.IGNORECASE | re.DOTALL):
            if not re.search(r"\bwhere\b", statement, re.IGNORECASE | re.DOTALL):
                return True
    return False


def shell_words(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return []


def word_name(word: str) -> str:
    return word.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower()


def contains_sql_client(command: str) -> bool:
    return any(word_name(word) in SQL_CLIENTS for word in shell_words(command))


def sql_fragments(command: str) -> list[str]:
    words = shell_words(command)
    fragments: list[str] = []

    for index, word in enumerate(words):
        if word_name(word) not in SQL_CLIENTS:
            continue

        for offset, arg in enumerate(words[index + 1 :], start=index + 1):
            if arg in {"-c", "-e", "--execute", "--query"} and offset + 1 < len(words):
                fragments.append(words[offset + 1])
                continue
            if arg.startswith(("-c", "-e")) and len(arg) > 2:
                fragments.append(arg[2:])
                continue
            for prefix in ("--execute=", "--query="):
                if arg.startswith(prefix):
                    fragments.append(arg[len(prefix) :])

        if word_name(word) in {"duckdb", "sqlite3"}:
            for arg in words[index + 1 :]:
                if re.search(
                    r"\b(drop\s+table|truncate|delete\s+from)\b",
                    arg,
                    re.IGNORECASE | re.DOTALL,
                ):
                    fragments.append(arg)

    return fragments


def dangerous_sql_reason(command: str) -> str | None:
    raw_statement = command.strip()
    sanitized_raw = strip_sql_comments_and_strings(raw_statement)
    if re.match(r"^drop\s+table\b", sanitized_raw, re.IGNORECASE | re.DOTALL):
        return "DROP TABLE can destroy database schema and data"
    if re.match(r"^truncate\b", sanitized_raw, re.IGNORECASE | re.DOTALL):
        return "TRUNCATE can irreversibly remove table data"
    if re.match(r"^delete\s+from\b", sanitized_raw, re.IGNORECASE | re.DOTALL):
        if not re.search(r"\bwhere\b", sanitized_raw, re.IGNORECASE | re.DOTALL):
            return "DELETE FROM without a WHERE clause can remove every row in a table"

    fragments = sql_fragments(command)
    if fragments:
        sql_text = "\n;\n".join(fragments)
        sanitized = strip_sql_comments_and_strings(sql_text)
        sanitize_delete = True
    elif contains_sql_client(command):
        sql_text = command
        sanitized = command
        sanitize_delete = False
    else:
        return None

    if re.search(r"\bdrop\s+table\b", sanitized, re.IGNORECASE | re.DOTALL):
        return "DROP TABLE can destroy database schema and data"

    if re.search(r"\btruncate\b", sanitized, re.IGNORECASE | re.DOTALL):
        return "TRUNCATE can irreversibly remove table data"

    if has_delete_without_where(sql_text, sanitize=sanitize_delete):
        return "DELETE FROM without a WHERE clause can remove every row in a table"

    return None


def dangerous_reason(command: str) -> str | None:
    checks = (
        (
            r"(^|[;&|({]\s*)(?:sudo\s+)?rm\s+(?:-[^\s]*r[^\s]*f[^\s]*|-[^\s]*f[^\s]*r[^\s]*)\b",
            "rm -rf can recursively delete files",
        ),
        (
            r"\bgit\s+push\b[^\n;&|]*(?:\s--force(?:-with-lease)?\b|\s-f\b)",
            "force-pushing can rewrite shared Git history",
        ),
    )
    for pattern, reason in checks:
        if re.search(pattern, command, re.IGNORECASE | re.DOTALL):
            return reason

    return dangerous_sql_reason(command)


def extract_command(payload: dict[str, Any]) -> str | None:
    tool_name = payload.get("tool_name") or payload.get("tool")
    if tool_name != "Bash":
        return None

    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        command = tool_input.get("command")
        return command if isinstance(command, str) else None

    command = payload.get("command")
    return command if isinstance(command, str) else None


def project_path(payload: dict[str, Any]) -> str:
    path = payload.get("cwd") or payload.get("project_path")
    if isinstance(path, str) and path:
        return path
    return os.getcwd()


def log_blocked_attempt(command: str, path: str, log_path: Path | None = None) -> None:
    destination = log_path or Path(os.environ.get("BLOCKED_LOG_PATH", DEFAULT_LOG_PATH))
    destination.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).isoformat()
    line = f"{timestamp}\tproject={path}\tcommand={command!r}\n"
    with destination.open("a", encoding="utf-8") as handle:
        handle.write(line)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"Destructive command hook could not parse JSON input: {exc}", file=sys.stderr)
        return 1

    if not isinstance(payload, dict):
        return 0

    command = extract_command(payload)
    if not command:
        return 0

    reason = dangerous_reason(command)
    if not reason:
        return 0

    path = project_path(payload)
    log_blocked_attempt(command, path)
    print(f"Blocked Bash command: {reason}. Review it manually before running.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
