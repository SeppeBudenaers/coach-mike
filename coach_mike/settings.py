"""App settings the user changes from the web app: API keys (.env) and app options (data/settings.json).

Keys are written to the local .env file (ignored by Git) and are never sent back to the browser in full.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

from dotenv import set_key, unset_key

from . import files

ENV = Path(".env")
SETTINGS = Path("data/settings.json")
INTERVALS_KEY = "INTERVALS_API_KEY"
CLAUDE_KEY = "ANTHROPIC_API_KEY"
DISCORD_KEY = "DISCORD_BOT_TOKEN"
LINK_KEY = "DISCORD_LINK_KEY"  # what this Coach Mike shows to the shared bot, instead of a bot token
SHARED_BOT = ""  # the address of the shared Coach Mike bot, like https://bot.example.com. Empty: you need a bot of your own.

MODELS = [
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "note": "Recommended. $4 / $20 per million tokens in / out"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "note": "Cheaper, still strong. $2 / $10"},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "note": "Cheapest, for simple messages. $0.10 / $0.50"},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2", "note": "Most capable, most expensive. $8 / $40"},
]


def load() -> dict:
    try:
        return json.loads(files.read(SETTINGS))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(data: dict) -> None:
    files.write(SETTINGS, json.dumps(data, indent=2) + "\n")


@contextmanager
def changing():
    """The settings, to change and save them without the bot or the web app changing them in between."""
    with files.LOCK:
        data = load()
        yield data
        save(data)


def get_key(name: str) -> str:
    return os.environ.get(name, "").strip()


def set_secret(name: str, value: str) -> None:
    value = value.strip()
    if not value or any(c.isspace() for c in value):
        raise ValueError("That key looks wrong: it's empty or has spaces in it.")
    if not ENV.exists():
        ENV.write_text("", encoding="utf-8")
    set_key(str(ENV), name, value, quote_mode="never")
    os.environ[name] = value


def clear_secret(name: str) -> None:
    if ENV.exists():
        unset_key(str(ENV), name)
    os.environ.pop(name, None)


def shared_bot() -> str:
    """Where the shared Discord bot runs. Your messages go there, so only over https (or on this computer)."""
    url = os.environ.get("COACH_MIKE_SHARED_BOT", SHARED_BOT).strip().rstrip("/")
    local = url.startswith(("http://127.0.0.1:", "http://localhost:"))
    return url if url.startswith("https://") or local else ""


def hint(value: str) -> str | None:
    """Show only the end of a key, e.g. '…a1b2'."""
    return f"…{value[-4:]}" if len(value) >= 8 else ("set" if value else None)
