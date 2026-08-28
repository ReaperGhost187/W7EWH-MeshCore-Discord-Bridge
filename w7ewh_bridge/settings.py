from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .secret_protection import dump_secret, unwrap_secret

APP_FOLDER_NAME = "W7EWH MeshCore Discord Bridge"
LOGGER = logging.getLogger(__name__)

_SECRET_SETTING_KEYS = (
    "discord_webhook_url",
    "discord_bot_token",
    "meshcore_room_password",
)


@dataclass
class BridgeRoute:
    discord_channel_id: str
    discord_channel_name: str
    meshcore_target_type: str
    meshcore_target_id: str
    meshcore_target_name: str
    room_password: str = ""
    enabled: bool = True
    _preserved_room_password: Any = field(
        default=None, repr=False, compare=False
    )


@dataclass
class AppSettings:
    com_port: str = ""
    discord_webhook_url: str = ""
    discord_bot_token: str = ""
    discord_channel_id: str = ""
    meshcore_destination_name: str = "The Olive Branch"
    meshcore_room_password: str = ""
    discord_command_prefix: str = "!mesh"
    routes: list[BridgeRoute] = field(default_factory=list)
    allowed_discord_user_ids: list[str] = field(default_factory=list)
    allowed_discord_role_ids: list[str] = field(default_factory=list)
    _preserved_encrypted: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )


def settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / APP_FOLDER_NAME / "settings.json"


def parse_id_list(text: str) -> list[str]:
    """Parse Discord snowflake IDs from spaces, commas, or newlines."""
    ids: list[str] = []
    seen: set[str] = set()
    for raw in text.replace(",", " ").replace(";", " ").split():
        value = raw.strip()
        if value.isdigit() and value not in seen:
            seen.add(value)
            ids.append(value)
    return ids


def format_id_list(ids: list[str]) -> str:
    return "\n".join(parse_id_list("\n".join(ids)))


def load_settings() -> AppSettings:
    path = settings_path()
    if not path.exists():
        return AppSettings()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppSettings()

    if not isinstance(data, dict):
        return AppSettings()

    preserved: dict[str, Any] = {}
    needs_migration = False
    secrets: dict[str, str] = {}
    for key in _SECRET_SETTING_KEYS:
        plaintext, preserved_value, migrate = unwrap_secret(data.get(key, ""))
        secrets[key] = plaintext
        if preserved_value is not None:
            preserved[key] = preserved_value
        needs_migration = needs_migration or migrate

    routes = []
    raw_routes = data.get("routes", [])
    if isinstance(raw_routes, list):
        for raw_route in raw_routes:
            if not isinstance(raw_route, dict):
                continue
            password, preserved_password, migrate_password = unwrap_secret(
                raw_route.get("room_password", "")
            )
            needs_migration = needs_migration or migrate_password
            routes.append(
                BridgeRoute(
                    discord_channel_id=str(raw_route.get("discord_channel_id", "")),
                    discord_channel_name=str(raw_route.get("discord_channel_name", "")),
                    meshcore_target_type=str(
                        raw_route.get("meshcore_target_type", "contact")
                    ),
                    meshcore_target_id=str(raw_route.get("meshcore_target_id", "")),
                    meshcore_target_name=str(raw_route.get("meshcore_target_name", "")),
                    room_password=password,
                    enabled=raw_route.get("enabled", True) is not False,
                    _preserved_room_password=preserved_password,
                )
            )

    legacy_channel_id = str(data.get("discord_channel_id", "")).strip()
    legacy_target_name = str(data.get("meshcore_destination_name", "")).strip()
    legacy_password = secrets["meshcore_room_password"]
    if not routes and legacy_channel_id and legacy_target_name:
        routes.append(
            BridgeRoute(
                discord_channel_id=legacy_channel_id,
                discord_channel_name="",
                meshcore_target_type="roomserver" if legacy_password else "contact",
                meshcore_target_id="",
                meshcore_target_name=legacy_target_name,
                room_password=legacy_password,
                _preserved_room_password=preserved.get("meshcore_room_password"),
            )
        )

    settings = AppSettings(
        com_port=str(data.get("com_port", "")),
        discord_webhook_url=secrets["discord_webhook_url"],
        discord_bot_token=secrets["discord_bot_token"],
        discord_channel_id=str(data.get("discord_channel_id", "")),
        meshcore_destination_name=str(
            data.get("meshcore_destination_name", "The Olive Branch")
        ),
        meshcore_room_password=secrets["meshcore_room_password"],
        discord_command_prefix=str(data.get("discord_command_prefix", "!mesh")),
        routes=routes,
        allowed_discord_user_ids=_load_id_list(data.get("allowed_discord_user_ids")),
        allowed_discord_role_ids=_load_id_list(data.get("allowed_discord_role_ids")),
        _preserved_encrypted=preserved,
    )
    if needs_migration:
        try:
            save_settings(settings)
            LOGGER.info("Migrated plaintext secrets in %s to protected storage.", path)
        except OSError:
            LOGGER.warning("Could not rewrite settings after secret migration.")
    return settings


def save_settings(settings: AppSettings) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _settings_to_payload(settings)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)
    return path


def _load_id_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return parse_id_list(" ".join(str(item) for item in value))
    if isinstance(value, str):
        return parse_id_list(value)
    return []


def _settings_to_payload(settings: AppSettings) -> dict[str, Any]:
    preserved = settings._preserved_encrypted
    return {
        "com_port": settings.com_port,
        "discord_webhook_url": dump_secret(
            settings.discord_webhook_url, preserved.get("discord_webhook_url")
        ),
        "discord_bot_token": dump_secret(
            settings.discord_bot_token, preserved.get("discord_bot_token")
        ),
        "discord_channel_id": settings.discord_channel_id,
        "meshcore_destination_name": settings.meshcore_destination_name,
        "meshcore_room_password": dump_secret(
            settings.meshcore_room_password,
            preserved.get("meshcore_room_password"),
        ),
        "discord_command_prefix": settings.discord_command_prefix,
        "allowed_discord_user_ids": parse_id_list(
            " ".join(settings.allowed_discord_user_ids)
        ),
        "allowed_discord_role_ids": parse_id_list(
            " ".join(settings.allowed_discord_role_ids)
        ),
        "routes": [_route_to_payload(route) for route in settings.routes],
    }


def _route_to_payload(route: BridgeRoute) -> dict[str, Any]:
    return {
        "discord_channel_id": route.discord_channel_id,
        "discord_channel_name": route.discord_channel_name,
        "meshcore_target_type": route.meshcore_target_type,
        "meshcore_target_id": route.meshcore_target_id,
        "meshcore_target_name": route.meshcore_target_name,
        "room_password": dump_secret(
            route.room_password, route._preserved_room_password
        ),
        "enabled": route.enabled,
    }
