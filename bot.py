import os
import time
from typing import Literal

import aiohttp
import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

DISCORD_BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
OPENSHOCK_API_TOKEN = os.environ["OPENSHOCK_API_TOKEN"]
OPENSHOCK_SHOCKER_UUID = os.environ["OPENSHOCK_SHOCKER_UUID"]

ADMIN_USER_ID = 447226311031652362
API_BASE_URL = "https://api.openshock.app"
CONTROL_URL = f"{API_BASE_URL}/2/shockers/control"
SHOCKER_URL = f"{API_BASE_URL}/1/shockers/{OPENSHOCK_SHOCKER_UUID}"

DEFAULT_STATUS_TEXT = os.getenv("BOT_STATUS_TEXT", "")
DEFAULT_ACTIVITY_TYPE = os.getenv("BOT_ACTIVITY_TYPE", "Custom")
DEFAULT_PRESENCE = os.getenv("BOT_PRESENCE", "online")

PRESENCE_MAP: dict[str, discord.Status] = {
    "online": discord.Status.online,
    "idle": discord.Status.idle,
    "dnd": discord.Status.dnd,
    "invisible": discord.Status.invisible,
}

ACTIVITY_TYPE_MAP: dict[str, discord.ActivityType] = {
    "playing": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing,
}


def build_activity(activity_type: str, text: str) -> discord.BaseActivity | None:
    text = text.strip()
    if not text:
        return None
    key = activity_type.strip().lower()
    if key == "custom":
        return discord.CustomActivity(name=text)
    resolved_type = ACTIVITY_TYPE_MAP.get(key, discord.ActivityType.playing)
    return discord.Activity(type=resolved_type, name=text)


def parse_presence(presence: str) -> discord.Status:
    return PRESENCE_MAP.get(presence.strip().lower(), discord.Status.online)


class OpenShockBot(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(
            intents=intents,
            status=parse_presence(DEFAULT_PRESENCE),
            activity=build_activity(DEFAULT_ACTIVITY_TYPE, DEFAULT_STATUS_TEXT),
        )
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(
            headers={
                "OpenShockToken": OPENSHOCK_API_TOKEN,
                "Content-Type": "application/json",
            },
            timeout=aiohttp.ClientTimeout(total=5),
        )
        try:
            t0 = time.perf_counter()
            async with self.http_session.get("https://api.openshock.app/1"):
                pass
            print(f"OpenShock TLS warmed up in {(time.perf_counter() - t0) * 1000:.0f} ms")
        except Exception as exc:
            print(f"OpenShock TLS warmup failed (non-fatal): {exc}")

        synced = await self.tree.sync()
        print(f"Synced {len(synced)} slash command(s)")

    async def close(self) -> None:
        if self.http_session is not None and not self.http_session.closed:
            await self.http_session.close()
        await super().close()


client = OpenShockBot()


@client.event
async def on_ready() -> None:
    if client.user is not None:
        print(f"Logged in as {client.user} (ID: {client.user.id})")


def seconds_to_ms(seconds: float) -> int:
    if not 0.3 <= seconds <= 30.0:
        raise ValueError("Duration must be between 0.3 and 30.0 seconds.")
    return round(seconds * 1000)


@client.tree.command(
    name="control",
    description="Admin-only: send a command to the OpenShock device.",
)
@app_commands.rename(command_type="type")
@app_commands.describe(
    command_type="Command type to send",
    strength="Intensity (0-100)",
    duration="Duration in seconds (0.3-30.0)",
    ephemeral="Only show the response to you (default: False)",
)
async def control(
    interaction: discord.Interaction,
    command_type: Literal["Stop", "Shock", "Vibrate", "Sound"],
    strength: app_commands.Range[int, 0, 100],
    duration: app_commands.Range[float, 0.3, 30.0],
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=ephemeral)

    duration_ms = seconds_to_ms(duration)
    payload = {
        "shocks": [
            {
                "id": OPENSHOCK_SHOCKER_UUID,
                "type": command_type,
                "intensity": strength,
                "duration": duration_ms,
                "exclusive": False,
            }
        ],
        "customName": "discord-bot",
    }

    t0 = time.perf_counter()
    try:
        assert client.http_session is not None
        async with client.http_session.post(CONTROL_URL, json=payload) as resp:
            ms = (time.perf_counter() - t0) * 1000
            if 200 <= resp.status < 300:
                await interaction.followup.send(
                    f"Sent **{command_type}** (strength `{strength}`, duration `{duration:g}s`) "
                    f"-> HTTP `{resp.status}` ({ms:.0f} ms)",
                    ephemeral=ephemeral,
                )
            else:
                body = await resp.text()
                await interaction.followup.send(
                    f"OpenShock API error (HTTP `{resp.status}`): `{body[:200]}`",
                    ephemeral=ephemeral,
                )
    except Exception as exc:
        await interaction.followup.send(
            f"Failed to send command: `{exc}`",
            ephemeral=ephemeral,
        )


@client.tree.command(
    name="status",
    description="Admin-only: customize the bot's Discord status.",
)
@app_commands.rename(activity_type="type")
@app_commands.describe(
    text="Status text (leave empty to clear)",
    activity_type="Activity style (default: Custom)",
    presence="Online status (default: online)",
    ephemeral="Only show the response to you (default: False)",
)
async def status(
    interaction: discord.Interaction,
    text: str = "",
    activity_type: Literal["Custom", "Playing", "Watching", "Listening", "Competing"] = "Custom",
    presence: Literal["online", "idle", "dnd", "invisible"] = "online",
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    activity = build_activity(activity_type, text)
    discord_status = parse_presence(presence)
    await client.change_presence(status=discord_status, activity=activity)

    if activity is None:
        msg = f"Status cleared (presence: `{presence}`)."
    else:
        msg = f"Updated status to **{activity_type}**: `{text.strip()}` (presence: `{presence}`)."

    await interaction.response.send_message(msg, ephemeral=ephemeral)


@client.tree.command(
    name="ping",
    description="Check if the OpenShock API and shocker are unpaused and working.",
)
@app_commands.describe(
    ephemeral="Only show the response to you (default: False)",
)
async def ping(
    interaction: discord.Interaction,
    ephemeral: bool = False,
) -> None:
    await interaction.response.defer(ephemeral=ephemeral)

    bot_ms = round(client.latency * 1000)
    t0 = time.perf_counter()

    try:
        assert client.http_session is not None
        async with client.http_session.get(SHOCKER_URL) as resp:
            api_ms = (time.perf_counter() - t0) * 1000
            if not (200 <= resp.status < 300):
                body = await resp.text()
                await interaction.followup.send(
                    f"❌ OpenShock API error (HTTP `{resp.status}`, {api_ms:.0f} ms): `{body[:200]}`\n"
                    f"Bot latency: `{bot_ms} ms`",
                    ephemeral=ephemeral,
                )
                return

            payload = await resp.json()
            data = payload.get("data") or {}
            shocker_name = data.get("name", "Shocker")
            is_paused = data.get("isPaused")
            device_id = data.get("device")

        hub_online: bool | None = None
        hub_detail = "Unknown"
        if device_id:
            async with client.http_session.get(f"{API_BASE_URL}/1/devices/{device_id}/lcg") as lcg_resp:
                if lcg_resp.status == 200:
                    lcg_data = (await lcg_resp.json()).get("data") or {}
                    country = lcg_data.get("country")
                    hub_online = True
                    hub_detail = f"Online ({country})" if country else "Online"
                elif lcg_resp.status == 404:
                    hub_online = False
                    hub_detail = "Offline"

        if is_paused is True:
            state_line = "⏸️ **Paused**"
        elif hub_online is False:
            state_line = "⚠️ **Unpaused, but hub is offline**"
        elif is_paused is False:
            state_line = "✅ **Unpaused & Working**"
        else:
            state_line = "⚠️ **API reachable (pause state unknown)**"

        pause_text = "Yes" if is_paused is True else ("No" if is_paused is False else "Unknown")
        await interaction.followup.send(
            f"{state_line}\n"
            f"- **Shocker:** `{shocker_name}` (Paused: `{pause_text}`)\n"
            f"- **Hub:** `{hub_detail}`\n"
            f"- **Latency:** API `{api_ms:.0f} ms` | Bot `{bot_ms} ms`",
            ephemeral=ephemeral,
        )
    except Exception as exc:
        await interaction.followup.send(
            f"❌ Failed to reach OpenShock API: `{exc}`\n"
            f"Bot latency: `{bot_ms} ms`",
            ephemeral=ephemeral,
        )


if __name__ == "__main__":
    client.run(DISCORD_BOT_TOKEN)
