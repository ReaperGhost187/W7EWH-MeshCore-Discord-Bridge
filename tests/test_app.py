from __future__ import annotations

import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from w7ewh_bridge.app import MainWindow, configure_application_lifetime
from w7ewh_bridge.dark_app import RouteDialog
from w7ewh_bridge.settings import AppSettings, BridgeRoute, load_settings, save_settings


class FakeMeshCoreService(QObject):
    state_changed = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.webhook_url = ""
        self.closed = False

    def set_webhook_url(self, webhook_url: str) -> None:
        self.webhook_url = webhook_url

    def connect_port(self, _port: str) -> bool:
        return True

    def disconnect(self) -> bool:
        return True

    def close(self) -> None:
        self.closed = True

    def send_from_discord(
        self, text: str, contact_name: str, room_password: str
    ) -> str:
        return f"sent {text} to {contact_name} with {room_password}"


class FakeDiscordBotService(QObject):
    state_changed = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.start_args: tuple[str, str, str] | None = None
        self.closed = False

    def start(self, bot_token: str, channel_id: str, command_prefix: str) -> bool:
        self.start_args = (bot_token, channel_id, command_prefix)
        return True

    def stop(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["test-app"])

    def test_application_stays_alive_only_when_system_tray_is_available(self) -> None:
        window = MainWindow(
            meshcore_service=FakeMeshCoreService(),
            discord_bot_service=FakeDiscordBotService(),
        )
        try:
            window._tray_available = True
            configure_application_lifetime(self.app, window)
            self.assertFalse(self.app.quitOnLastWindowClosed())

            window._tray_available = False
            configure_application_lifetime(self.app, window)
            self.assertTrue(self.app.quitOnLastWindowClosed())
        finally:
            window._quitting = True
            window.close()

    def test_closing_window_hides_to_tray_without_stopping_services(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            meshcore = FakeMeshCoreService()
            discord_bot = FakeDiscordBotService()
            window = MainWindow(
                meshcore_service=meshcore,
                discord_bot_service=discord_bot,
            )
            window._tray_available = True
            window.show()
            self.app.processEvents()
            try:
                window.close()
                self.app.processEvents()

                self.assertFalse(window.isVisible())
                self.assertFalse(meshcore.closed)
                self.assertFalse(discord_bot.closed)
                self.assertEqual(
                    [action.text() for action in window.tray_menu.actions()],
                    ["Open W7EWH MeshCore Discord Bridge", "Exit"],
                )
            finally:
                window._quitting = True
                window.close()
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_saving_settings_updates_live_bridge_webhook(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            service = FakeMeshCoreService()
            window = MainWindow(meshcore_service=service)
            try:
                window.webhook_edit.setText(
                    "https://discord.com/api/webhooks/789/live-token"
                )

                window.save_current_settings(show_confirmation=False)

                self.assertEqual(
                    service.webhook_url,
                    "https://discord.com/api/webhooks/789/live-token",
                )
            finally:
                window.close()
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_bot_settings_are_saved_and_used_when_starting_bot(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            meshcore = FakeMeshCoreService()
            discord_bot = FakeDiscordBotService()
            window = MainWindow(
                meshcore_service=meshcore,
                discord_bot_service=discord_bot,
            )
            try:
                window.bot_token_edit.setText("secret-bot-token")
                window.channel_id_edit.setText("123456789012345678")
                window.destination_edit.setText("The Olive Branch")
                window.room_password_edit.setText("room-password")
                window.command_prefix_edit.setText("!mesh")

                window.start_discord_bot()

                saved = load_settings()
                self.assertEqual(saved.discord_bot_token, "secret-bot-token")
                self.assertEqual(saved.discord_channel_id, "123456789012345678")
                self.assertEqual(saved.meshcore_destination_name, "The Olive Branch")
                self.assertEqual(saved.meshcore_room_password, "room-password")
                self.assertEqual(saved.discord_command_prefix, "!mesh")
                self.assertEqual(
                    discord_bot.start_args,
                    ("secret-bot-token", "123456789012345678", "!mesh"),
                )
            finally:
                window.close()
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_dark_routes_interface_loads_multiple_saved_routes(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            routes = [
                BridgeRoute("100", "#public", "channel", "0", "#public"),
                BridgeRoute(
                    "200",
                    "#olive-branch",
                    "roomserver",
                    "ab" * 32,
                    "The Olive Branch",
                    "password",
                ),
            ]
            save_settings(AppSettings(routes=routes))
            window = MainWindow(
                meshcore_service=FakeMeshCoreService(),
                discord_bot_service=FakeDiscordBotService(),
            )
            try:
                self.assertIn("#0b1220", window.styleSheet())
                self.assertEqual(window.tabs.tabText(1), "Routes")
                self.assertEqual(window.routes_table.rowCount(), 2)
                self.assertEqual(
                    window.routes_table.item(1, 2).text(), "The Olive Branch"
                )
            finally:
                window.close()
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous

    def test_empty_meshcore_destination_explains_how_to_import_targets(self) -> None:
        dialog = RouteDialog(discord_channels=[], mesh_targets=[])
        try:
            self.assertEqual(
                dialog.target_combo.currentText(),
                "Connect W7EWHPC to import MeshCore destinations",
            )
            self.assertFalse(dialog.save_button.isEnabled())
        finally:
            dialog.close()

    def test_empty_allowlist_warns_that_commands_are_denied(self) -> None:
        with tempfile.TemporaryDirectory() as local_app_data:
            previous = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local_app_data
            window = MainWindow(
                meshcore_service=FakeMeshCoreService(),
                discord_bot_service=FakeDiscordBotService(),
            )
            try:
                self.assertIn("denied", window.allowlist_warning.text().casefold())
                window.allowed_users_edit.setPlainText("123456789012345678")
                self.assertIn("1 user ID", window.allowlist_warning.text())
            finally:
                window._quitting = True
                window.close()
                if previous is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = previous


if __name__ == "__main__":
    unittest.main()
