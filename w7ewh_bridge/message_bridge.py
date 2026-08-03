from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import requests
from meshcore import EventType

from .settings import BridgeRoute

LOGGER = logging.getLogger(__name__)


class DiscordWebhookSender:
    def __init__(self, post: Callable[..., Any] = requests.post) -> None:
        self._post = post

    def send(self, webhook_url: str, content: str) -> None:
        response = self._post(
            webhook_url,
            json={
                "content": content,
                "allowed_mentions": {"parse": []},
                "username": "W7EWHPC MeshCore",
            },
            timeout=15,
        )
        if response.status_code not in (200, 204):
            detail = response.text.strip().replace("\n", " ")[:240]
            suffix = f" Response: {detail}" if detail else ""
            raise RuntimeError(
                f"Discord returned HTTP {response.status_code}.{suffix}"
            )


class IncomingMessageBridge:
    def __init__(
        self,
        webhook_url_provider: Callable[[], str],
        sender: DiscordWebhookSender,
        routes_provider: Callable[[], list[BridgeRoute]] | None = None,
        route_sender: Callable[[BridgeRoute, str], Any] | None = None,
    ) -> None:
        self._webhook_url_provider = webhook_url_provider
        self._sender = sender
        self._routes_provider = routes_provider
        self._route_sender = route_sender

    async def attach(self, meshcore: Any) -> None:
        await meshcore.ensure_contacts()

        async def on_contact(event: Any) -> None:
            await self.forward_contact(event, meshcore.get_contact_by_key_prefix)

        async def on_channel(event: Any) -> None:
            await self.forward_channel(event)

        meshcore.subscribe(EventType.CONTACT_MSG_RECV, on_contact)
        meshcore.subscribe(EventType.CHANNEL_MSG_RECV, on_channel)
        await meshcore.start_auto_message_fetching()

    async def forward_contact(
        self,
        event: Any,
        contact_lookup: Callable[[str], dict[str, Any] | None],
    ) -> None:
        payload = event.payload
        prefix = str(payload.get("pubkey_prefix", "unknown"))
        contact = contact_lookup(prefix)
        sender_name = str(contact.get("adv_name")) if contact else prefix
        content = (
            "**MeshCore direct message**\n"
            f"**From:** {sender_name}\n"
            f"{payload.get('text', '')}"
        )
        route = None
        if self._routes_provider is not None:
            contact_id = str(contact.get("public_key", "")) if contact else ""
            route = next(
                (
                    candidate
                    for candidate in self._routes_provider()
                    if candidate.enabled
                    and candidate.meshcore_target_type in {"contact", "roomserver"}
                    and (
                        (contact_id and candidate.meshcore_target_id == contact_id)
                        or candidate.meshcore_target_name.casefold()
                        == sender_name.casefold()
                    )
                ),
                None,
            )
        if route is not None and self._route_sender is not None:
            await asyncio.to_thread(self._route_sender, route, content)
            LOGGER.info(
                "Forwarded MeshCore contact %s to routed Discord channel %s.",
                sender_name,
                route.discord_channel_name or route.discord_channel_id,
            )
            return
        webhook_url = self._webhook_url_provider().strip()
        if not webhook_url:
            LOGGER.warning(
                "Received a MeshCore direct message from %s, but no Discord "
                "webhook is configured.",
                sender_name,
            )
            return
        LOGGER.info("Received MeshCore direct message from %s.", sender_name)
        await asyncio.to_thread(
            self._sender.send,
            webhook_url,
            content,
        )
        LOGGER.info("Forwarded MeshCore direct message to Discord.")

    async def forward_channel(self, event: Any) -> None:
        payload = event.payload
        channel_id = str(payload.get("channel_idx", "unknown"))
        route = None
        if self._routes_provider is not None:
            route = next(
                (
                    candidate
                    for candidate in self._routes_provider()
                    if candidate.enabled
                    and candidate.meshcore_target_type == "channel"
                    and candidate.meshcore_target_id == channel_id
                ),
                None,
            )
        if route is not None and self._route_sender is not None:
            content = f"**MeshCore {route.meshcore_target_name}**\n{payload.get('text', '')}"
            await asyncio.to_thread(self._route_sender, route, content)
            LOGGER.info(
                "Forwarded MeshCore channel %s to routed Discord channel %s.",
                route.meshcore_target_name,
                route.discord_channel_name or route.discord_channel_id,
            )
            return
        content = (
            "**MeshCore channel message**\n"
            f"**Channel:** {payload.get('channel_idx', 'unknown')}\n"
            f"{payload.get('text', '')}"
        )
        webhook_url = self._webhook_url_provider().strip()
        if not webhook_url:
            LOGGER.warning(
                "Received a MeshCore channel message on channel %s, but no "
                "Discord webhook is configured.",
                payload.get("channel_idx", "unknown"),
            )
            return
        LOGGER.info(
            "Received MeshCore channel message on channel %s.",
            payload.get("channel_idx", "unknown"),
        )
        await asyncio.to_thread(
            self._sender.send,
            webhook_url,
            content,
        )
        LOGGER.info("Forwarded MeshCore channel message to Discord.")
