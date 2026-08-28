from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from w7ewh_bridge.secret_protection import (
    LocalTestProtector,
    SecretProtectionError,
    set_protector_for_tests,
    wrap_secret,
)
from w7ewh_bridge.settings import AppSettings, BridgeRoute, load_settings, save_settings


class FailingDecryptProtector(LocalTestProtector):
    def decrypt(self, payload: str) -> str:
        raise SecretProtectionError("cannot decrypt")


class SecretProtectionTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_protector_for_tests(None)

    def test_wrapped_secret_does_not_contain_plaintext(self) -> None:
        payload = wrap_secret("secret-bot-token")
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["enc"], "local")
        self.assertNotIn("secret-bot-token", json.dumps(payload))

    def test_save_encrypts_secrets_and_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                save_settings(
                    AppSettings(
                        discord_bot_token="secret-bot-token",
                        discord_webhook_url="https://discord.com/api/webhooks/1/token",
                        meshcore_room_password="room-password",
                        routes=[
                            BridgeRoute(
                                "200",
                                "#olive-branch",
                                "roomserver",
                                "ab" * 32,
                                "The Olive Branch",
                                "route-room-password",
                            )
                        ],
                    )
                )
                stored = json.loads(
                    (
                        Path(local_app_data)
                        / "W7EWH MeshCore Discord Bridge"
                        / "settings.json"
                    ).read_text(encoding="utf-8")
                )
                for secret in (
                    "secret-bot-token",
                    "https://discord.com/api/webhooks/1/token",
                    "room-password",
                    "route-room-password",
                ):
                    self.assertNotIn(secret, json.dumps(stored))
                self.assertEqual(stored["discord_bot_token"]["enc"], "local")
                self.assertEqual(stored["com_port"], "")

                loaded = load_settings()
                self.assertEqual(loaded.discord_bot_token, "secret-bot-token")
                self.assertEqual(loaded.routes[0].room_password, "route-room-password")
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_plaintext_settings_are_migrated_on_load(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                path = (
                    Path(local_app_data)
                    / "W7EWH MeshCore Discord Bridge"
                    / "settings.json"
                )
                path.parent.mkdir(parents=True)
                path.write_text(
                    json.dumps(
                        {
                            "discord_bot_token": "secret-bot-token",
                            "discord_webhook_url": "https://discord.com/api/webhooks/1/token",
                            "meshcore_room_password": "room-password",
                        }
                    ),
                    encoding="utf-8",
                )

                loaded = load_settings()
                rewritten = path.read_text(encoding="utf-8")

                self.assertEqual(loaded.discord_bot_token, "secret-bot-token")
                self.assertNotIn("secret-bot-token", rewritten)
                self.assertIn('"enc": "local"', rewritten)
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_failed_decryption_preserves_ciphertext_on_save(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                save_settings(AppSettings(discord_bot_token="secret-bot-token"))
                path = (
                    Path(local_app_data)
                    / "W7EWH MeshCore Discord Bridge"
                    / "settings.json"
                )
                original = json.loads(path.read_text(encoding="utf-8"))
                original_blob = original["discord_bot_token"]

                set_protector_for_tests(FailingDecryptProtector())
                loaded = load_settings()
                self.assertEqual(loaded.discord_bot_token, "")

                save_settings(loaded)
                rewritten = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(rewritten["discord_bot_token"], original_blob)
            finally:
                set_protector_for_tests(None)
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous


if __name__ == "__main__":
    unittest.main()
