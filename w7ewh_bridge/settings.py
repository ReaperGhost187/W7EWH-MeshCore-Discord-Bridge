from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_FOLDER_NAME = "W7EWH MeshCore Discord Bridge"


@dataclass
class BridgeRoute:
    discord_channel_id: str
    discord_channel_name: str
    meshcore_target_type: str
    meshcore_target_id: str
    meshcore_target_name: str
    room_password: str = ""
    enabled: bool = True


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


def settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / APP_FOLDER_NAME / "settings.json"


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

    routes = []
    raw_routes = data.get("routes", [])
    if isinstance(raw_routes, list):
        for raw_route in raw_routes:
            if not isinstance(raw_route, dict):
                continue
            routes.append(
                BridgeRoute(
                    discord_channel_id=str(raw_route.get("discord_channel_id", "")),
                    discord_channel_name=str(raw_route.get("discord_channel_name", "")),
                    meshcore_target_type=str(
                        raw_route.get("meshcore_target_type", "contact")
                    ),
                    meshcore_target_id=str(raw_route.get("meshcore_target_id", "")),
                    meshcore_target_name=str(raw_route.get("meshcore_target_name", "")),
                    room_password=str(raw_route.get("room_password", "")),
                    enabled=raw_route.get("enabled", True) is not False,
                )
            )

    legacy_channel_id = str(data.get("discord_channel_id", "")).strip()
    legacy_target_name = str(data.get("meshcore_destination_name", "")).strip()
    legacy_password = str(data.get("meshcore_room_password", ""))
    if not routes and legacy_channel_id and legacy_target_name:
        routes.append(
            BridgeRoute(
                discord_channel_id=legacy_channel_id,
                discord_channel_name="",
                meshcore_target_type="roomserver" if legacy_password else "contact",
                meshcore_target_id="",
                meshcore_target_name=legacy_target_name,
                room_password=legacy_password,
            )
        )

    return AppSettings(
        com_port=str(data.get("com_port", "")),
        discord_webhook_url=str(data.get("discord_webhook_url", "")),
        discord_bot_token=str(data.get("discord_bot_token", "")),
        discord_channel_id=str(data.get("discord_channel_id", "")),
        meshcore_destination_name=str(
            data.get("meshcore_destination_name", "The Olive Branch")
        ),
        meshcore_room_password=str(data.get("meshcore_room_password", "")),
        discord_command_prefix=str(data.get("discord_command_prefix", "!mesh")),
        routes=routes,
    )


def save_settings(settings: AppSettings) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(asdict(settings), indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)
    return path
