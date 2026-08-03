from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from typing import Any

import discord
from PySide6.QtCore import QObject, Signal

from .settings import BridgeRoute

LOGGER = logging.getLogger(__name__)


class DiscordMessageRouter:
    def __init__(
        self,
        channel_id: int,
        command_prefix: str,
        forward_message: Callable[..., str],
        routes_provider: Callable[[], list[BridgeRoute]] | None = None,
    ) -> None:
        self._channel_id = channel_id
        self._command_prefix = command_prefix
        self._forward_message = forward_message
        self._routes_provider = routes_provider

    async def handle(self, message: Any) -> None:
        if message.author.bot or message.webhook_id is not None:
            return
        route = None
        if self._routes_provider is not None:
            channel_id = str(message.channel.id)
            route = next(
                (
                    candidate
                    for candidate in self._routes_provider()
                    if candidate.enabled
                    and candidate.discord_channel_id == channel_id
                ),
                None,
            )
            if route is None:
                return
        elif int(message.channel.id) != self._channel_id:
            return
        if not message.content.startswith(self._command_prefix):
            return
        remainder = message.content[len(self._command_prefix) :]
        if remainder and not remainder[0].isspace():
            return
        command_text = remainder.strip()
        if not command_text:
            await message.reply(
                f"Usage: `{self._command_prefix} message to send`",
                mention_author=False,
            )
            return
        try:
            if route is None:
                result = await asyncio.to_thread(self._forward_message, command_text)
            else:
                result = await asyncio.to_thread(
                    self._forward_message, route, command_text
                )
        except Exception as exc:
            LOGGER.error("Discord-to-MeshCore send failed: %s", exc)
            await message.reply(f"❌ {str(exc)[:300]}", mention_author=False)
            return
        await message.reply(f"✅ {result}", mention_author=False)


class DiscordBotService(QObject):
    state_changed = Signal(str, str)
    channels_changed = Signal(object)

    def __init__(
        self,
        forward_message: Callable[..., str],
        client_factory: Callable[..., Any] = discord.Client,
    ) -> None:
        super().__init__()
        self._forward_message = forward_message
        self._client_factory = client_factory
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client: Any | None = None
        self._bot_token = ""
        self._channel_id = 0
        self._command_prefix = "!mesh"
        self._routes: list[BridgeRoute] = []
        self._stopping = False

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_routes(self, routes: list[BridgeRoute]) -> None:
        self._routes = list(routes)

    def start(
        self,
        bot_token: str,
        channel_id: str,
        command_prefix: str,
    ) -> bool:
        token = bot_token.strip()
        prefix = command_prefix.strip()
        if not token:
            self.state_changed.emit("error", "Discord bot token is required.")
            return False
        if channel_id.strip() and not channel_id.strip().isdigit():
            self.state_changed.emit("error", "Discord channel ID must be a number.")
            return False
        if not prefix or any(character.isspace() for character in prefix):
            self.state_changed.emit(
                "error", "Discord command prefix must not contain spaces."
            )
            return False
        if self.is_running:
            return False

        self._bot_token = token
        self._channel_id = int(channel_id.strip() or "0")
        self._command_prefix = prefix
        self._stopping = False
        self.state_changed.emit("connecting", "Connecting Discord bot...")
        self._thread = threading.Thread(
            target=self._thread_main,
            name="discord-bot",
            daemon=True,
        )
        self._thread.start()
        return True

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        intents = discord.Intents.default()
        intents.message_content = True
        client = self._client_factory(intents=intents)
        self._client = client
        router = DiscordMessageRouter(
            channel_id=self._channel_id,
            command_prefix=self._command_prefix,
            forward_message=self._forward_message,
            routes_provider=lambda: self._routes,
        )

        @client.event
        async def on_ready() -> None:
            LOGGER.info(
                "Discord bot connected as %s; watching channel %s for %s commands.",
                client.user,
                self._channel_id,
                self._command_prefix,
            )
            self.state_changed.emit(
                "connected",
                f"Connected as {client.user} — command: {self._command_prefix} message",
            )
            self.channels_changed.emit(self._collect_channels(client))

        @client.event
        async def on_message(message: Any) -> None:
            await router.handle(message)

        had_error = False
        try:
            loop.run_until_complete(client.start(self._bot_token))
        except discord.LoginFailure:
            had_error = True
            LOGGER.error("Discord rejected the configured bot token.")
            self.state_changed.emit("error", "Discord rejected the bot token.")
        except Exception as exc:
            had_error = True
            LOGGER.exception("Discord bot stopped with an error")
            self.state_changed.emit("error", f"Discord bot error: {exc}")
        finally:
            self._bot_token = ""
            self._client = None
            self._loop = None
            loop.close()
            if not self._stopping and not had_error:
                self.state_changed.emit("disconnected", "Discord bot stopped.")

    def stop(self) -> None:
        thread = self._thread
        if thread is None:
            return
        self._stopping = True
        loop, client = self._loop, self._client
        if loop is not None and client is not None and loop.is_running():
            future = asyncio.run_coroutine_threadsafe(client.close(), loop)
            try:
                future.result(timeout=10)
            except Exception:
                LOGGER.exception("Error while stopping Discord bot")
        thread.join(timeout=12)
        self._thread = None
        self.state_changed.emit("disconnected", "Discord bot disconnected.")

    def send_meshcore_message(self, route: BridgeRoute, text: str) -> str:
        loop, client = self._loop, self._client
        if loop is None or client is None or not loop.is_running():
            raise ConnectionError("Discord bot is not connected.")
        future = asyncio.run_coroutine_threadsafe(
            self._send_to_channel(client, route, text), loop
        )
        return future.result(timeout=30)

    @staticmethod
    async def _send_to_channel(client: Any, route: BridgeRoute, text: str) -> str:
        channel_id = int(route.discord_channel_id)
        channel = client.get_channel(channel_id)
        if channel is None:
            channel = await client.fetch_channel(channel_id)
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        return f"Forwarded to {route.discord_channel_name or route.discord_channel_id}."

    @staticmethod
    def _collect_channels(client: Any) -> list[dict[str, str]]:
        channels: list[dict[str, str]] = []
        for guild in getattr(client, "guilds", []):
            member = getattr(guild, "me", None)
            for channel in getattr(guild, "text_channels", []):
                if member is not None:
                    permissions = channel.permissions_for(member)
                    if not permissions.view_channel:
                        continue
                channels.append(
                    {
                        "id": str(channel.id),
                        "name": f"#{channel.name}",
                        "guild_id": str(guild.id),
                        "guild_name": str(guild.name),
                    }
                )
        return sorted(
            channels,
            key=lambda item: (item["guild_name"].casefold(), item["name"].casefold()),
        )

    def close(self) -> None:
        self.stop()
