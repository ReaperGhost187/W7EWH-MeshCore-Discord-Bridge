from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from meshcore import EventType

from w7ewh_bridge.message_bridge import DiscordWebhookSender
from w7ewh_bridge.meshcore_service import MeshCoreService
from w7ewh_bridge.settings import BridgeRoute


class FakeCommands:
    def __init__(self) -> None:
        self.send_login_sync = AsyncMock(
            return_value=SimpleNamespace(type=EventType.LOGIN_SUCCESS)
        )
        self.send_msg_with_retry = AsyncMock(
            return_value=SimpleNamespace(type=EventType.MSG_SENT)
        )
        self.send_chan_msg = AsyncMock(
            return_value=SimpleNamespace(type=EventType.OK)
        )
        self.get_channel = AsyncMock(side_effect=self._get_channel)
        self.send_device_query = AsyncMock(
            return_value=SimpleNamespace(
                type=EventType.DEVICE_INFO,
                payload={"max_channels": 4},
            )
        )

    @staticmethod
    async def _get_channel(index: int) -> SimpleNamespace:
        names = {0: "public", 2: "hamradio"}
        if index in names:
            return SimpleNamespace(
                type=EventType.CHANNEL_INFO,
                payload={"channel_idx": index, "channel_name": names[index]},
            )
        return SimpleNamespace(type=EventType.ERROR, payload={})


class FakeConnectedMeshCore:
    is_connected = True
    self_info = {"name": "W7EWHPC"}

    def __init__(self) -> None:
        self.subscriptions: dict[EventType, object] = {}
        self.commands = FakeCommands()
        self.contacts = {
            "ab" * 32: {
                "public_key": "ab" * 32,
                "adv_name": "The Olive Branch",
                "type": 3,
            },
            "cd" * 32: {
                "public_key": "cd" * 32,
                "adv_name": "W7EWH Handheld",
                "type": 1,
            },
        }

    async def ensure_contacts(self) -> None:
        return None

    def subscribe(self, event_type: EventType, callback: object) -> EventType:
        self.subscriptions[event_type] = callback
        return event_type

    async def start_auto_message_fetching(self) -> None:
        return None

    def get_contact_by_key_prefix(self, _prefix: str) -> None:
        return None

    def get_contact_by_name(self, name: str) -> dict[str, str] | None:
        if name.casefold() == "the olive branch":
            return {
                "adv_name": "The Olive Branch",
                "public_key": "ab" * 32,
            }
        return None

    async def disconnect(self) -> None:
        return None


class FakeResponse:
    status_code = 204
    text = ""


class RecordingPost:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __call__(self, url: str, **kwargs: object) -> FakeResponse:
        self.calls.append((url, kwargs))
        return FakeResponse()


class RecordingMessageBridge:
    def __init__(self) -> None:
        self.attached_to: object | None = None

    async def attach(self, meshcore: object) -> None:
        self.attached_to = meshcore


class MeshCoreServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_connect_attaches_incoming_message_bridge(self) -> None:
        meshcore = FakeConnectedMeshCore()
        bridge = RecordingMessageBridge()
        create_serial = AsyncMock(return_value=meshcore)

        with patch(
            "w7ewh_bridge.meshcore_service.MeshCore.create_serial",
            new=create_serial,
        ):
            service = MeshCoreService(message_bridge=bridge)
            try:
                await service._connect("COM9")
            finally:
                service.close()

        self.assertIs(bridge.attached_to, meshcore)

    async def test_connect_emits_discovered_meshcore_targets(self) -> None:
        meshcore = FakeConnectedMeshCore()
        bridge = RecordingMessageBridge()
        discovered: list[list[dict[str, str]]] = []
        with patch(
            "w7ewh_bridge.meshcore_service.MeshCore.create_serial",
            new=AsyncMock(return_value=meshcore),
        ):
            service = MeshCoreService(message_bridge=bridge)
            service.targets_changed.connect(discovered.append)
            try:
                await service._connect("COM9")
            finally:
                service.close()

        self.assertTrue(discovered)
        self.assertIn(
            {"type": "channel", "id": "0", "name": "#public"},
            discovered[-1],
        )

    async def test_configured_webhook_is_used_by_connected_forwarder(self) -> None:
        meshcore = FakeConnectedMeshCore()
        post = RecordingPost()
        create_serial = AsyncMock(return_value=meshcore)

        with patch(
            "w7ewh_bridge.meshcore_service.MeshCore.create_serial",
            new=create_serial,
        ):
            service = MeshCoreService(
                webhook_sender=DiscordWebhookSender(post=post)
            )
            service.set_webhook_url(
                "https://discord.com/api/webhooks/456/bridge-token"
            )
            try:
                await service._connect("COM9")
                callback = meshcore.subscriptions[EventType.CHANNEL_MSG_RECV]
                await callback(
                    SimpleNamespace(payload={"channel_idx": 1, "text": "On air"})
                )
            finally:
                service.close()

        self.assertEqual(
            post.calls[0][0],
            "https://discord.com/api/webhooks/456/bridge-token",
        )

    async def test_roomserver_message_logs_in_and_sends_with_retry(self) -> None:
        meshcore = FakeConnectedMeshCore()
        service = MeshCoreService()
        service._meshcore = meshcore
        try:
            result = await service._send_to_contact(
                "The Olive Branch",
                "Hello from Discord",
                "room-password",
            )
        finally:
            service.close()

        contact = meshcore.get_contact_by_name("The Olive Branch")
        meshcore.commands.send_login_sync.assert_awaited_once_with(
            contact,
            "room-password",
            timeout=12,
            min_timeout=5,
        )
        meshcore.commands.send_msg_with_retry.assert_awaited_once_with(
            contact,
            "Hello from Discord",
            min_timeout=5,
        )
        self.assertEqual(result, "Sent to The Olive Branch via W7EWHPC.")

    async def test_discord_callback_schedules_send_on_meshcore_loop(self) -> None:
        meshcore = FakeConnectedMeshCore()
        service = MeshCoreService()
        service._meshcore = meshcore
        try:
            result = service.send_from_discord(
                "Hello from Discord",
                "The Olive Branch",
                "room-password",
            )
        finally:
            service.close()

        self.assertEqual(result, "Sent to The Olive Branch via W7EWHPC.")

    async def test_channel_route_uses_official_channel_send(self) -> None:
        meshcore = FakeConnectedMeshCore()
        service = MeshCoreService()
        service._meshcore = meshcore
        route = BridgeRoute(
            discord_channel_id="100",
            discord_channel_name="#public",
            meshcore_target_type="channel",
            meshcore_target_id="2",
            meshcore_target_name="#hamradio",
        )
        try:
            result = await service._send_to_route(route, "CQ from Discord")
        finally:
            service.close()

        meshcore.commands.send_chan_msg.assert_awaited_once_with(2, "CQ from Discord")
        self.assertEqual(result, "Sent to #hamradio via W7EWHPC.")

    async def test_discovery_imports_channels_contacts_and_roomservers(self) -> None:
        meshcore = FakeConnectedMeshCore()
        service = MeshCoreService()
        service._meshcore = meshcore
        try:
            targets = await service._discover_targets()
        finally:
            service.close()

        self.assertIn(
            {"type": "channel", "id": "0", "name": "#public"}, targets
        )
        self.assertIn(
            {"type": "channel", "id": "2", "name": "#hamradio"}, targets
        )
        self.assertIn(
            {
                "type": "roomserver",
                "id": "ab" * 32,
                "name": "The Olive Branch",
            },
            targets,
        )
        self.assertIn(
            {
                "type": "contact",
                "id": "cd" * 32,
                "name": "W7EWH Handheld",
            },
            targets,
        )
        meshcore.commands.send_device_query.assert_awaited_once_with()
        self.assertEqual(meshcore.commands.get_channel.await_count, 4)

    async def test_discovery_falls_back_when_device_query_fails(self) -> None:
        meshcore = FakeConnectedMeshCore()
        meshcore.commands.send_device_query = AsyncMock(
            side_effect=RuntimeError("companion query failed")
        )
        service = MeshCoreService()
        service._meshcore = meshcore
        try:
            targets = await service._discover_targets()
        finally:
            service.close()

        self.assertTrue(any(target["type"] == "channel" for target in targets))
        self.assertEqual(
            meshcore.commands.get_channel.await_count,
            MeshCoreService.LEGACY_CHANNEL_SCAN_LIMIT,
        )


if __name__ == "__main__":
    unittest.main()
