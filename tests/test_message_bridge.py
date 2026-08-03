from __future__ import annotations

import unittest
from types import SimpleNamespace

from meshcore import EventType

from w7ewh_bridge.message_bridge import DiscordWebhookSender, IncomingMessageBridge
from w7ewh_bridge.settings import BridgeRoute


class FakeResponse:
    status_code = 204
    text = ""


class RecordingPost:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __call__(self, url: str, **kwargs: object) -> FakeResponse:
        self.calls.append((url, kwargs))
        return FakeResponse()


class FakeMeshCore:
    def __init__(self) -> None:
        self.contacts_loaded = False
        self.auto_fetch_started = False
        self.subscriptions: dict[EventType, object] = {}

    async def ensure_contacts(self) -> None:
        self.contacts_loaded = True

    def subscribe(self, event_type: EventType, callback: object) -> EventType:
        self.subscriptions[event_type] = callback
        return event_type

    async def start_auto_message_fetching(self) -> None:
        self.auto_fetch_started = True

    def get_contact_by_key_prefix(self, _prefix: str) -> None:
        return None


class IncomingMessageBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_contact_message_is_forwarded_to_discord(self) -> None:
        post = RecordingPost()
        sender = DiscordWebhookSender(post=post)
        bridge = IncomingMessageBridge(
            webhook_url_provider=lambda: "https://discord.com/api/webhooks/123/token",
            sender=sender,
        )
        event = SimpleNamespace(
            payload={"pubkey_prefix": "a1b2c3", "text": "Hello from MeshCore"}
        )

        await bridge.forward_contact(
            event,
            contact_lookup=lambda _prefix: {"adv_name": "W7EWH RoomServer"},
        )

        self.assertEqual(len(post.calls), 1)
        url, kwargs = post.calls[0]
        self.assertEqual(url, "https://discord.com/api/webhooks/123/token")
        self.assertEqual(kwargs["timeout"], 15)
        self.assertEqual(
            kwargs["json"],
            {
                "content": (
                    "**MeshCore direct message**\n"
                    "**From:** W7EWH RoomServer\n"
                    "Hello from MeshCore"
                ),
                "allowed_mentions": {"parse": []},
                "username": "W7EWHPC MeshCore",
            },
        )

    async def test_channel_message_is_forwarded_to_discord(self) -> None:
        post = RecordingPost()
        bridge = IncomingMessageBridge(
            webhook_url_provider=lambda: "https://discord.com/api/webhooks/123/token",
            sender=DiscordWebhookSender(post=post),
        )
        event = SimpleNamespace(
            payload={"channel_idx": 2, "text": "Weather net starts now"}
        )

        await bridge.forward_channel(event)

        self.assertEqual(len(post.calls), 1)
        _, kwargs = post.calls[0]
        self.assertEqual(
            kwargs["json"]["content"],
            "**MeshCore channel message**\n**Channel:** 2\nWeather net starts now",
        )

    async def test_attach_subscribes_and_starts_official_message_fetching(self) -> None:
        meshcore = FakeMeshCore()
        bridge = IncomingMessageBridge(
            webhook_url_provider=lambda: "https://discord.com/api/webhooks/123/token",
            sender=DiscordWebhookSender(post=RecordingPost()),
        )

        await bridge.attach(meshcore)

        self.assertTrue(meshcore.contacts_loaded)
        self.assertTrue(meshcore.auto_fetch_started)
        self.assertIn(EventType.CONTACT_MSG_RECV, meshcore.subscriptions)
        self.assertIn(EventType.CHANNEL_MSG_RECV, meshcore.subscriptions)

    async def test_message_is_skipped_when_webhook_is_not_configured(self) -> None:
        post = RecordingPost()
        bridge = IncomingMessageBridge(
            webhook_url_provider=lambda: "",
            sender=DiscordWebhookSender(post=post),
        )
        event = SimpleNamespace(
            payload={"pubkey_prefix": "a1b2c3", "text": "No destination yet"}
        )

        await bridge.forward_contact(event, contact_lookup=lambda _prefix: None)

        self.assertEqual(post.calls, [])

    async def test_channel_message_uses_matching_saved_route_before_webhook(self) -> None:
        post = RecordingPost()
        route = BridgeRoute(
            discord_channel_id="100",
            discord_channel_name="#hamradio",
            meshcore_target_type="channel",
            meshcore_target_id="2",
            meshcore_target_name="#hamradio",
        )
        routed: list[tuple[BridgeRoute, str]] = []
        bridge = IncomingMessageBridge(
            webhook_url_provider=lambda: "https://discord.com/api/webhooks/123/token",
            sender=DiscordWebhookSender(post=post),
            routes_provider=lambda: [route],
            route_sender=lambda selected, text: routed.append((selected, text)),
        )

        await bridge.forward_channel(
            SimpleNamespace(payload={"channel_idx": 2, "text": "Net starts now"})
        )

        self.assertEqual(post.calls, [])
        self.assertEqual(routed, [(route, "**MeshCore #hamradio**\nNet starts now")])


if __name__ == "__main__":
    unittest.main()
