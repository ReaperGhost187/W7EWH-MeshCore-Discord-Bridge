from __future__ import annotations

import logging
import sys
from dataclasses import replace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QStyle,
    QSystemTrayIcon,
)
from serial.tools import list_ports

from .discord_bot_service import DiscordBotService
from .discord_service import DiscordWebhookTester
from .meshcore_service import MeshCoreService
from .settings import (
    AppSettings,
    BridgeRoute,
    format_id_list,
    load_settings,
    parse_id_list,
    save_settings,
    settings_path,
)

APP_NAME = "W7EWH MeshCore Discord Bridge"
LOGGER = logging.getLogger(__name__)

DARK_STYLESHEET = """
QWidget { background: #0b1220; color: #e5edf7; font-family: "Segoe UI"; font-size: 10pt; }
QMainWindow { background: #0b1220; }
QFrame#Card { background: #111b2e; border: 1px solid #253550; border-radius: 10px; }
QLabel#Title { font-size: 22pt; font-weight: 700; color: #f8fafc; }
QLabel#Subtitle, QLabel#Muted { color: #91a4bd; }
QLabel#SectionTitle { font-size: 12pt; font-weight: 650; color: #f8fafc; }
QLabel#Badge { border-radius: 10px; padding: 4px 11px; font-weight: 650; }
QLineEdit, QComboBox, QPlainTextEdit, QTableWidget {
  background: #0d1728; border: 1px solid #2a3b56; border-radius: 6px;
  padding: 7px; selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid #38bdf8; }
QComboBox::drop-down { border: 0; width: 26px; }
QPushButton { background: #1e293b; border: 1px solid #334862; border-radius: 6px; padding: 7px 13px; }
QPushButton:hover { background: #293b55; border-color: #4c6687; }
QPushButton:disabled { color: #5f7189; background: #152033; border-color: #243249; }
QPushButton#Primary { background: #2563eb; border-color: #3b82f6; color: white; font-weight: 650; }
QPushButton#Primary:hover { background: #1d4ed8; }
QPushButton#Danger { color: #fca5a5; }
QTabWidget::pane { border: 1px solid #253550; border-radius: 8px; top: -1px; }
QTabBar::tab { background: #101a2b; color: #91a4bd; padding: 10px 18px; border: 1px solid #253550; }
QTabBar::tab:selected { background: #17243a; color: #f8fafc; border-bottom-color: #38bdf8; }
QHeaderView::section { background: #17243a; color: #aebed2; border: 0; border-bottom: 1px solid #30425d; padding: 8px; }
QTableWidget { gridline-color: #22324a; alternate-background-color: #101a2b; }
QScrollBar:vertical { background: #0d1728; width: 12px; }
QScrollBar::handle:vertical { background: #344763; border-radius: 5px; min-height: 28px; }
"""


class LogEmitter(QObject):
    message = Signal(str)


class GuiLogHandler(logging.Handler):
    def __init__(self, emitter: LogEmitter) -> None:
        super().__init__()
        self._emitter = emitter
        self.setFormatter(logging.Formatter("%(asctime)s  %(levelname)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        self._emitter.message.emit(self.format(record))


class RouteDialog(QDialog):
    def __init__(self, discord_channels: list[dict[str, str]], mesh_targets: list[dict[str, str]], route: BridgeRoute | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit route" if route else "Add route")
        self.setMinimumWidth(520)
        self._route = route
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(12)
        self.discord_combo = QComboBox()
        self.discord_combo.setEditable(True)
        self.discord_combo.lineEdit().setPlaceholderText("Select a Discord channel or enter its numeric ID")
        for channel in discord_channels:
            self.discord_combo.addItem(f"{channel['guild_name']}  /  {channel['name']}", channel)
        self.target_combo = QComboBox()
        if not mesh_targets:
            self.target_combo.addItem(
                "Connect W7EWHPC to import MeshCore destinations",
                None,
            )
            self.target_combo.setEnabled(False)
        for target in mesh_targets:
            kind = {"channel": "Channel", "roomserver": "RoomServer", "contact": "Contact"}.get(target["type"], target["type"])
            self.target_combo.addItem(f"{kind}  ·  {target['name']}", target)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Only needed for password-protected RoomServers")
        self.enabled_check = QCheckBox("Route enabled")
        self.enabled_check.setChecked(True)
        form.addRow("Discord source", self.discord_combo)
        form.addRow("MeshCore destination", self.target_combo)
        form.addRow("RoomServer password", self.password_edit)
        form.addRow("", self.enabled_check)
        layout.addLayout(form)
        hint = QLabel("Messages use the configured command prefix. Bot and webhook messages are ignored to prevent loops.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if route:
            self._load_route(route, discord_channels, mesh_targets)
        self.save_button.setEnabled(self.target_combo.currentData() is not None)

    def _load_route(self, route: BridgeRoute, channels: list[dict[str, str]], targets: list[dict[str, str]]) -> None:
        channel_index = next((i for i, item in enumerate(channels) if item["id"] == route.discord_channel_id), -1)
        if channel_index < 0:
            item = {"id": route.discord_channel_id, "name": route.discord_channel_name or route.discord_channel_id, "guild_id": "", "guild_name": "Saved"}
            self.discord_combo.addItem(f"Saved  /  {item['name']}", item)
            channel_index = self.discord_combo.count() - 1
        self.discord_combo.setCurrentIndex(channel_index)
        target_index = next((i for i, item in enumerate(targets) if item["type"] == route.meshcore_target_type and (item["id"] == route.meshcore_target_id or item["name"] == route.meshcore_target_name)), -1)
        if target_index < 0:
            item = {"type": route.meshcore_target_type, "id": route.meshcore_target_id, "name": route.meshcore_target_name}
            self.target_combo.addItem(f"Saved  ·  {item['name']}", item)
            target_index = self.target_combo.count() - 1
        self.target_combo.setCurrentIndex(target_index)
        self.password_edit.setText(route.room_password)
        self.enabled_check.setChecked(route.enabled)

    def route(self) -> BridgeRoute | None:
        channel = self.discord_combo.currentData()
        target = self.target_combo.currentData()
        if channel is None:
            typed_id = self.discord_combo.currentText().strip()
            if not typed_id.isdigit():
                return None
            channel = {"id": typed_id, "name": typed_id}
        if target is None:
            return None
        return BridgeRoute(
            discord_channel_id=str(channel["id"]),
            discord_channel_name=str(channel.get("name", channel["id"])),
            meshcore_target_type=str(target["type"]),
            meshcore_target_id=str(target["id"]),
            meshcore_target_name=str(target["name"]),
            room_password=self.password_edit.text(),
            enabled=self.enabled_check.isChecked(),
        )


class MainWindow(QMainWindow):
    def __init__(self, meshcore_service: MeshCoreService | None = None, discord_bot_service: DiscordBotService | None = None) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1080, 760)
        self.setMinimumSize(900, 650)
        self.setStyleSheet(DARK_STYLESHEET)
        self._quitting = False
        self._shutdown_complete = False
        self._tray_notice_shown = False
        self._settings = load_settings()
        self._routes = list(self._settings.routes)
        self._discord_channels: list[dict[str, str]] = []
        self._mesh_targets: list[dict[str, str]] = []
        self._meshcore = meshcore_service or MeshCoreService()
        self._meshcore.set_webhook_url(self._settings.discord_webhook_url)
        self._discord_bot = discord_bot_service or DiscordBotService(self._forward_route_message)
        if hasattr(self._meshcore, "set_routes"):
            self._meshcore.set_routes(self._routes)
        if hasattr(self._meshcore, "set_route_sender") and hasattr(self._discord_bot, "send_meshcore_message"):
            self._meshcore.set_route_sender(self._discord_bot.send_meshcore_message)
        self._apply_allowlist()
        self._discord = DiscordWebhookTester()
        self._log_emitter = LogEmitter()
        self._log_handler = GuiLogHandler(self._log_emitter)
        self._build_ui()
        self._configure_system_tray()
        self._connect_signals()
        self._configure_logging()
        self.refresh_ports()
        self._refresh_route_table()
        self._set_mesh_state("disconnected", "Select W7EWHPC and connect")
        self._set_bot_state("disconnected", "Add routes, then start the bot")
        LOGGER.info("%s started. Settings: %s", APP_NAME, settings_path())

    def _configure_system_tray(self) -> None:
        icon = QIcon(sys.executable)
        if icon.isNull():
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon)

        self.tray_menu = QMenu()
        self.open_action = QAction(f"Open {APP_NAME}", self)
        self.exit_action = QAction("Exit", self)
        self.open_action.triggered.connect(self.show_from_tray)
        self.exit_action.triggered.connect(self.quit_application)
        self.tray_menu.addAction(self.open_action)
        self.tray_menu.addAction(self.exit_action)

        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip(APP_NAME)
        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        self._tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        if self._tray_available:
            self.tray_icon.show()

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self.show_from_tray()

    def show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _shutdown(self) -> None:
        if self._shutdown_complete:
            return
        self._shutdown_complete = True
        self.save_current_settings(False)
        self._discord_bot.close()
        self._meshcore.close()
        self.tray_icon.hide()
        logging.getLogger().removeHandler(self._log_handler)

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("Card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        return frame, layout

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(14)
        title = QLabel(APP_NAME)
        title.setObjectName("Title")
        root.addWidget(title)
        subtitle = QLabel("Two-way routing between Discord and the W7EWHPC MeshCore companion")
        subtitle.setObjectName("Subtitle")
        root.addWidget(subtitle)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_dashboard_tab()
        self._build_routes_tab()
        self._build_settings_tab()
        self._build_log_tab()
        self.setCentralWidget(central)

    def _build_dashboard_tab(self) -> None:
        tab = QWidget(); layout = QVBoxLayout(tab); layout.setContentsMargins(16, 16, 16, 16); layout.setSpacing(14)
        device, device_layout = self._card()
        heading = QHBoxLayout(); title = QLabel("MeshCore companion"); title.setObjectName("SectionTitle")
        self.status_badge = QLabel("Offline"); self.status_badge.setObjectName("Badge")
        heading.addWidget(title); heading.addStretch(); heading.addWidget(self.status_badge); device_layout.addLayout(heading)
        self.status_detail = QLabel(); self.status_detail.setObjectName("Muted"); device_layout.addWidget(self.status_detail)
        row = QHBoxLayout(); self.port_combo = QComboBox(); row.addWidget(self.port_combo, 1)
        self.refresh_button = QPushButton("Refresh ports"); row.addWidget(self.refresh_button); device_layout.addLayout(row)
        buttons = QHBoxLayout(); self.connect_button = QPushButton("Connect W7EWHPC"); self.connect_button.setObjectName("Primary")
        self.disconnect_button = QPushButton("Disconnect"); buttons.addWidget(self.connect_button); buttons.addWidget(self.disconnect_button); buttons.addStretch(); device_layout.addLayout(buttons)
        layout.addWidget(device)
        bot, bot_layout = self._card(); heading = QHBoxLayout(); title = QLabel("Discord bot"); title.setObjectName("SectionTitle")
        self.bot_status_badge = QLabel("Offline"); self.bot_status_badge.setObjectName("Badge")
        heading.addWidget(title); heading.addStretch(); heading.addWidget(self.bot_status_badge); bot_layout.addLayout(heading)
        self.bot_status_detail = QLabel(); self.bot_status_detail.setObjectName("Muted"); bot_layout.addWidget(self.bot_status_detail)
        buttons = QHBoxLayout(); self.start_bot_button = QPushButton("Start Discord bot"); self.start_bot_button.setObjectName("Primary")
        self.stop_bot_button = QPushButton("Stop bot"); buttons.addWidget(self.start_bot_button); buttons.addWidget(self.stop_bot_button); buttons.addStretch(); bot_layout.addLayout(buttons)
        layout.addWidget(bot)
        note = QLabel("Workflow: connect W7EWHPC, start the Discord bot, then send “!mesh message” in any enabled routed channel.")
        note.setObjectName("Muted"); note.setWordWrap(True); layout.addWidget(note); layout.addStretch()
        self.tabs.addTab(tab, "Dashboard")

    def _build_routes_tab(self) -> None:
        tab = QWidget(); layout = QVBoxLayout(tab); layout.setContentsMargins(16, 16, 16, 16); layout.setSpacing(10)
        heading = QHBoxLayout(); title = QLabel("Saved routes"); title.setObjectName("SectionTitle"); heading.addWidget(title); heading.addStretch()
        self.route_count_label = QLabel(); self.route_count_label.setObjectName("Muted"); heading.addWidget(self.route_count_label); layout.addLayout(heading)
        hint = QLabel("Each Discord channel maps independently to one MeshCore channel, RoomServer, or contact."); hint.setObjectName("Muted"); layout.addWidget(hint)
        self.routes_table = QTableWidget(0, 4); self.routes_table.setHorizontalHeaderLabels(["State", "Discord channel", "MeshCore destination", "Type"])
        self.routes_table.setAlternatingRowColors(True); self.routes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.routes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.routes_table.horizontalHeader(); header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents); header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch); header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch); header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.routes_table, 1)
        row = QHBoxLayout(); self.add_route_button = QPushButton("Add route"); self.add_route_button.setObjectName("Primary"); self.edit_route_button = QPushButton("Edit"); self.delete_route_button = QPushButton("Delete"); self.delete_route_button.setObjectName("Danger")
        self.save_routes_button = QPushButton("Save routes"); row.addWidget(self.add_route_button); row.addWidget(self.edit_route_button); row.addWidget(self.delete_route_button); row.addStretch(); row.addWidget(self.save_routes_button); layout.addLayout(row)
        self.tabs.addTab(tab, "Routes")

    def _build_settings_tab(self) -> None:
        tab = QWidget(); layout = QVBoxLayout(tab); layout.setContentsMargins(16, 16, 16, 16); layout.setSpacing(14)
        bot, bot_layout = self._card(); title = QLabel("Discord credentials"); title.setObjectName("SectionTitle"); bot_layout.addWidget(title)
        form = QFormLayout(); self.bot_token_edit = QLineEdit(self._settings.discord_bot_token); self.bot_token_edit.setEchoMode(QLineEdit.EchoMode.Password); self.bot_token_edit.setPlaceholderText("Discord bot token")
        self.command_prefix_edit = QLineEdit(self._settings.discord_command_prefix); self.command_prefix_edit.setMaximumWidth(180)
        self.show_bot_secrets_checkbox = QCheckBox("Show token"); form.addRow("Bot token", self.bot_token_edit); form.addRow("Command prefix", self.command_prefix_edit); form.addRow("", self.show_bot_secrets_checkbox); bot_layout.addLayout(form); layout.addWidget(bot)
        webhook, webhook_layout = self._card(); title = QLabel("Legacy webhook fallback"); title.setObjectName("SectionTitle"); webhook_layout.addWidget(title)
        hint = QLabel("Optional: unmatched incoming MeshCore messages can still use the existing webhook."); hint.setObjectName("Muted"); webhook_layout.addWidget(hint)
        self.webhook_edit = QLineEdit(self._settings.discord_webhook_url); self.webhook_edit.setEchoMode(QLineEdit.EchoMode.Password); self.webhook_edit.setPlaceholderText("https://discord.com/api/webhooks/…"); webhook_layout.addWidget(self.webhook_edit)
        row = QHBoxLayout(); self.show_webhook_checkbox = QCheckBox("Show URL"); self.test_webhook_button = QPushButton("Test webhook"); row.addWidget(self.show_webhook_checkbox); row.addStretch(); row.addWidget(self.test_webhook_button); webhook_layout.addLayout(row); layout.addWidget(webhook)
        auth, auth_layout = self._card(); title = QLabel("Command authorization"); title.setObjectName("SectionTitle"); auth_layout.addWidget(title)
        hint = QLabel("Deny by default: only these Discord snowflake IDs may send MeshCore commands. Usernames are ignored. Enable Developer Mode in Discord, then right-click a user or role and copy its ID.")
        hint.setObjectName("Muted"); hint.setWordWrap(True); auth_layout.addWidget(hint)
        self.allowlist_warning = QLabel(); self.allowlist_warning.setWordWrap(True); auth_layout.addWidget(self.allowlist_warning)
        form = QFormLayout()
        self.allowed_users_edit = QPlainTextEdit(format_id_list(self._settings.allowed_discord_user_ids))
        self.allowed_users_edit.setPlaceholderText("One Discord user ID per line")
        self.allowed_users_edit.setFixedHeight(90)
        self.allowed_roles_edit = QPlainTextEdit(format_id_list(self._settings.allowed_discord_role_ids))
        self.allowed_roles_edit.setPlaceholderText("One Discord role ID per line")
        self.allowed_roles_edit.setFixedHeight(90)
        form.addRow("Allowed user IDs", self.allowed_users_edit)
        form.addRow("Allowed role IDs", self.allowed_roles_edit)
        auth_layout.addLayout(form); layout.addWidget(auth)
        row = QHBoxLayout(); row.addStretch(); self.save_button = QPushButton("Save settings"); self.save_button.setObjectName("Primary"); row.addWidget(self.save_button); layout.addLayout(row); layout.addStretch()
        self.tabs.addTab(tab, "Settings")
        self.channel_id_edit = QLineEdit(self._settings.discord_channel_id)
        self.destination_edit = QLineEdit(self._settings.meshcore_destination_name)
        self.room_password_edit = QLineEdit(self._settings.meshcore_room_password)
        self._refresh_allowlist_warning()

    def _build_log_tab(self) -> None:
        tab = QWidget(); layout = QVBoxLayout(tab); layout.setContentsMargins(16, 16, 16, 16)
        self.log_view = QPlainTextEdit(); self.log_view.setReadOnly(True); self.log_view.document().setMaximumBlockCount(1000); layout.addWidget(self.log_view)
        self.tabs.addTab(tab, "Activity")

    def _connect_signals(self) -> None:
        self.refresh_button.clicked.connect(self.refresh_ports); self.connect_button.clicked.connect(self.connect_meshcore); self.disconnect_button.clicked.connect(self._meshcore.disconnect)
        self.start_bot_button.clicked.connect(self.start_discord_bot); self.stop_bot_button.clicked.connect(self._discord_bot.stop)
        self.save_button.clicked.connect(self.save_current_settings); self.save_routes_button.clicked.connect(self.save_current_settings)
        self.add_route_button.clicked.connect(self.add_route); self.edit_route_button.clicked.connect(self.edit_route); self.delete_route_button.clicked.connect(self.delete_route); self.routes_table.doubleClicked.connect(self.edit_route)
        self.show_webhook_checkbox.toggled.connect(lambda shown: self.webhook_edit.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password))
        self.show_bot_secrets_checkbox.toggled.connect(lambda shown: self.bot_token_edit.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password))
        self.test_webhook_button.clicked.connect(self.test_webhook); self._discord.finished.connect(self._webhook_finished)
        self.allowed_users_edit.textChanged.connect(self._refresh_allowlist_warning)
        self.allowed_roles_edit.textChanged.connect(self._refresh_allowlist_warning)
        self._meshcore.state_changed.connect(self._set_mesh_state); self._discord_bot.state_changed.connect(self._set_bot_state)
        if hasattr(self._meshcore, "targets_changed"): self._meshcore.targets_changed.connect(self._set_mesh_targets)
        if hasattr(self._discord_bot, "channels_changed"): self._discord_bot.channels_changed.connect(self._set_discord_channels)
        self._log_emitter.message.connect(self._append_log)

    def _configure_logging(self) -> None:
        logging.getLogger().addHandler(self._log_handler); logging.getLogger().setLevel(logging.INFO)

    def refresh_ports(self) -> None:
        selected = self.current_port() or self._settings.com_port; self.port_combo.clear()
        for port in sorted(list_ports.comports(), key=lambda item: item.device): self.port_combo.addItem(f"{port.device}  ·  {port.description}", port.device)
        index = self.port_combo.findData(selected)
        if index >= 0: self.port_combo.setCurrentIndex(index)

    def current_port(self) -> str:
        return str(self.port_combo.currentData() or "")

    def connect_meshcore(self) -> None:
        port = self.current_port()
        if not port: QMessageBox.warning(self, APP_NAME, "Select the W7EWHPC COM port first."); return
        self.save_current_settings(False); self._meshcore.connect_port(port)

    def _set_mesh_targets(self, targets: object) -> None:
        self._mesh_targets = list(targets) if isinstance(targets, list) else []
        LOGGER.info("Imported %d MeshCore destinations.", len(self._mesh_targets))

    def _set_discord_channels(self, channels: object) -> None:
        self._discord_channels = list(channels) if isinstance(channels, list) else []
        LOGGER.info("Imported %d Discord text channels.", len(self._discord_channels))

    def add_route(self) -> None:
        if not self._discord_channels and not self.channel_id_edit.text().strip():
            QMessageBox.information(self, APP_NAME, "Start the Discord bot once to import channels, or enter a numeric channel ID in the route dialog.")
        dialog = RouteDialog(self._discord_channels, self._mesh_targets, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        route = dialog.route()
        if route is None: QMessageBox.warning(self, APP_NAME, "Select both a Discord channel and a MeshCore destination."); return
        if any(item.discord_channel_id == route.discord_channel_id for item in self._routes): QMessageBox.warning(self, APP_NAME, "That Discord channel already has a saved route."); return
        self._routes.append(route); self._refresh_route_table(); self.save_current_settings(False)
        if hasattr(self._discord_bot, "set_routes"): self._discord_bot.set_routes(self._routes)

    def edit_route(self, *_args: object) -> None:
        row = self.routes_table.currentRow()
        if row < 0: return
        dialog = RouteDialog(self._discord_channels, self._mesh_targets, self._routes[row], self)
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        route = dialog.route()
        if route is None: QMessageBox.warning(self, APP_NAME, "Select both endpoints."); return
        if any(i != row and item.discord_channel_id == route.discord_channel_id for i, item in enumerate(self._routes)): QMessageBox.warning(self, APP_NAME, "That Discord channel already has a saved route."); return
        self._routes[row] = route; self._refresh_route_table(); self.save_current_settings(False)
        if hasattr(self._discord_bot, "set_routes"): self._discord_bot.set_routes(self._routes)

    def delete_route(self) -> None:
        row = self.routes_table.currentRow()
        if row < 0: return
        del self._routes[row]; self._refresh_route_table(); self.save_current_settings(False)
        if hasattr(self._discord_bot, "set_routes"): self._discord_bot.set_routes(self._routes)

    def _refresh_route_table(self) -> None:
        self.routes_table.setRowCount(len(self._routes))
        for row, route in enumerate(self._routes):
            values = ["Enabled" if route.enabled else "Paused", route.discord_channel_name or route.discord_channel_id, route.meshcore_target_name, {"channel": "Channel", "roomserver": "RoomServer", "contact": "Contact"}.get(route.meshcore_target_type, route.meshcore_target_type)]
            for column, value in enumerate(values): self.routes_table.setItem(row, column, QTableWidgetItem(value))
        self.route_count_label.setText(f"{len(self._routes)} route{'s' if len(self._routes) != 1 else ''}")

    def _current_settings(self) -> AppSettings:
        return replace(
            self._settings,
            com_port=self.current_port(),
            discord_webhook_url=self.webhook_edit.text().strip(),
            discord_bot_token=self.bot_token_edit.text().strip(),
            discord_channel_id=self.channel_id_edit.text().strip(),
            meshcore_destination_name=self.destination_edit.text().strip(),
            meshcore_room_password=self.room_password_edit.text(),
            discord_command_prefix=self.command_prefix_edit.text().strip() or "!mesh",
            routes=list(self._routes),
            allowed_discord_user_ids=parse_id_list(self.allowed_users_edit.toPlainText()),
            allowed_discord_role_ids=parse_id_list(self.allowed_roles_edit.toPlainText()),
        )

    def _apply_allowlist(self) -> None:
        if hasattr(self._discord_bot, "set_allowlist"):
            self._discord_bot.set_allowlist(
                parse_id_list(self.allowed_users_edit.toPlainText())
                if hasattr(self, "allowed_users_edit")
                else self._settings.allowed_discord_user_ids,
                parse_id_list(self.allowed_roles_edit.toPlainText())
                if hasattr(self, "allowed_roles_edit")
                else self._settings.allowed_discord_role_ids,
            )

    def _refresh_allowlist_warning(self) -> None:
        users = parse_id_list(self.allowed_users_edit.toPlainText())
        roles = parse_id_list(self.allowed_roles_edit.toPlainText())
        if users or roles:
            self.allowlist_warning.setText(
                f"{len(users)} user ID(s) and {len(roles)} role ID(s) may send MeshCore commands."
            )
            self.allowlist_warning.setStyleSheet("color: #6ee7b7;")
        else:
            self.allowlist_warning.setText(
                "No IDs configured — all !mesh commands are denied."
            )
            self.allowlist_warning.setStyleSheet("color: #fda4af;")

    def save_current_settings(self, show_confirmation: bool = True) -> None:
        self._settings = self._current_settings(); save_settings(self._settings); self._meshcore.set_webhook_url(self._settings.discord_webhook_url)
        if hasattr(self._meshcore, "set_routes"): self._meshcore.set_routes(self._routes)
        if hasattr(self._discord_bot, "set_routes"): self._discord_bot.set_routes(self._routes)
        self._apply_allowlist()
        if show_confirmation: QMessageBox.information(self, APP_NAME, "Settings and routes saved.")

    def start_discord_bot(self) -> None:
        self.save_current_settings(False)
        enabled = [route for route in self._routes if route.enabled]
        channel_id = enabled[0].discord_channel_id if enabled else self._settings.discord_channel_id
        if hasattr(self._discord_bot, "set_routes"): self._discord_bot.set_routes(self._routes)
        self._apply_allowlist()
        self._discord_bot.start(self._settings.discord_bot_token, channel_id, self._settings.discord_command_prefix)

    def _forward_route_message(self, route: BridgeRoute, text: str) -> str:
        return self._meshcore.send_route_from_discord(route, text)

    def test_webhook(self) -> None:
        url = self.webhook_edit.text().strip()
        if not self._discord.is_valid_webhook_url(url): QMessageBox.warning(self, APP_NAME, "Enter a valid Discord webhook URL."); return
        self._discord.test(url)

    def _webhook_finished(self, ok: bool, detail: str) -> None:
        (QMessageBox.information if ok else QMessageBox.warning)(self, APP_NAME, detail)

    def _set_badge(self, badge: QLabel, state: str, connected_text: str = "Online") -> None:
        colors = {"connected": (connected_text, "#123d32", "#6ee7b7"), "connecting": ("Connecting", "#493b17", "#fde68a"), "disconnecting": ("Stopping", "#493b17", "#fde68a"), "error": ("Error", "#4c1d2b", "#fda4af"), "disconnected": ("Offline", "#263349", "#a5b4c8")}
        text, background, foreground = colors.get(state, colors["error"]); badge.setText(text); badge.setStyleSheet(f"background:{background};color:{foreground};border-radius:10px;padding:4px 11px;font-weight:650;")

    def _set_mesh_state(self, state: str, detail: str) -> None:
        self._set_badge(self.status_badge, state); self.status_detail.setText(detail); connected = state == "connected"; busy = state in {"connecting", "disconnecting"}; self.connect_button.setEnabled(not connected and not busy); self.disconnect_button.setEnabled(connected); self.port_combo.setEnabled(not connected and not busy); self.refresh_button.setEnabled(not connected and not busy)

    def _set_bot_state(self, state: str, detail: str) -> None:
        self._set_badge(self.bot_status_badge, state); self.bot_status_detail.setText(detail); connected = state == "connected"; busy = state == "connecting"; self.start_bot_button.setEnabled(not connected and not busy); self.stop_bot_button.setEnabled(connected or busy)

    def _append_log(self, message: str) -> None:
        self.log_view.appendPlainText(message); bar = self.log_view.verticalScrollBar(); bar.setValue(bar.maximum())

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._tray_available and not self._quitting:
            self.save_current_settings(False)
            self.hide()
            event.ignore()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                self.tray_icon.showMessage(
                    APP_NAME,
                    "The bridge is still running. Use the tray icon to reopen or exit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return
        self._shutdown()
        event.accept()
