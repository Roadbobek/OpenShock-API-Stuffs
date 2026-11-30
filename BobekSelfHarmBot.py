import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Literal, TypedDict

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
WHITELIST_PATH = Path(
    os.getenv("WHITELIST_FILE", str(Path(__file__).resolve().parent / "whitelist.json"))
)

DEFAULT_STATUS_TEXT = os.getenv("BOT_STATUS_TEXT", "")
DEFAULT_ACTIVITY_TYPE = os.getenv("BOT_ACTIVITY_TYPE", "Custom")
DEFAULT_PRESENCE = os.getenv("BOT_PRESENCE", "online")

COMMAND_PERM_MAP: dict[str, str] = {
    "Shock": "shock",
    "Vibrate": "vibrate",
    "Sound": "beep",
}


class WhitelistEntry(TypedDict):
    username: str
    shock: bool
    vibrate: bool
    beep: bool
    ephemeral: bool
    max_strength: int
    max_time: float


DEFAULT_WHITELIST_ENTRY: WhitelistEntry = {
    "username": "",
    "shock": False,
    "vibrate": False,
    "beep": True,
    "ephemeral": False,
    "max_strength": 1,
    "max_time": 0.3,
}


def normalize_whitelist_entry(raw: dict[str, Any]) -> WhitelistEntry:
    try:
        max_strength = int(raw.get("max_strength", DEFAULT_WHITELIST_ENTRY["max_strength"]))
    except (TypeError, ValueError):
        max_strength = DEFAULT_WHITELIST_ENTRY["max_strength"]
    max_strength = max(0, min(100, max_strength))

    try:
        max_time = float(raw.get("max_time", DEFAULT_WHITELIST_ENTRY["max_time"]))
    except (TypeError, ValueError):
        max_time = DEFAULT_WHITELIST_ENTRY["max_time"]
    max_time = max(0.3, min(30.0, max_time))

    return {
        "username": str(raw.get("username", "")),
        "shock": bool(raw.get("shock", DEFAULT_WHITELIST_ENTRY["shock"])),
        "vibrate": bool(raw.get("vibrate", DEFAULT_WHITELIST_ENTRY["vibrate"])),
        "beep": bool(raw.get("beep", DEFAULT_WHITELIST_ENTRY["beep"])),
        "ephemeral": bool(raw.get("ephemeral", DEFAULT_WHITELIST_ENTRY["ephemeral"])),
        "max_strength": max_strength,
        "max_time": max_time,
    }


class WhitelistStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._entries: dict[str, WhitelistEntry] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._entries = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"Failed to load whitelist from {self.path}: {exc}")
            self._entries = {}
            return
        if not isinstance(data, dict):
            self._entries = {}
            return
        self._entries = {
            str(uid): normalize_whitelist_entry(entry)
            for uid, entry in data.items()
            if isinstance(entry, dict)
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(self._entries, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.path)

    def get(self, user_id: int) -> WhitelistEntry | None:
        entry = self._entries.get(str(user_id))
        return dict(entry) if entry is not None else None  # type: ignore[return-value]

    def upsert(
        self,
        user_id: int,
        *,
        username: str,
        shock: bool | None = None,
        vibrate: bool | None = None,
        beep: bool | None = None,
        ephemeral: bool | None = None,
        max_strength: int | None = None,
        max_time: float | None = None,
    ) -> tuple[WhitelistEntry, bool]:
        key = str(user_id)
        existing = self._entries.get(key)
        is_new = existing is None
        base: WhitelistEntry = dict(existing) if existing is not None else dict(DEFAULT_WHITELIST_ENTRY)  # type: ignore[assignment]

        base["username"] = username
        if shock is not None:
            base["shock"] = shock
        if vibrate is not None:
            base["vibrate"] = vibrate
        if beep is not None:
            base["beep"] = beep
        if ephemeral is not None:
            base["ephemeral"] = ephemeral
        if max_strength is not None:
            base["max_strength"] = max(0, min(100, int(max_strength)))
        if max_time is not None:
            base["max_time"] = max(0.3, min(30.0, float(max_time)))

        self._entries[key] = base
        self.save()
        return dict(base), is_new  # type: ignore[return-value]

    def remove(self, user_id: int) -> bool:
        removed = self._entries.pop(str(user_id), None)
        if removed is None:
            return False
        self.save()
        return True

    def all(self) -> dict[str, WhitelistEntry]:
        return {uid: dict(entry) for uid, entry in self._entries.items()}  # type: ignore[misc]


def format_whitelist_perms(entry: WhitelistEntry) -> str:
    def flag(enabled: bool) -> str:
        return "✅ Enabled" if enabled else "❌ Disabled"

    return (
        f"- **Shock:** {flag(entry['shock'])}\n"
        f"- **Vibrate:** {flag(entry['vibrate'])}\n"
        f"- **Beep:** {flag(entry['beep'])}\n"
        f"- **Ephemeral:** {flag(entry['ephemeral'])}\n"
        f"- **Max Strength:** `{entry['max_strength']}`\n"
        f"- **Max Time:** `{entry['max_time']:g}s`"
    )


def format_whitelist_summary(user_id: str, entry: WhitelistEntry) -> str:
    allowed = [
        label
        for key, label in (("shock", "Shock"), ("vibrate", "Vibrate"), ("beep", "Beep"))
        if entry[key]  # type: ignore[literal-required]
    ]
    perms_str = ", ".join(allowed) if allowed else "None (stop only)"
    eph_str = "✅" if entry["ephemeral"] else "❌"
    return (
        f"- <@{user_id}> (`{user_id}`) — "
        f"Perms: `{perms_str}` | Ephemeral: {eph_str} | "
        f"Max Strength: `{entry['max_strength']}` | Max Time: `{entry['max_time']:g}s`"
    )


whitelist = WhitelistStore(WHITELIST_PATH)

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
        self.tree = app_commands.CommandTree(
            self,
            allowed_contexts=app_commands.AppCommandContext(
                guild=True,
                dm_channel=True,
                private_channel=True,
            ),
            allowed_installs=app_commands.AppInstallationType(
                guild=True,
                user=True,
            ),
        )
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


async def send_shocker_command(
    interaction: discord.Interaction,
    *,
    command_type: str,
    strength: int,
    duration_ms: int,
    exclusive: bool,
    custom_name: str,
    success_prefix: str,
    ephemeral: bool,
) -> None:
    payload = {
        "shocks": [
            {
                "id": OPENSHOCK_SHOCKER_UUID,
                "type": command_type,
                "intensity": strength,
                "duration": duration_ms,
                "exclusive": exclusive,
            }
        ],
        "customName": custom_name,
    }

    t0 = time.perf_counter()
    try:
        assert client.http_session is not None
        async with client.http_session.post(CONTROL_URL, json=payload) as resp:
            ms = (time.perf_counter() - t0) * 1000
            if 200 <= resp.status < 300:
                await interaction.followup.send(
                    f"{success_prefix} -> HTTP `{resp.status}` ({ms:.0f} ms)",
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
    await send_shocker_command(
        interaction,
        command_type=command_type,
        strength=strength,
        duration_ms=duration_ms,
        exclusive=False,
        custom_name="discord-bot",
        success_prefix=f"Sent **{command_type}** (strength `{strength}`, duration `{duration:g}s`)",
        ephemeral=ephemeral,
    )


@client.tree.command(
    name="stop",
    description="Admin-only: send a Stop command to the OpenShock device.",
)
@app_commands.describe(
    ephemeral="Only show the response to you (default: False)",
)
async def stop(
    interaction: discord.Interaction,
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=ephemeral)

    await send_shocker_command(
        interaction,
        command_type="Stop",
        strength=0,
        duration_ms=300,
        exclusive=True,
        custom_name="discord-bot",
        success_prefix="Sent **Stop**",
        ephemeral=ephemeral,
    )


user_group = app_commands.Group(
    name="user",
    description="Whitelisted user commands for controlling the OpenShock device.",
)


@user_group.command(
    name="control",
    description="Send a command to the OpenShock device (whitelisted users).",
)
@app_commands.rename(command_type="type")
@app_commands.choices(
    command_type=[
        app_commands.Choice(name="Shock", value="Shock"),
        app_commands.Choice(name="Vibrate", value="Vibrate"),
        app_commands.Choice(name="Beep", value="Sound"),
    ]
)
@app_commands.describe(
    command_type="Command type to send",
    strength="Intensity (0-100, subject to your whitelist limit)",
    duration="Duration in seconds (0.3-30.0, subject to your whitelist limit)",
    ephemeral="Only show the response to you (default: False; requires whitelist permission)",
)
async def user_control(
    interaction: discord.Interaction,
    command_type: app_commands.Choice[str],
    strength: app_commands.Range[int, 0, 100],
    duration: app_commands.Range[float, 0.3, 30.0],
    ephemeral: bool = False,
) -> None:
    entry = whitelist.get(interaction.user.id)
    if entry is None:
        await interaction.response.send_message(
            "You are not whitelisted to use this command.",
            ephemeral=True,
        )
        return

    if ephemeral and not entry["ephemeral"]:
        await interaction.response.send_message(
            "You do not have permission to use ephemeral responses.",
            ephemeral=True,
        )
        return

    perm_key = COMMAND_PERM_MAP[command_type.value]
    if not entry[perm_key]:  # type: ignore[literal-required]
        await interaction.response.send_message(
            f"You do not have permission to use **{command_type.name}** commands.",
            ephemeral=True,
        )
        return

    if strength > entry["max_strength"]:
        await interaction.response.send_message(
            f"Strength `{strength}` exceeds your allowed maximum of `{entry['max_strength']}`.",
            ephemeral=True,
        )
        return

    duration_ms = seconds_to_ms(duration)
    max_duration_ms = seconds_to_ms(entry["max_time"])
    if duration_ms > max_duration_ms:
        await interaction.response.send_message(
            f"Duration `{duration:g}s` exceeds your allowed maximum of `{entry['max_time']:g}s`.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=ephemeral)

    await send_shocker_command(
        interaction,
        command_type=command_type.value,
        strength=strength,
        duration_ms=duration_ms,
        exclusive=False,
        custom_name=f"discord:{interaction.user.name}"[:64],
        success_prefix=f"Sent **{command_type.name}** (strength `{strength}`, duration `{duration:g}s`)",
        ephemeral=ephemeral,
    )


@user_group.command(
    name="stop",
    description="Send a Stop command to the OpenShock device (whitelisted users).",
)
@app_commands.describe(
    ephemeral="Only show the response to you (default: False; requires whitelist permission)",
)
async def user_stop(
    interaction: discord.Interaction,
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        entry = whitelist.get(interaction.user.id)
        if entry is None:
            await interaction.response.send_message(
                "You are not whitelisted to use this command.",
                ephemeral=True,
            )
            return
        if ephemeral and not entry["ephemeral"]:
            await interaction.response.send_message(
                "You do not have permission to use ephemeral responses.",
                ephemeral=True,
            )
            return

    await interaction.response.defer(ephemeral=ephemeral)

    await send_shocker_command(
        interaction,
        command_type="Stop",
        strength=0,
        duration_ms=300,
        exclusive=True,
        custom_name=f"discord:{interaction.user.name}"[:64],
        success_prefix="Sent **Stop**",
        ephemeral=ephemeral,
    )


whitelist_group = app_commands.Group(
    name="whitelist",
    description="Admin-only: manage the OpenShock user whitelist.",
)


@whitelist_group.command(
    name="add",
    description="Admin-only: add a user to the whitelist or edit their permissions.",
)
@app_commands.rename(max_strength="strength", max_time="time")
@app_commands.describe(
    user="User to add or edit",
    shock="Allow Shock commands (default: False for new users; unchanged when editing)",
    vibrate="Allow Vibrate commands (default: False for new users; unchanged when editing)",
    beep="Allow Beep/Sound commands (default: True for new users; unchanged when editing)",
    ephemeral="Allow ephemeral user command responses (default: False for new users; unchanged when editing)",
    max_strength="Max allowed strength 0-100 (default: 1 for new users; unchanged when editing)",
    max_time="Max allowed duration in seconds 0.3-30.0 (default: 0.3 for new users; unchanged when editing)",
    hide_response="Only show this whitelist command's response to you (default: False)",
)
async def whitelist_add(
    interaction: discord.Interaction,
    user: discord.User,
    shock: bool | None = None,
    vibrate: bool | None = None,
    beep: bool | None = None,
    ephemeral: bool | None = None,
    max_strength: app_commands.Range[int, 0, 100] | None = None,
    max_time: app_commands.Range[float, 0.3, 30.0] | None = None,
    hide_response: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    entry, is_new = whitelist.upsert(
        user.id,
        username=str(user),
        shock=shock,
        vibrate=vibrate,
        beep=beep,
        ephemeral=ephemeral,
        max_strength=max_strength,
        max_time=max_time,
    )
    action = "✅ Added" if is_new else "✏️ Updated"
    await interaction.response.send_message(
        f"{action} {user.mention} (`{user.id}`) whitelist permissions:\n"
        f"{format_whitelist_perms(entry)}",
        ephemeral=hide_response,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@whitelist_group.command(
    name="remove",
    description="Admin-only: remove a user from the whitelist.",
)
@app_commands.describe(
    user="User to remove from the whitelist",
    ephemeral="Only show the response to you (default: False)",
)
async def whitelist_remove(
    interaction: discord.Interaction,
    user: discord.User,
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    removed = whitelist.remove(user.id)
    if not removed:
        await interaction.response.send_message(
            f"{user.mention} (`{user.id}`) is not on the whitelist.",
            ephemeral=ephemeral,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return

    await interaction.response.send_message(
        f"🗑️ Removed {user.mention} (`{user.id}`) from the whitelist.",
        ephemeral=ephemeral,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@whitelist_group.command(
    name="list",
    description="Admin-only: view whitelisted users and their permissions.",
)
@app_commands.describe(
    user="Optional user to inspect (omit to list everyone)",
    ephemeral="Only show the response to you (default: False)",
)
async def whitelist_list(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    ephemeral: bool = False,
) -> None:
    if interaction.user.id != ADMIN_USER_ID:
        await interaction.response.send_message(
            "You are not authorized to use this command.",
            ephemeral=True,
        )
        return

    if user is not None:
        entry = whitelist.get(user.id)
        if entry is None:
            await interaction.response.send_message(
                f"{user.mention} (`{user.id}`) is not on the whitelist.",
                ephemeral=ephemeral,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await interaction.response.send_message(
            f"📋 Whitelist permissions for {user.mention} (`{user.id}`):\n"
            f"{format_whitelist_perms(entry)}",
            ephemeral=ephemeral,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return

    entries = whitelist.all()
    if not entries:
        await interaction.response.send_message(
            "The whitelist is currently empty.",
            ephemeral=ephemeral,
        )
        return

    lines = [format_whitelist_summary(uid, entry) for uid, entry in entries.items()]
    body = f"📋 **Whitelisted users ({len(lines)}):**\n" + "\n".join(lines)
    if len(body) > 1950:
        body = body[:1947] + "..."
    await interaction.response.send_message(
        body,
        ephemeral=ephemeral,
        allowed_mentions=discord.AllowedMentions.none(),
    )


client.tree.add_command(user_group)
client.tree.add_command(whitelist_group)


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


async def check_api_state(session: aiohttp.ClientSession) -> tuple[str, str, float | None]:
    """Check API reachability, token auth, and token pause state without actuating any shocker."""
    t0 = time.perf_counter()
    try:
        async with session.post(CONTROL_URL, json={"shocks": []}) as resp:
            ms = (time.perf_counter() - t0) * 1000
            if 200 <= resp.status < 300 or resp.status == 400:
                return "ok", "✅ Working (Unpaused)", ms

            err_type = None
            err_msg = None
            try:
                body = await resp.json()
                if isinstance(body, dict):
                    err_type = body.get("type")
                    err_msg = body.get("message") or body.get("title")
            except Exception:
                err_msg = (await resp.text())[:150]

            if resp.status == 403 and err_type == "ApiToken.Paused":
                return "paused", "⏸️ Paused", ms

            detail = err_msg or err_type or f"HTTP {resp.status}"
            return "error", f"❌ Error (HTTP `{resp.status}`: `{detail}`)", ms
    except Exception as exc:
        return "error", f"❌ Error (`{exc}`)", None


async def check_shocker_state(
    session: aiohttp.ClientSession,
) -> tuple[str, str, str | None, float | None]:
    """Check shocker lookup and pause state."""
    t0 = time.perf_counter()
    try:
        async with session.get(SHOCKER_URL) as resp:
            ms = (time.perf_counter() - t0) * 1000
            if not (200 <= resp.status < 300):
                err_msg = None
                try:
                    body = await resp.json()
                    if isinstance(body, dict):
                        err_msg = body.get("message") or body.get("title") or body.get("type")
                except Exception:
                    err_msg = (await resp.text())[:150]
                detail = err_msg or f"HTTP {resp.status}"
                return "error", f"❌ Error (HTTP `{resp.status}`: `{detail}`)", None, ms

            payload = await resp.json()
            data = payload.get("data") or {}
            name = data.get("name", "Shocker")
            is_paused = data.get("isPaused")
            device_id = data.get("device")

            if is_paused is True:
                return "paused", f"⏸️ Paused (`{name}`)", device_id, ms
            if is_paused is False:
                return "ok", f"✅ Unpaused (`{name}`)", device_id, ms
            return "unknown", f"⚠️ Unknown (`{name}`)", device_id, ms
    except Exception as exc:
        return "error", f"❌ Error (`{exc}`)", None, None


async def fetch_hub_name(session: aiohttp.ClientSession, device_id: str) -> str | None:
    try:
        async with session.get(f"{API_BASE_URL}/1/devices/{device_id}") as resp:
            if 200 <= resp.status < 300:
                data = (await resp.json()).get("data") or {}
                return data.get("name")
    except Exception:
        pass
    return None


async def check_hub_state(
    session: aiohttp.ClientSession,
    device_id: str | None,
) -> tuple[str, str]:
    """Check whether the shocker's hub is connected to an OpenShock gateway and fetch its name."""
    if not device_id:
        return "unknown", "⚠️ Unknown (shocker lookup failed)"

    async def fetch_lcg() -> tuple[str, str]:
        try:
            async with session.get(f"{API_BASE_URL}/1/devices/{device_id}/lcg") as resp:
                if resp.status == 200:
                    lcg_data = (await resp.json()).get("data") or {}
                    country = lcg_data.get("country")
                    detail = f"Online ({country})" if country else "Online"
                    return "ok", f"✅ {detail}"
                if resp.status == 404:
                    return "offline", "❌ Offline"
                return "error", f"❌ Error (HTTP `{resp.status}`)"
        except Exception as exc:
            return "error", f"❌ Error (`{exc}`)"

    (hub_key, hub_text), hub_name = await asyncio.gather(
        fetch_lcg(),
        fetch_hub_name(session, device_id),
    )
    if hub_name:
        hub_text = f"{hub_text} (`{hub_name}`)"
    return hub_key, hub_text


@client.tree.command(
    name="ping",
    description="Check OpenShock API, shocker, and hub states.",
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
    assert client.http_session is not None

    (api_key, api_text, api_ms), (shocker_key, shocker_text, device_id, shocker_ms) = (
        await asyncio.gather(
            check_api_state(client.http_session),
            check_shocker_state(client.http_session),
        )
    )
    hub_key, hub_text = await check_hub_state(client.http_session, device_id)

    issues: list[str] = []
    if api_key == "paused":
        issues.append("API paused")
    elif api_key != "ok":
        issues.append("API error")

    if shocker_key == "paused":
        issues.append("Shocker paused")
    elif shocker_key != "ok":
        issues.append("Shocker error")

    if hub_key == "offline":
        issues.append("Hub offline")
    elif hub_key != "ok":
        issues.append("Hub unavailable")

    if not issues:
        header = "✅ **All systems ready**"
    else:
        header = f"⚠️ **Not ready** ({', '.join(issues)})"

    measured_ms = api_ms if api_ms is not None else shocker_ms
    api_latency_str = f"`{measured_ms:.0f} ms`" if measured_ms is not None else "`N/A`"

    await interaction.followup.send(
        f"{header}\n"
        f"- **API:** {api_text}\n"
        f"- **Shocker:** {shocker_text}\n"
        f"- **Hub:** {hub_text}\n"
        f"- **Latency:** API {api_latency_str} | Bot `{bot_ms} ms`",
        ephemeral=ephemeral,
    )


if __name__ == "__main__":
    client.run(DISCORD_BOT_TOKEN)
