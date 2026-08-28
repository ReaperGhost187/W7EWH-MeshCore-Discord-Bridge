from __future__ import annotations

import asyncio
import threading
import time
import unittest
from types import SimpleNamespace

import discord
from PySide6.QtCore import QCoreApplication

from w7ewh_bridge.command_policy import CommandRateLimiter
from w7ewh_bridge.discord_bot_service import DiscordBotService, DiscordMessageRouter
from w7ewh_bridge.settings import BridgeRoute

AUTHORIZED_USER_ID = "111222333"


def _router(
    forward_message,
    **kwargs: object,
) -> DiscordMessageRouter:
    options: dict[str, object] = {
        "channel_id": 123456789012345678,
        "command_prefix": "!mesh",
        "forward_message": forward_message,
        "allowlist_provider": lambda: ({AUTHORIZED_USER_ID}, set()),
    }
    options.update(kwargs)
    return DiscordMessageRouter(**options)


class FakeMessage:
    def __init__(
        self,
        content: str,
        channel_id: int = 123456789012345678,
        author_is_bot: bool = False,
        webhook_id: int | None = None,
        author_id: int = 111222333,
        role_ids: list[int] | None = None,
    ) -> None:
        self.content = content
        self.channel = SimpleNamespace(id=channel_id)
        self.author = SimpleNamespace(
            bot=author_is_bot,
            id=author_id,
            roles=[SimpleNamespace(id=role_id) for role_id in (role_ids or [])],
        )
        self.webhook_id = webhook_id
        self.guild = None
        self.replies: list[tuple[str, bool]] = []

    async def reply(self, text: str, mention_author: bool) -> None:
        self.replies.append((text, mention_author))


class FakeDiscordClient:
    def __init__(self, **_kwargs: object) -> None:
        self.user = SimpleNamespace(name="W7EWH MeshCore Bridge")
        self.started = threading.Event()
        self.closed = threading.Event()
        self.token = ""
        self._stop_event: asyncio.Event | None = None

    def event(self, callback: object) -> object:
        setattr(self, callback.__name__, callback)
        return callback

    async def start(self, token: str) -> None:
        self.token = token
        self._stop_event = asyncio.Event()
        self.started.set()
        await self.on_ready()
        await self._stop_event.wait()

    async def close(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        self.closed.set()


class RejectingDiscordClient(FakeDiscordClient):
    async def start(self, token: str) -> None:
        self.started.set()
        raise discord.LoginFailure("invalid token")


class DiscordMessageRouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_prefixed_channel_message_is_forwarded_to_meshcore(self) -> None:
        forwarded: list[str] = []
        router = _router(
            lambda text: forwarded.append(text) or "Sent to room.",
        )
        message = FakeMessage("!mesh Hello Olive Branch")

        await router.handle(message)

        self.assertEqual(forwarded, ["Hello Olive Branch"])
        self.assertEqual(message.replies, [("✅ Sent to room.", False)])

    async def test_untrusted_or_unaddressed_messages_are_ignored(self) -> None:
        ignored_messages = [
            FakeMessage("!mesh bot", author_is_bot=True),
            FakeMessage("!mesh webhook", webhook_id=42),
            FakeMessage("!mesh wrong channel", channel_id=999),
            FakeMessage("!meshroom is a different word"),
            FakeMessage("ordinary Discord conversation"),
        ]

        for message in ignored_messages:
            with self.subTest(content=message.content):
                forwarded: list[str] = []
                router = _router(
                    lambda text: forwarded.append(text) or "sent",
                )

                await router.handle(message)

                self.assertEqual(forwarded, [])
                self.assertEqual(message.replies, [])

    async def test_empty_command_gets_usage_reply(self) -> None:
        forwarded: list[str] = []
        router = _router(
            lambda text: forwarded.append(text) or "sent",
        )
        message = FakeMessage("!mesh")

        await router.handle(message)

        self.assertEqual(forwarded, [])
        self.assertEqual(
            message.replies,
            [("Usage: `!mesh message to send`", False)],
        )

    async def test_meshcore_send_error_is_reported_in_discord(self) -> None:
        def fail_to_send(_text: str) -> str:
            raise ConnectionError("W7EWHPC is not connected.")

        router = _router(fail_to_send)
        message = FakeMessage("!mesh Are you there?")

        await router.handle(message)

        self.assertEqual(
            message.replies,
            [("❌ W7EWHPC is not connected.", False)],
        )

    async def test_multiple_routes_select_target_by_discord_channel(self) -> None:
        routes = [
            BridgeRoute(
                discord_channel_id="123456789012345678",
                discord_channel_name="#public",
                meshcore_target_type="channel",
                meshcore_target_id="0",
                meshcore_target_name="#public",
            ),
            BridgeRoute(
                discord_channel_id="999",
                discord_channel_name="#olive-branch",
                meshcore_target_type="roomserver",
                meshcore_target_id="ab" * 32,
                meshcore_target_name="The Olive Branch",
            ),
        ]
        forwarded: list[tuple[BridgeRoute, str]] = []
        router = _router(
            lambda route, text: forwarded.append((route, text)) or "sent",
            channel_id=0,
            routes_provider=lambda: routes,
        )

        await router.handle(FakeMessage("!mesh CQ"))

        self.assertEqual(forwarded, [(routes[0], "CQ")])

    async def test_empty_allowlist_denies_prefixed_commands(self) -> None:
        forwarded: list[str] = []
        router = _router(
            lambda text: forwarded.append(text) or "sent",
            allowlist_provider=lambda: (set(), set()),
        )
        message = FakeMessage("!mesh Hello")

        await router.handle(message)

        self.assertEqual(forwarded, [])
        self.assertEqual(
            message.replies,
            [("❌ You are not authorized to send MeshCore messages.", False)],
        )

    async def test_matching_role_id_authorizes_sender(self) -> None:
        forwarded: list[str] = []
        router = _router(
            lambda text: forwarded.append(text) or "sent",
            allowlist_provider=lambda: (set(), {"555"}),
        )
        message = FakeMessage("!mesh Hello", author_id=999, role_ids=[555])

        await router.handle(message)

        self.assertEqual(forwarded, ["Hello"])

    async def test_rate_limit_blocks_repeat_sends_before_forwarding(self) -> None:
        clock = {"now": 10.0}

        def now() -> float:
            return clock["now"]

        forwarded: list[str] = []
        router = _router(
            lambda text: forwarded.append(text) or "sent",
            rate_limiter=CommandRateLimiter(
                user_seconds=5,
                route_seconds=3,
                global_seconds=2,
                clock=now,
            ),
        )

        first = FakeMessage("!mesh first")
        second = FakeMessage("!mesh second")
        await router.handle(first)
        await router.handle(second)

        self.assertEqual(forwarded, ["first"])
        self.assertEqual(
            second.replies,
            [
                (
                    "⏳ Please wait 5 seconds before sending another MeshCore message.",
                    False,
                )
            ],
        )


class DiscordBotServiceTests(unittest.TestCase):
    def test_discord_text_channel_import_uses_visible_guild_channels(self) -> None:
        class Channel:
            def __init__(self, channel_id: int, name: str, visible: bool) -> None:
                self.id = channel_id
                self.name = name
                self.visible = visible

            def permissions_for(self, _member: object) -> SimpleNamespace:
                return SimpleNamespace(view_channel=self.visible)

        guild = SimpleNamespace(
            id=55,
            name="W7EWH Server",
            me=object(),
            text_channels=[
                Channel(100, "public", True),
                Channel(200, "private", False),
            ],
        )

        channels = DiscordBotService._collect_channels(
            SimpleNamespace(guilds=[guild])
        )

        self.assertEqual(
            channels,
            [
                {
                    "id": "100",
                    "name": "#public",
                    "guild_id": "55",
                    "guild_name": "W7EWH Server",
                }
            ],
        )

    def test_start_connects_client_and_stop_closes_it(self) -> None:
        client = FakeDiscordClient()
        service = DiscordBotService(
            forward_message=lambda text: f"sent {text}",
            client_factory=lambda **_kwargs: client,
        )

        started = service.start(
            bot_token="secret-token",
            channel_id="123456789012345678",
            command_prefix="!mesh",
        )
        self.assertTrue(started)
        self.assertTrue(client.started.wait(timeout=3))
        self.assertEqual(client.token, "secret-token")

        service.stop()

        self.assertTrue(client.closed.wait(timeout=3))
        self.assertFalse(service.is_running)

    def test_rejected_token_leaves_visible_error_state(self) -> None:
        app = QCoreApplication.instance() or QCoreApplication(["test-discord-bot"])
        client = RejectingDiscordClient()
        states: list[tuple[str, str]] = []
        service = DiscordBotService(
            forward_message=lambda text: f"sent {text}",
            client_factory=lambda **_kwargs: client,
        )
        service.state_changed.connect(lambda state, detail: states.append((state, detail)))

        service.start("invalid-token", "123456789012345678", "!mesh")
        self.assertTrue(client.started.wait(timeout=3))
        deadline = time.monotonic() + 3
        while service.is_running and time.monotonic() < deadline:
            time.sleep(0.01)
        app.processEvents()

        self.assertEqual(states[-1], ("error", "Discord rejected the bot token."))

    def test_service_routes_messages_from_multiple_saved_channels(self) -> None:
        client = FakeDiscordClient()
        forwarded: list[tuple[BridgeRoute, str]] = []
        route = BridgeRoute(
            discord_channel_id="123456789012345678",
            discord_channel_name="#public",
            meshcore_target_type="channel",
            meshcore_target_id="0",
            meshcore_target_name="#public",
        )
        service = DiscordBotService(
            forward_message=lambda selected, text: forwarded.append((selected, text))
            or "sent",
            client_factory=lambda **_kwargs: client,
        )
        service.set_routes([route])
        service.set_allowlist([AUTHORIZED_USER_ID], [])
        service.start("secret-token", "123456789012345678", "!mesh")
        self.assertTrue(client.started.wait(timeout=3))
        try:
            future = asyncio.run_coroutine_threadsafe(
                client.on_message(FakeMessage("!mesh CQ")),
                service._loop,
            )
            future.result(timeout=3)
        finally:
            service.stop()

        self.assertEqual(forwarded, [(route, "CQ")])


if __name__ == "__main__":
    unittest.main()
