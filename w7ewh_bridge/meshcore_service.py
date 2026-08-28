from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import QObject, Signal
from meshcore import EventType, MeshCore

from .message_bridge import DiscordWebhookSender, IncomingMessageBridge
from .settings import BridgeRoute

LOGGER = logging.getLogger(__name__)


class MeshCoreService(QObject):
    """Runs the official async MeshCore client on a dedicated event-loop thread."""

    state_changed = Signal(str, str)
    targets_changed = Signal(object)

    LEGACY_CHANNEL_SCAN_LIMIT = 8
    MAX_CHANNEL_SCAN_LIMIT = 64

    def __init__(
        self,
        message_bridge: Any | None = None,
        webhook_sender: DiscordWebhookSender | None = None,
    ) -> None:
        super().__init__()
        self._loop = asyncio.new_event_loop()
        self._loop_ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_event_loop,
            name="meshcore-event-loop",
            daemon=True,
        )
        self._meshcore: MeshCore | None = None
        self._operation: Future[Any] | None = None
        self._closing = False
        self._webhook_url = ""
        self._routes: list[BridgeRoute] = []
        self._route_sender: Any | None = None
        self._message_bridge = message_bridge or IncomingMessageBridge(
            webhook_url_provider=lambda: self._webhook_url,
            sender=webhook_sender or DiscordWebhookSender(),
            routes_provider=lambda: self._routes,
            route_sender=self._send_route_to_discord,
        )
        self._thread.start()
        self._loop_ready.wait(timeout=5)

    def set_webhook_url(self, webhook_url: str) -> None:
        self._webhook_url = webhook_url.strip()

    def set_routes(self, routes: list[BridgeRoute]) -> None:
        self._routes = list(routes)

    def set_route_sender(self, sender: Any) -> None:
        self._route_sender = sender

    def _send_route_to_discord(self, route: BridgeRoute, text: str) -> Any:
        if self._route_sender is None:
            raise ConnectionError("Discord bot is not available for routed messages.")
        return self._route_sender(route, text)

    def _run_event_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop_ready.set()
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(
                asyncio.gather(*pending, return_exceptions=True)
            )
        self._loop.close()

    def connect_port(self, port: str) -> bool:
        if self._closing or not port or self._operation_active():
            return False
        self.state_changed.emit("connecting", f"Connecting to W7EWHPC on {port}...")
        self._operation = asyncio.run_coroutine_threadsafe(
            self._connect(port), self._loop
        )
        return True

    def disconnect(self) -> bool:
        if self._closing or self._operation_active():
            return False
        self.state_changed.emit("disconnecting", "Disconnecting...")
        self._operation = asyncio.run_coroutine_threadsafe(
            self._disconnect(emit_state=True), self._loop
        )
        return True

    def _operation_active(self) -> bool:
        return self._operation is not None and not self._operation.done()

    def send_from_discord(
        self,
        text: str,
        contact_name: str,
        room_password: str,
    ) -> str:
        if self._closing:
            raise RuntimeError("The MeshCore service is closing.")
        future = asyncio.run_coroutine_threadsafe(
            self._send_to_contact(contact_name, text, room_password),
            self._loop,
        )
        return future.result(timeout=45)

    def send_route_from_discord(self, route: BridgeRoute, text: str) -> str:
        if self._closing:
            raise RuntimeError("The MeshCore service is closing.")
        future = asyncio.run_coroutine_threadsafe(
            self._send_to_route(route, text.strip()),
            self._loop,
        )
        return future.result(timeout=60)

    async def _send_to_contact(
        self,
        contact_name: str,
        text: str,
        room_password: str,
        contact_id: str = "",
    ) -> str:
        meshcore = self._meshcore
        if meshcore is None or not meshcore.is_connected:
            raise ConnectionError("W7EWHPC is not connected.")

        await meshcore.ensure_contacts()
        contact = (
            meshcore.get_contact_by_key_prefix(contact_id)
            if contact_id
            else None
        )
        if contact is None:
            contact = meshcore.get_contact_by_name(contact_name.strip())
        if contact is None:
            raise LookupError(
                f"MeshCore contact '{contact_name.strip()}' was not found."
            )

        password = room_password.strip()
        if password:
            login_result = await meshcore.commands.send_login_sync(
                contact,
                password,
                timeout=12,
                min_timeout=5,
            )
            if login_result is None or login_result.type != EventType.LOGIN_SUCCESS:
                raise PermissionError(
                    f"Login to MeshCore contact '{contact_name.strip()}' failed."
                )

        send_result = await meshcore.commands.send_msg_with_retry(
            contact,
            text,
            min_timeout=5,
        )
        if send_result is None or send_result.type == EventType.ERROR:
            raise RuntimeError(
                f"MeshCore did not acknowledge the message to '{contact_name.strip()}'."
            )

        LOGGER.info("Sent Discord command to MeshCore contact %s.", contact_name.strip())
        return f"Sent to {contact_name.strip()} via W7EWHPC."

    async def _send_to_route(self, route: BridgeRoute, text: str) -> str:
        meshcore = self._meshcore
        if meshcore is None or not meshcore.is_connected:
            raise ConnectionError("W7EWHPC is not connected.")

        if route.meshcore_target_type == "channel":
            try:
                channel_index = int(route.meshcore_target_id)
            except ValueError as exc:
                raise ValueError("The MeshCore channel index is invalid.") from exc
            result = await meshcore.commands.send_chan_msg(channel_index, text)
            if result is None or result.type == EventType.ERROR:
                raise RuntimeError(
                    f"MeshCore rejected the message to '{route.meshcore_target_name}'."
                )
            LOGGER.info(
                "Sent Discord message to MeshCore channel %s.",
                route.meshcore_target_name,
            )
            return f"Sent to {route.meshcore_target_name} via W7EWHPC."

        return await self._send_to_contact(
            route.meshcore_target_name,
            text,
            route.room_password,
            route.meshcore_target_id,
        )

    async def _discover_targets(self) -> list[dict[str, str]]:
        meshcore = self._meshcore
        if meshcore is None or not meshcore.is_connected:
            raise ConnectionError("W7EWHPC is not connected.")

        targets: list[dict[str, str]] = []
        channel_count = self.LEGACY_CHANNEL_SCAN_LIMIT
        try:
            device_info = await meshcore.commands.send_device_query()
        except Exception as exc:
            LOGGER.warning(
                "Could not query MeshCore channel capacity; scanning %d legacy slots: %s",
                channel_count,
                exc,
            )
            device_info = None
        if device_info is not None and device_info.type == EventType.DEVICE_INFO:
            try:
                reported_count = int(device_info.payload.get("max_channels", 0))
            except (TypeError, ValueError):
                reported_count = 0
            if reported_count > 0:
                channel_count = min(reported_count, self.MAX_CHANNEL_SCAN_LIMIT)

        for channel_index in range(channel_count):
            result = await meshcore.commands.get_channel(channel_index)
            if result is None or result.type != EventType.CHANNEL_INFO:
                continue
            name = str(result.payload.get("channel_name", "")).strip()
            if name:
                targets.append(
                    {
                        "type": "channel",
                        "id": str(channel_index),
                        "name": name if name.startswith("#") else f"#{name}",
                    }
                )

        await meshcore.ensure_contacts()
        for key, contact in meshcore.contacts.items():
            name = str(contact.get("adv_name", "")).strip()
            if not name:
                continue
            contact_id = str(contact.get("public_key", key))
            contact_type = contact.get("type", contact.get("adv_type"))
            is_roomserver = contact_type == 3 or str(contact_type).casefold() in {
                "room",
                "roomserver",
            }
            targets.append(
                {
                    "type": "roomserver" if is_roomserver else "contact",
                    "id": contact_id,
                    "name": name,
                }
            )

        order = {"channel": 0, "roomserver": 1, "contact": 2}
        return sorted(
            targets,
            key=lambda target: (
                order.get(target["type"], 9),
                target["name"].casefold(),
            ),
        )

    async def _connect(self, port: str) -> None:
        try:
            if self._meshcore is not None:
                await self._disconnect(emit_state=False)

            meshcore = await MeshCore.create_serial(
                port=port,
                baudrate=115200,
                default_timeout=10.0,
                auto_reconnect=False,
            )
            if meshcore is None or not meshcore.is_connected:
                if meshcore is not None:
                    await meshcore.disconnect()
                raise ConnectionError(
                    "The official MeshCore companion handshake did not complete."
                )

            self._meshcore = meshcore
            await self._message_bridge.attach(meshcore)
            targets = await self._discover_targets()
            self.targets_changed.emit(targets)
            self_info = meshcore.self_info if isinstance(meshcore.self_info, dict) else {}
            device_name = self._device_name(self_info)
            detail = f"Connected on {port}"
            if device_name:
                detail += f" ({device_name})"
                if device_name.casefold() != "w7ewhpc":
                    LOGGER.warning(
                        "Connected companion identifies as %s; expected W7EWHPC.",
                        device_name,
                    )
            else:
                detail += " (companion name not reported)"

            if self._webhook_url:
                detail += " — forwarding incoming messages to Discord"
            else:
                detail += " — Discord webhook not configured"

            LOGGER.info(
                "%s using the official MeshCore serial client; incoming message "
                "forwarding is active.",
                detail,
            )
            self.state_changed.emit("connected", detail)
        except Exception as exc:
            LOGGER.exception("MeshCore connection failed on %s", port)
            self._meshcore = None
            self.state_changed.emit("error", f"Connection failed: {exc}")

    @staticmethod
    def _device_name(self_info: dict[str, Any]) -> str:
        for key in ("name", "adv_name", "node_name"):
            value = self_info.get(key)
            if value:
                return str(value)
        return ""

    async def _disconnect(self, emit_state: bool) -> None:
        meshcore, self._meshcore = self._meshcore, None
        try:
            if meshcore is not None:
                await meshcore.disconnect()
            LOGGER.info("MeshCore companion disconnected.")
            if emit_state:
                self.state_changed.emit("disconnected", "Disconnected")
        except Exception as exc:
            LOGGER.exception("MeshCore disconnect failed")
            if emit_state:
                self.state_changed.emit("error", f"Disconnect failed: {exc}")

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._disconnect(emit_state=False), self._loop
            )
            future.result(timeout=8)
        except Exception:
            LOGGER.exception("Error while closing the MeshCore service")
        finally:
            if self._loop.is_running():
                self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
