from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Iterable

SKIP_DIRECTORIES = {
    ".build-venv",
    ".git",
    ".hermes",
    ".tools",
    ".venv",
    "__pycache__",
    "build",
}
TEXT_SUFFIXES = {
    "",
    ".bat",
    ".gitignore",
    ".ini",
    ".iss",
    ".json",
    ".md",
    ".py",
    ".spec",
    ".toml",
    ".txt",
    ".yaml",
    ".yml",
}
GENERIC_SECRET_PATTERNS = {
    "discord-webhook": re.compile(
        rb"https://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/webhooks/"
        rb"\d+/[A-Za-z0-9._-]{20,}"
    ),
    "discord-bot-token": re.compile(
        rb"(?:mfa\.[A-Za-z0-9_-]{20,}|"
        rb"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,})"
    ),
}


def _iter_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(part in SKIP_DIRECTORIES for part in relative.parts):
            continue
        yield path


def scan_for_private_values(
    root: Path, private_values: Iterable[str]
) -> list[tuple[str, str]]:
    values = [value for value in private_values if len(value) >= 6]
    findings: list[tuple[str, str]] = []
    for path in _iter_files(root):
        try:
            content = path.read_bytes()
        except OSError:
            continue
        for index, value in enumerate(values, start=1):
            if value.encode("utf-8") in content or value.encode("utf-16le") in content:
                findings.append(
                    (path.relative_to(root).as_posix(), f"private-value-{index}")
                )
    return sorted(set(findings))


def _settings_private_values() -> list[str]:
    settings_path = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "W7EWH MeshCore Discord Bridge"
        / "settings.json"
    )
    if not settings_path.is_file():
        return []
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    values: list[str] = []
    for key in (
        "discord_webhook_url",
        "discord_bot_token",
        "discord_channel_id",
        "meshcore_room_password",
    ):
        value = settings.get(key)
        if isinstance(value, str) and value:
            values.append(value)
    for route in settings.get("routes", []):
        if not isinstance(route, dict):
            continue
        for key in ("discord_channel_id", "meshcore_target_id", "room_password"):
            value = route.get(key)
            if isinstance(value, str) and value:
                values.append(value)
    return values


def scan_generic_secret_patterns(root: Path) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    for path in _iter_files(root):
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name != ".gitignore":
            continue
        try:
            content = path.read_bytes()
        except OSError:
            continue
        for label, pattern in GENERIC_SECRET_PATTERNS.items():
            if pattern.search(content):
                findings.append((path.relative_to(root).as_posix(), label))
    return sorted(set(findings))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fail when release inputs or artifacts contain local credentials."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.root.resolve()

    private_values = _settings_private_values()
    user_home = str(Path.home())
    if user_home:
        private_values.extend((user_home, user_home.replace("\\", "/")))

    findings = scan_for_private_values(root, private_values)
    findings.extend(scan_generic_secret_patterns(root))
    findings = sorted(set(findings))
    if findings:
        print(f"RELEASE_PRIVACY_CHECK_FAILED findings={len(findings)}")
        for path, label in findings:
            print(f"  {path}: {label}")
        return 1

    print(
        "RELEASE_PRIVACY_CHECK_OK "
        f"private_values_checked={len(private_values)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
