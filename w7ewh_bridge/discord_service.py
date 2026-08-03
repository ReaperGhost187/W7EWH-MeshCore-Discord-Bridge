from __future__ import annotations

import threading
from urllib.parse import urlparse

import requests
from PySide6.QtCore import QObject, Signal


class DiscordWebhookTester(QObject):
    finished = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self._thread: threading.Thread | None = None

    @staticmethod
    def is_valid_webhook_url(url: str) -> bool:
        parsed = urlparse(url.strip())
        allowed_hosts = {
            "discord.com",
            "www.discord.com",
            "discordapp.com",
            "www.discordapp.com",
            "canary.discord.com",
            "ptb.discord.com",
        }
        return (
            parsed.scheme == "https"
            and parsed.hostname in allowed_hosts
            and parsed.path.startswith("/api/webhooks/")
        )

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def test(self, webhook_url: str) -> bool:
        if self.is_running:
            return False

        self._thread = threading.Thread(
            target=self._run_test,
            args=(webhook_url.strip(),),
            name="discord-webhook-test",
            daemon=True,
        )
        self._thread.start()
        return True

    def _run_test(self, webhook_url: str) -> None:
        try:
            response = requests.post(
                webhook_url,
                json={
                    "content": (
                        "W7EWH MeshCore Discord Bridge webhook test succeeded. "
                        "Companion: W7EWHPC"
                    )
                },
                timeout=15,
            )
            if response.status_code in (200, 204):
                self.finished.emit(True, "Discord accepted the webhook test message.")
                return

            detail = response.text.strip().replace("\n", " ")[:240]
            suffix = f" Response: {detail}" if detail else ""
            self.finished.emit(
                False,
                f"Discord returned HTTP {response.status_code}.{suffix}",
            )
        except requests.RequestException as exc:
            self.finished.emit(False, f"Webhook request failed: {exc}")
