# W7EWH MeshCore Discord Bridge

A focused Windows desktop application that connects to the dedicated **W7EWHPC** Heltec V3 MeshCore serial companion and bridges messages in both directions between MeshCore and Discord.

## Install and first startup

1. Run `release\W7EWH-MeshCore-Discord-Bridge-Setup-1.1.0.exe`.
2. Accept the default per-user installation folder. A Start-menu shortcut is created; a desktop shortcut is optional.
3. Connect the W7EWHPC Heltec V3 by USB with MeshCore **Companion** firmware running.
4. Open the application, choose W7EWHPC's COM port, and click **Connect W7EWHPC**.
5. Open **Settings**, paste the Discord bot token, keep the command prefix as `!mesh`, and save.
6. Click **Start Discord bot**. On connection, the application imports every Discord text channel the bot can view.
7. The MeshCore connection imports configured channels (for example `#public` and `#hamradio`), contacts, and RoomServers.
8. Open **Routes**, click **Add route**, and select one Discord channel and one MeshCore destination. Enter a RoomServer password only when that destination requires one.
9. Add as many independent routes as needed, then send `!mesh Hello from Discord` in any enabled routed Discord channel.

## Every later startup

Launch **W7EWH MeshCore Discord Bridge** from the Start menu. Connect W7EWHPC and start the Discord bot. Python is not required on an installed computer.

Developers can still use `Start-W7EWH-Bridge.bat`. Build the executable and installer with `Build-Windows-Installer.bat`.

## Saved settings

The selected COM port, Discord credentials, command prefix, optional webhook, and all saved routes are stored locally in:

`%LOCALAPPDATA%\W7EWH MeshCore Discord Bridge\settings.json`

Webhook URLs, bot tokens, and RoomServer passwords are not written to the application log. The local settings file is **not encrypted**, so protect access to your Windows account. Never send the bot token to another person or commit the settings file to source control. Reset the token in the Discord Developer Portal if it is exposed.

Release builds run `build_tools/verify_release_clean.py` before and after packaging. The check compares build inputs and artifacts against locally configured credentials without printing those values, and also rejects embedded Discord webhook or bot-token patterns.

## Current bridge behavior

### System tray operation

Closing the main window keeps the bridge running in the Windows system tray, so active MeshCore and Discord connections continue operating. Click or double-click the tray icon to reopen the window. Right-click it and choose **Exit** to stop the bridge completely. If Windows does not provide a system tray, closing the window exits normally instead of leaving an inaccessible background process.

- Clean dark-themed PySide6 Windows GUI with Dashboard, Routes, Settings, and Activity tabs
- COM-port discovery and refresh
- MeshCore serial connect/disconnect at 115200 baud using the official `meshcore` Python package
- Connection status and GUI logs
- Local COM-port and webhook settings
- Discord webhook test
- Incoming MeshCore contact/direct messages forwarded to Discord
- Incoming MeshCore channel messages forwarded to Discord
- Official MeshCore contact lookup and automatic pending-message fetching
- Discord bot gateway connection using `discord.py`
- Discord server/text-channel discovery through the connected bot
- MeshCore channel, contact, and RoomServer discovery through official companion APIs
- Multiple persistent routes, each mapping one Discord channel to one MeshCore channel/contact/RoomServer
- Route creation, editing, enabling/disabling, and deletion
- Discord channel filtering and configurable `!mesh` command prefix
- Official MeshCore channel sends and contact/RoomServer sends
- Optional official RoomServer login before sending
- Delivery acknowledgement or failure reply in Discord
- Loop prevention: bot-authored messages, webhook messages, unrouted channels, and ordinary unprefixed conversation are ignored
- Standalone Windows executable, Start-menu shortcut, optional desktop shortcut, and uninstaller

For MeshCore → Discord, the bridge subscribes to the official `EventType.CONTACT_MSG_RECV` and `EventType.CHANNEL_MSG_RECV` events and enables `start_auto_message_fetching()` after connection.

For Discord → MeshCore, the bot looks up the enabled route by Discord channel ID and accepts messages beginning with the configured prefix. Channels use `send_chan_msg()`; contacts and RoomServers use official contact lookup and `send_msg_with_retry()`, with `send_login_sync()` when a RoomServer password is configured. The application does not manually decode the serial protocol.

## Daily operating sequence

1. Start the installed **W7EWH MeshCore Discord Bridge** application.
2. Select W7EWHPC's COM port and click **Connect to W7EWHPC**.
3. Wait for the MeshCore status to show **Connected**.
4. Click **Start Discord Bot**.
5. Wait for the bot status to show **Connected**.
6. In any enabled routed Discord channel, send **`!mesh your message`**.
7. The bot replies with a check mark after MeshCore acknowledges the send, or with an error explaining what must be corrected.

Matched incoming MeshCore traffic is sent back to its routed Discord channel through the bot. The optional webhook remains available as a fallback for unmatched incoming traffic.

## Troubleshooting

- If the port is missing, reconnect the USB cable, install the Heltec/USB serial driver if Windows requires it, then click **Refresh Ports**.
- Close any other serial terminal or MeshCore client using the selected COM port.
- A successful serial open alone is not enough: the app uses `MeshCore.create_serial(...)`, which performs the official MeshCore companion application-start handshake.
- If Discord testing fails, verify that the URL is a complete Discord webhook URL and that outbound HTTPS is allowed.
- Keep the application connected. The GUI log reports each received MeshCore message and whether Discord accepted the forward.
- If the bot rejects the token, reset/copy the token from the Discord Developer Portal and paste it into the masked **Bot token** field.
- If Discord channels are missing, verify the bot has **View Channel** permission in that server, then restart the bot to refresh the imported list.
- If the bot connects but ignores commands, verify that **Message Content Intent** is enabled, the Discord channel has an enabled route, and the message starts with `!mesh` followed by a space.
- If Discord reports that W7EWHPC is not connected, connect the companion before retrying the command.
- If a MeshCore destination is missing, reconnect W7EWHPC to refresh configured channels and contacts.
- If **The Olive Branch** is not found, select its exact advertised entry from the imported RoomServer list.
- If RoomServer login fails, edit that route and verify its masked RoomServer password. Leave it blank only when the destination does not require login.
