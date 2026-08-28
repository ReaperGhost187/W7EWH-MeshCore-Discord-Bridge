from __future__ import annotations

import json
import os
import tempfile
import unittest

from w7ewh_bridge.settings import (
    AppSettings,
    BridgeRoute,
    load_settings,
    parse_id_list,
    save_settings,
    settings_path,
)


class SettingsTests(unittest.TestCase):
    def test_parse_id_list_keeps_unique_snowflakes(self) -> None:
        self.assertEqual(
            parse_id_list("111, 222\n111 ;333 extra"),
            ["111", "222", "333"],
        )

    def test_discord_bot_and_meshcore_destination_settings_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                expected = AppSettings(
                    com_port="COM9",
                    discord_webhook_url="https://discord.com/api/webhooks/1/token",
                    discord_bot_token="secret-bot-token",
                    discord_channel_id="123456789012345678",
                    meshcore_destination_name="The Olive Branch",
                    meshcore_room_password="room-password",
                    discord_command_prefix="!mesh",
                )

                save_settings(expected)

                loaded = load_settings()
                self.assertEqual(loaded.discord_bot_token, expected.discord_bot_token)
                self.assertEqual(loaded.discord_channel_id, expected.discord_channel_id)
                self.assertEqual(
                    loaded.meshcore_destination_name,
                    expected.meshcore_destination_name,
                )
                self.assertEqual(len(loaded.routes), 1)
                self.assertEqual(loaded.routes[0].discord_channel_id, expected.discord_channel_id)
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_multiple_routes_round_trip_with_target_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                routes = [
                    BridgeRoute(
                        discord_channel_id="100",
                        discord_channel_name="#public",
                        meshcore_target_type="channel",
                        meshcore_target_id="0",
                        meshcore_target_name="#public",
                    ),
                    BridgeRoute(
                        discord_channel_id="200",
                        discord_channel_name="#olive-branch",
                        meshcore_target_type="roomserver",
                        meshcore_target_id="ab" * 32,
                        meshcore_target_name="The Olive Branch",
                        room_password="room-password",
                    ),
                ]

                save_settings(AppSettings(routes=routes))

                self.assertEqual(load_settings().routes, routes)
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_legacy_single_destination_is_migrated_to_a_route(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                path = settings_path()
                path.parent.mkdir(parents=True)
                path.write_text(
                    json.dumps(
                        {
                            "discord_channel_id": "200",
                            "meshcore_destination_name": "The Olive Branch",
                            "meshcore_room_password": "room-password",
                        }
                    ),
                    encoding="utf-8",
                )

                loaded = load_settings()

                self.assertEqual(len(loaded.routes), 1)
                self.assertEqual(loaded.routes[0].discord_channel_id, "200")
                self.assertEqual(loaded.routes[0].meshcore_target_type, "roomserver")
                self.assertEqual(
                    loaded.routes[0].meshcore_target_name, "The Olive Branch"
                )
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_allowlist_ids_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            try:
                save_settings(
                    AppSettings(
                        allowed_discord_user_ids=["111", "222", "111"],
                        allowed_discord_role_ids=["555"],
                    )
                )
                loaded = load_settings()
                self.assertEqual(loaded.allowed_discord_user_ids, ["111", "222"])
                self.assertEqual(loaded.allowed_discord_role_ids, ["555"])
            finally:
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous


if __name__ == "__main__":
    unittest.main()
