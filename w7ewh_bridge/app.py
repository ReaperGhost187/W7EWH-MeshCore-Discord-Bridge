from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from serial.tools import list_ports

from .discord_bot_service import DiscordBotService
from .discord_service import DiscordWebhookTester
from .meshcore_service import MeshCoreService
from .settings import AppSettings, load_settings, save_settings, settings_path

APP_NAME = "W7EWH MeshCore Discord Bridge"
LOGGER = logging.getLogger(__name__)


class LogEmitter(QObject):
    message = Signal(str)


class GuiLogHandler(logging.Handler):
    def __init__(self, emitter: LogEmitter) -> None:
        super().__init__()
        self._emitter = emitter
        self.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)s  %(message)s", "%H:%M:%S")
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._emitter.message.emit(self.format(record))
        except Exception:
            self.handleError(record)


class MainWindow(QMainWindow):
    def __init__(
        self,
        meshcore_service: MeshCoreService | None = None,
        discord_bot_service: DiscordBotService | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(900, 850)
        self.setMinimumSize(760, 680)

        self._settings = load_settings()
        self._meshcore = meshcore_service or MeshCoreService()
        self._meshcore.set_webhook_url(self._settings.discord_webhook_url)
        self._discord_bot = discord_bot_service or DiscordBotService(
            self._forward_discord_message
        )
        self._discord = DiscordWebhookTester()
        self._log_emitter = LogEmitter()
        self._log_handler = GuiLogHandler(self._log_emitter)

        self._build_ui()
        self._connect_signals()
        self._configure_logging()
        self.refresh_ports()
        self._set_connection_state("disconnected", "Disconnected")
        self._set_bot_state("disconnected", "Discord bot disconnected.")

        LOGGER.info("%s started.", APP_NAME)
        LOGGER.info("Settings file: %s", settings_path())
        LOGGER.info(
            "Incoming MeshCore contact and channel messages will be forwarded "
            "to the configured Discord webhook after the companion connects."
        )

    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        title = QLabel(APP_NAME)
        title_font = QFont()
        title_font.setPointSize(18)
        title_font.setBold(True)
        title.setFont(title_font)
        root.addWidget(title)

        subtitle = QLabel(
            "MeshCore-only serial companion control for the W7EWHPC Heltec V3"
        )
        subtitle.setStyleSheet("color: #5f6b7a;")
        root.addWidget(subtitle)

        status_row = QHBoxLayout()
        status_row.addWidget(QLabel("Connection status:"))
        self.status_badge = QLabel("Disconnected")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setMinimumWidth(120)
        self.status_badge.setContentsMargins(10, 5, 10, 5)
        status_row.addWidget(self.status_badge)
        self.status_detail = QLabel("")
        self.status_detail.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        status_row.addWidget(self.status_detail, 1)
        root.addLayout(status_row)

        device_frame = self._section_frame()
        device_layout = QVBoxLayout(device_frame)
        device_layout.addWidget(self._section_title("MeshCore companion"))

        port_row = QHBoxLayout()
        self.port_combo = QComboBox()
        self.port_combo.setMinimumContentsLength(34)
        port_row.addWidget(self.port_combo, 1)
        self.refresh_button = QPushButton("Refresh Ports")
        port_row.addWidget(self.refresh_button)
        device_layout.addLayout(port_row)

        connect_row = QHBoxLayout()
        self.connect_button = QPushButton("Connect to W7EWHPC")
        self.connect_button.setDefault(True)
        self.disconnect_button = QPushButton("Disconnect")
        connect_row.addWidget(self.connect_button)
        connect_row.addWidget(self.disconnect_button)
        connect_row.addStretch(1)
        device_layout.addLayout(connect_row)
        root.addWidget(device_frame)

        webhook_frame = self._section_frame()
        webhook_layout = QVBoxLayout(webhook_frame)
        webhook_layout.addWidget(self._section_title("Discord webhook"))

        form = QFormLayout()
        self.webhook_edit = QLineEdit(self._settings.discord_webhook_url)
        self.webhook_edit.setPlaceholderText(
            "https://discord.com/api/webhooks/..."
        )
        self.webhook_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.webhook_edit.setClearButtonEnabled(True)
        form.addRow("Webhook URL:", self.webhook_edit)
        webhook_layout.addLayout(form)

        webhook_buttons = QHBoxLayout()
        self.show_webhook_checkbox = QCheckBox("Show URL")
        self.save_button = QPushButton("Save Settings")
        self.test_webhook_button = QPushButton("Test Discord Webhook")
        webhook_buttons.addWidget(self.show_webhook_checkbox)
        webhook_buttons.addStretch(1)
        webhook_buttons.addWidget(self.save_button)
        webhook_buttons.addWidget(self.test_webhook_button)
        webhook_layout.addLayout(webhook_buttons)
        root.addWidget(webhook_frame)

        bot_frame = self._section_frame()
        bot_layout = QVBoxLayout(bot_frame)
        bot_layout.addWidget(self._section_title("Discord → MeshCore bot"))

        bot_status_row = QHBoxLayout()
        bot_status_row.addWidget(QLabel("Bot status:"))
        self.bot_status_badge = QLabel("Disconnected")
        self.bot_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bot_status_badge.setMinimumWidth(120)
        self.bot_status_badge.setContentsMargins(10, 5, 10, 5)
        bot_status_row.addWidget(self.bot_status_badge)
        self.bot_status_detail = QLabel("")
        self.bot_status_detail.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        bot_status_row.addWidget(self.bot_status_detail, 1)
        bot_layout.addLayout(bot_status_row)

        bot_form = QFormLayout()
        self.bot_token_edit = QLineEdit(self._settings.discord_bot_token)
        self.bot_token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.bot_token_edit.setPlaceholderText("Discord bot token")
        self.bot_token_edit.setClearButtonEnabled(True)
        bot_form.addRow("Bot token:", self.bot_token_edit)

        self.channel_id_edit = QLineEdit(self._settings.discord_channel_id)
        self.channel_id_edit.setPlaceholderText("Discord channel ID")
        self.channel_id_edit.setClearButtonEnabled(True)
        bot_form.addRow("Channel ID:", self.channel_id_edit)

        self.destination_edit = QLineEdit(self._settings.meshcore_destination_name)
        self.destination_edit.setPlaceholderText("The Olive Branch")
        self.destination_edit.setClearButtonEnabled(True)
        bot_form.addRow("MeshCore contact:", self.destination_edit)

        self.room_password_edit = QLineEdit(self._settings.meshcore_room_password)
        self.room_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.room_password_edit.setPlaceholderText("Optional RoomServer password")
        self.room_password_edit.setClearButtonEnabled(True)
        bot_form.addRow("Room password:", self.room_password_edit)

        self.command_prefix_edit = QLineEdit(self._settings.discord_command_prefix)
        self.command_prefix_edit.setMaximumWidth(120)
        bot_form.addRow("Command prefix:", self.command_prefix_edit)
        bot_layout.addLayout(bot_form)

        bot_buttons = QHBoxLayout()
        self.show_bot_secrets_checkbox = QCheckBox("Show bot secrets")
        self.start_bot_button = QPushButton("Start Discord Bot")
        self.stop_bot_button = QPushButton("Stop Bot")
        bot_buttons.addWidget(self.show_bot_secrets_checkbox)
        bot_buttons.addStretch(1)
        bot_buttons.addWidget(self.start_bot_button)
        bot_buttons.addWidget(self.stop_bot_button)
        bot_layout.addLayout(bot_buttons)
        root.addWidget(bot_frame)

        bridge_info = QLabel(
            "Two-way bridge: MeshCore messages go to the webhook. In the configured "
            "Discord channel, use “!mesh message” to send through W7EWHPC to the "
            "configured MeshCore contact. Bot and webhook messages are ignored to "
            "prevent loops."
        )
        bridge_info.setWordWrap(True)
        bridge_info.setStyleSheet(
            "background: #e8f4ff; color: #174a73; border: 1px solid #92c5ea; "
            "border-radius: 5px; padding: 8px;"
        )
        root.addWidget(bridge_info)

        root.addWidget(self._section_title("Application log"))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self.log_view, 1)

        self.setCentralWidget(central)

    @staticmethod
    def _section_frame() -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame.setStyleSheet(
            "QFrame { background: #f7f9fc; border: 1px solid #d7dde6; "
            "border-radius: 6px; }"
        )
        return frame

    @staticmethod
    def _section_title(text: str) -> QLabel:
        label = QLabel(text)
        font = QFont()
        font.setBold(True)
        label.setFont(font)
        return label

    def _connect_signals(self) -> None:
        self.refresh_button.clicked.connect(self.refresh_ports)
        self.connect_button.clicked.connect(self.connect_companion)
        self.disconnect_button.clicked.connect(self.disconnect_companion)
        self.save_button.clicked.connect(self.save_current_settings)
        self.test_webhook_button.clicked.connect(self.test_webhook)
        self.show_webhook_checkbox.toggled.connect(self._toggle_webhook_visibility)
        self.show_bot_secrets_checkbox.toggled.connect(
            self._toggle_bot_secret_visibility
        )
        self.start_bot_button.clicked.connect(self.start_discord_bot)
        self.stop_bot_button.clicked.connect(self.stop_discord_bot)
        self._meshcore.state_changed.connect(self._set_connection_state)
        self._discord_bot.state_changed.connect(self._set_bot_state)
        self._discord.finished.connect(self._discord_test_finished)
        self._log_emitter.message.connect(self._append_log)

    def _configure_logging(self) -> None:
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        root_logger.addHandler(self._log_handler)

    def refresh_ports(self) -> None:
        preferred_port = self.current_port() or self._settings.com_port
        ports = sorted(list_ports.comports(), key=lambda item: item.device.casefold())

        self.port_combo.clear()
        selected_index = -1
        for index, port in enumerate(ports):
            description = port.description or "Serial device"
            self.port_combo.addItem(f"{port.device} — {description}", port.device)
            if port.device.casefold() == preferred_port.casefold():
                selected_index = index

        if selected_index >= 0:
            self.port_combo.setCurrentIndex(selected_index)

        has_ports = bool(ports)
        if not has_ports:
            self.port_combo.addItem("No COM ports detected", "")
        self.connect_button.setEnabled(has_ports)
        LOGGER.info("COM-port scan found %d port(s).", len(ports))

    def current_port(self) -> str:
        value = self.port_combo.currentData()
        return str(value) if value else ""

    def connect_companion(self) -> None:
        port = self.current_port()
        if not port:
            QMessageBox.warning(self, APP_NAME, "Select an available COM port first.")
            return

        self.save_current_settings(show_confirmation=False)
        if not self._meshcore.connect_port(port):
            LOGGER.warning("A MeshCore connection operation is already in progress.")

    def disconnect_companion(self) -> None:
        if not self._meshcore.disconnect():
            LOGGER.warning("A MeshCore operation is already in progress.")

    def save_current_settings(self, show_confirmation: bool = True) -> None:
        self._settings = AppSettings(
            com_port=self.current_port() or self._settings.com_port,
            discord_webhook_url=self.webhook_edit.text().strip(),
            discord_bot_token=self.bot_token_edit.text().strip(),
            discord_channel_id=self.channel_id_edit.text().strip(),
            meshcore_destination_name=self.destination_edit.text().strip(),
            meshcore_room_password=self.room_password_edit.text(),
            discord_command_prefix=self.command_prefix_edit.text().strip() or "!mesh",
        )
        try:
            path = save_settings(self._settings)
        except OSError as exc:
            LOGGER.exception("Could not save settings")
            QMessageBox.critical(self, APP_NAME, f"Could not save settings:\n{exc}")
            return

        self._meshcore.set_webhook_url(self._settings.discord_webhook_url)
        LOGGER.info("Settings saved locally to %s", path)
        if show_confirmation:
            self.statusBar().showMessage("Settings saved.", 3000)

    def test_webhook(self) -> None:
        url = self.webhook_edit.text().strip()
        if not self._discord.is_valid_webhook_url(url):
            QMessageBox.warning(
                self,
                APP_NAME,
                "Enter a complete Discord HTTPS webhook URL first.",
            )
            return

        self.save_current_settings(show_confirmation=False)
        self.test_webhook_button.setEnabled(False)
        LOGGER.info("Sending Discord webhook test (URL hidden).")
        if not self._discord.test(url):
            self.test_webhook_button.setEnabled(True)
            LOGGER.warning("A Discord webhook test is already in progress.")

    def _discord_test_finished(self, success: bool, message: str) -> None:
        self.test_webhook_button.setEnabled(True)
        if success:
            LOGGER.info(message)
            QMessageBox.information(self, APP_NAME, message)
        else:
            LOGGER.error(message)
            QMessageBox.warning(self, APP_NAME, message)

    def _toggle_webhook_visibility(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.webhook_edit.setEchoMode(mode)

    def _toggle_bot_secret_visibility(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.bot_token_edit.setEchoMode(mode)
        self.room_password_edit.setEchoMode(mode)

    def start_discord_bot(self) -> None:
        if not self.destination_edit.text().strip():
            QMessageBox.warning(
                self, APP_NAME, "Enter the MeshCore destination contact name first."
            )
            return
        self.save_current_settings(show_confirmation=False)
        if not self._discord_bot.start(
            self._settings.discord_bot_token,
            self._settings.discord_channel_id,
            self._settings.discord_command_prefix,
        ):
            LOGGER.warning("Discord bot did not start; check its status and settings.")

    def stop_discord_bot(self) -> None:
        self._discord_bot.stop()

    def _forward_discord_message(self, text: str) -> str:
        return self._meshcore.send_from_discord(
            text,
            self._settings.meshcore_destination_name,
            self._settings.meshcore_room_password,
        )

    def _set_bot_state(self, state: str, detail: str) -> None:
        styles = {
            "disconnected": ("Disconnected", "#e9edf2", "#394454"),
            "connecting": ("Connecting", "#fff0bd", "#6b5200"),
            "connected": ("Connected", "#d5f5df", "#176b35"),
            "error": ("Error", "#f9d7db", "#8b1f2d"),
        }
        text, background, foreground = styles.get(state, styles["error"])
        self.bot_status_badge.setText(text)
        self.bot_status_badge.setStyleSheet(
            f"background: {background}; color: {foreground}; "
            "border-radius: 10px; font-weight: 600;"
        )
        self.bot_status_detail.setText(detail)
        running = state in {"connecting", "connected"}
        self.start_bot_button.setEnabled(not running)
        self.stop_bot_button.setEnabled(running)
        if state in {"connecting", "connected", "disconnected"}:
            LOGGER.info(detail)
        else:
            LOGGER.error(detail)

    def _set_connection_state(self, state: str, detail: str) -> None:
        styles = {
            "disconnected": ("Disconnected", "#e9edf2", "#394454"),
            "connecting": ("Connecting", "#fff0bd", "#6b5200"),
            "connected": ("Connected", "#d5f5df", "#176b35"),
            "disconnecting": ("Disconnecting", "#fff0bd", "#6b5200"),
            "error": ("Error", "#f9d7db", "#8b1f2d"),
        }
        text, background, foreground = styles.get(state, styles["error"])
        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(
            f"background: {background}; color: {foreground}; "
            "border-radius: 10px; font-weight: 600;"
        )
        self.status_detail.setText(detail)

        busy = state in {"connecting", "disconnecting"}
        connected = state == "connected"
        self.port_combo.setEnabled(not busy and not connected)
        self.refresh_button.setEnabled(not busy and not connected)
        self.connect_button.setEnabled(
            not busy and not connected and bool(self.current_port())
        )
        self.disconnect_button.setEnabled(connected)

        if state in {"connecting", "disconnecting"}:
            LOGGER.info(detail)
        elif state == "error":
            LOGGER.error(detail)

    def _append_log(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        scroll_bar = self.log_view.verticalScrollBar()
        scroll_bar.setValue(scroll_bar.maximum())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.save_current_settings(show_confirmation=False)
        LOGGER.info("Closing application.")
        self._discord_bot.close()
        self._meshcore.close()
        logging.getLogger().removeHandler(self._log_handler)
        event.accept()


# The redesigned interface lives separately so the proven launcher and public
# import path remain stable for existing installations.
from .dark_app import MainWindow as MainWindow  # noqa: E402,F811


def configure_application_lifetime(app: QApplication, window: MainWindow) -> None:
    app.setQuitOnLastWindowClosed(not window._tray_available)


def run() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--smoke-test", action="store_true")
    args, qt_args = parser.parse_known_args()

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("W7EWH")
    app.setStyle("Fusion")

    window = MainWindow()
    configure_application_lifetime(app, window)
    window.show()

    if args.smoke_test:
        print(
            f"SMOKE_TEST: main window shown at {datetime.now().isoformat(timespec='seconds')}",
            flush=True,
        )
        QTimer.singleShot(2000, window.quit_application)

    return app.exec()
