from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from build_tools.verify_release_clean import (
    _settings_private_values,
    scan_for_private_values,
)


class ReleasePrivacyTests(unittest.TestCase):
    def test_settings_scan_includes_credentials_and_stable_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings_path = (
                Path(directory)
                / "W7EWH MeshCore Discord Bridge"
                / "settings.json"
            )
            settings_path.parent.mkdir(parents=True)
            settings_path.write_text(
                """{
  "discord_webhook_url": "https://discord.example/private-webhook",
  "discord_bot_token": "private-bot-token",
  "discord_channel_id": "123456789012345678",
  "meshcore_room_password": "private-room-password",
  "routes": [{
    "discord_channel_id": "987654321098765432",
    "meshcore_target_id": "abcdef0123456789",
    "room_password": "route-room-password"
  }]
}
""",
                encoding="utf-8",
            )

            with patch.dict("os.environ", {"LOCALAPPDATA": directory}):
                values = _settings_private_values()

        self.assertEqual(len(values), 7)
        self.assertIn("123456789012345678", values)
        self.assertIn("987654321098765432", values)
        self.assertIn("abcdef0123456789", values)

    def test_build_script_runs_privacy_check_before_and_after_packaging(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        build_script = (project_root / "Build-Windows-Installer.bat").read_text(
            encoding="utf-8"
        )

        self.assertEqual(build_script.count("verify_release_clean.py --root ."), 2)

    def test_scanner_reports_private_values_without_returning_the_value(self) -> None:
        private_value = "private-token-value-123456789"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.py").write_text(
                f'TOKEN = "{private_value}"\n', encoding="utf-8"
            )
            (root / "installer.exe").write_bytes(
                b"prefix" + private_value.encode("utf-16le") + b"suffix"
            )

            findings = scan_for_private_values(root, [private_value])

        self.assertEqual(
            findings,
            [("installer.exe", "private-value-1"), ("source.py", "private-value-1")],
        )
        self.assertNotIn(private_value, repr(findings))

    def test_scanner_skips_local_environments_and_git_data(self) -> None:
        private_value = "private-token-value-123456789"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in (
                ".venv/package.py",
                ".build-venv/package.py",
                ".git/config",
                "build/pyinstaller-report.txt",
            ):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(private_value, encoding="utf-8")

            findings = scan_for_private_values(root, [private_value])

        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
