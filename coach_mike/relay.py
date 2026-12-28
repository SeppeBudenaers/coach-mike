"""The shared Coach Mike bot: one Discord bot for everyone, while each person's training stays in their own Coach Mike.

It runs on one server and holds the bot token. Every Coach Mike connects out to it with its own secret key and speaks
Discord's own protocol, so the bot code in discord_bot.py works unchanged. The relay swaps the key for the token, and lets
each Coach Mike reach only the private chat of the person who linked it.

Messages are passed on and never saved or logged. The only thing kept is which Discord account belongs to which key (as a hash).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import ipaddress
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import date, timedelta
from pathlib import Path

import aiohttp
import discord
import yarl
from aiohttp import web

LINKS = Path("data/relay.json")
KEY = re.compile(r"cm_[A-Za-z0-9_-]{43}")
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
KEEP_DAYS = 365  # a link nobody used for a year is deleted
MAX_BODY = 256 * 1024
MAX_WAITING, MAX_PER_ADDRESS = 1000, 20  # Coach Mikes that are connected but not linked yet
ELSEWHERE = 4013  # close code: the same key connected from another place (discord.py doesn't reconnect after this one)

NOT_LINKED = ("Hi, I'm Coach Mike! 👋 I work together with your own Coach Mike dashboard. Open **Settings > Connections** there, press "
              "**Connect Discord** and send me the code it shows.")
ASLEEP = "Your Coach Mike isn't running or has no internet, so I can't answer now. Start it and try again. I didn't keep your message."
CONNECTED = "✅ Connected. If this code didn't come from your own Coach Mike dashboard, send `/disconnect` right away."
DISCONNECTED = "Done. I deleted the connection, so I no longer know which Coach Mike is yours."
TOO_MANY = "That's a lot of codes. Wait an hour and try again."


def answer(data, status: int = 200, headers: dict | None = None) -> web.Response:
    """discord.py wants the content type without a charset, as Discord sends it."""
    return web.Response(body=json.dumps(data).encode(), status=status, headers={"Content-Type": "application/json", **(headers or {})})


def hashed(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Limit:
    """At most `times` in `seconds` for each key."""

    def __init__(self, times: int, seconds: float):
        self.times, self.seconds, self.seen = times, seconds, defaultdict(deque)

    def wait(self, key: str) -> float:
        """0 when it's allowed (and counted), otherwise how many seconds to wait."""
        now, q = time.monotonic(), self.seen[key]
        while q and q[0] <= now - self.seconds:
            q.popleft()
        if len(q) >= self.times:
            return q[0] + self.seconds - now
        q.append(now)
        return 0

    def tidy(self) -> None:
        now = time.monotonic()
        for k in [k for k, q in self.seen.items() if not q or q[-1] <= now - self.seconds]:
            del self.seen[k]


class Links:
    """Which Discord account belongs to which Coach Mike. All that's ever stored."""

    def __init__(self, path: Path = LINKS):
        self.path = path
        # An unreadable file stops the relay: starting empty would overwrite everyone's link.
        self.all: dict[str, dict] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.tidy()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(self.all, indent=1), encoding="utf-8")
        new.replace(self.path)

    def of_user(self, uid: str) -> str | None:
        return next((k for k, v in self.all.items() if v["user"] == uid), None)

    def add(self, who: str, uid: str, channel: str) -> str | None:
        """Link them, and return the Coach Mike this person was linked to before."""
        old = self.of_user(uid)
        if old:
            del self.all[old]
        self.all[who] = {"user": uid, "channel": channel, "used": date.today().isoformat()}
        self.save()
        return old if old != who else None

    def remove(self, who: str | None) -> bool:
        if self.all.pop(who, None) is None:
            return False
        self.save()
        return True

    def used(self, who: str) -> None:
        today = date.today().isoformat()
        if who in self.all and self.all[who]["used"] != today:
            self.all[who]["used"] = today
            self.save()

    def tidy(self) -> None:
        oldest = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        keep = {k: v for k, v in self.all.items() if v["used"] >= oldest}
        if len(keep) != len(self.all):
            self.all = keep
            self.save()


class Session:
    """One connected Coach Mike."""

    def __init__(self, who: str, ws: web.WebSocketResponse, address: str):
        self.who, self.ws, self.address, self.seq = who, ws, address, 0
        self.code = "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(2))
        self.turn = asyncio.Lock()
        self.ending: asyncio.Task | None = None

    async def dispatch(self, name: str, data: dict) -> bool:
        async with self.turn:  # events arrive in order
            self.seq += 1
            try:
                await asyncio.wait_for(self.ws.send_json({"op": 0, "t": name, "s": self.seq, "d": data}), 5)
                return True
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                return False

    def end(self, code: int) -> None:
        """Close it with a reason. The gateway waits for this, so the other side gets to read that reason."""
        self.ending = self.ending or asyncio.create_task(self.ws.close(code=code))


class Upstream(discord.Client):
    """The connection to Discord itself."""

    def __init__(self, relay: Relay):
        # No message cache: what people write is passed on and forgotten.
        super().__init__(intents=discord.Intents(guilds=True, dm_messages=True), max_messages=None, enable_debug_events=True)
        self.relay = relay

    async def on_socket_raw_receive(self, raw) -> None:
        event = json.loads(raw)
        if event.get("t") == "MESSAGE_CREATE":
            await self.relay.on_message(event["d"])
        elif event.get("t") == "INTERACTION_CREATE":
            await self.relay.on_interaction(event["d"])


class Relay:
    def __init__(self, token: str, contact: str = ""):
        self.token, self.contact = token, contact
        self.links, self.sessions = Links(), {}  # sessions: hashed key -> Session
        self.requests, self.guesses, self.told, self.connects = Limit(60, 60), Limit(10, 3600), Limit(3, 60), Limit(30, 60)
        self.bot = Upstream(self)
        self.http: aiohttp.ClientSession | None = None

    # --- talking to Discord ---------------------------------------------------------------
    async def discord(self, method: str, path: str, body=None, auth: bool = True) -> tuple[int, bytes, dict]:
        headers = {"Authorization": f"Bot {self.token}"} if auth else {}
        kw = {"json": body} if body is not None else {}
        async with self.http.request(method, discord.http.Route.BASE + path, headers=headers, **kw) as r:
            keep = {k: v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit") or k.lower() in ("retry-after", "via")}
            return r.status, await r.read(), keep

    async def say(self, channel: str, text: str) -> None:
        await self.discord("POST", f"/channels/{channel}/messages", {"content": text})

    # --- what people do on Discord ----------------------------------------------------------
    async def on_message(self, m: dict) -> None:
        if m.get("guild_id") or m["author"].get("bot"):
            return
        uid, channel = m["author"]["id"], m["channel_id"]
        who = self.links.of_user(uid)
        said = re.sub(r"[\s-]", "", m.get("content") or "").upper()
        if len(said) == 8 and all(c in LETTERS for c in said):  # it could be a link code
            if not who and self.guesses.wait(uid):
                return await self.say(channel, TOO_MANY)
            session = next((s for s in self.waiting() if s.code.replace("-", "") == said), None)
            if session:
                old = self.links.add(session.who, uid, channel)
                self.reconnect(old)  # so the previous one finds out
                await self.say(channel, CONNECTED)
                await session.dispatch("MESSAGE_CREATE", m)
                return
        session = self.sessions.get(who)
        if session and await session.dispatch("MESSAGE_CREATE", m):
            self.links.used(who)
        elif not self.told.wait(uid):
            await self.say(channel, ASLEEP if who else NOT_LINKED)

    async def on_interaction(self, i: dict) -> None:
        user = i.get("user") or (i.get("member") or {}).get("user")
        if not user:
            return
        who = self.links.of_user(user["id"])
        if i["type"] == 2 and i["data"]["name"] == "disconnect":
            gone = self.links.remove(who)
            await self.reply(i, DISCONNECTED if gone else NOT_LINKED)
            self.reconnect(who)
            return
        session = self.sessions.get(who)
        if session and await session.dispatch("INTERACTION_CREATE", i):
            self.links.used(who)
        elif i["type"] in (2, 3, 5):
            await self.reply(i, ASLEEP if who else NOT_LINKED)

    async def reply(self, i: dict, text: str) -> None:
        await self.discord("POST", f"/interactions/{i['id']}/{i['token']}/callback", {"type": 4, "data": {"content": text, "flags": 64}}, auth=False)

    def waiting(self) -> list[Session]:
        return [s for s in self.sessions.values() if s.who not in self.links.all]

    def reconnect(self, who: str | None) -> None:
        """Make a Coach Mike connect again, so it sees that its link changed."""
        session = self.sessions.pop(who, None)
        if session:
            session.end(4000)

    # --- what a Coach Mike may do -----------------------------------------------------------
    @staticmethod
    def who(request: web.Request) -> str | None:
        key = request.headers.get("Authorization", "").removeprefix("Bot ")
        return hashed(key) if KEY.fullmatch(key) else None

    @staticmethod
    def address(request: web.Request) -> str:
        """The visitor's address. Behind a proxy on the same machine or network, that's the last one it added."""
        peer = request.remote or ""
        try:
            local = not ipaddress.ip_address(peer).is_global
        except ValueError:
            local = False
        return request.headers.get("X-Forwarded-For", peer).split(",")[-1].strip() if local else peer

    async def api(self, request: web.Request) -> web.Response:
        """The few parts of Discord's API a Coach Mike needs, and only for its own person."""
        who = self.who(request)
        if not who:
            return answer({"message": "401: Unauthorized", "code": 0}, 401)
        wait = self.requests.wait(who)
        if wait:
            return answer({"message": "You are being rate limited.", "retry_after": round(wait, 2), "global": False}, 429,
                          {"Via": "coach-mike", "Retry-After": str(int(wait) + 1)})
        if not self.bot.is_ready():
            return answer({"message": "Not connected to Discord", "code": 0}, 503)
        method, path = request.method, "/" + request.match_info["path"]
        if (method, path) == ("GET", "/users/@me"):
            return answer(self.me())
        if method == "GET" and path in ("/applications/@me", "/oauth2/applications/@me"):
            return answer(self.application())
        link = self.links.all.get(who)
        if not link:
            return answer({"message": "Not linked", "code": 50001}, 403)
        uid, channel = link["user"], link["channel"]
        body = None
        if method in ("POST", "PATCH") and request.can_read_body:
            if request.content_type != "application/json":
                return answer({"message": "Only text is passed on", "code": 50035}, 400)
            try:
                body = await request.json()
            except ValueError:
                return answer({"message": "Not JSON", "code": 50109}, 400)
        allowed = (method, path) == ("GET", f"/users/{uid}") \
            or (method, path) == ("POST", "/users/@me/channels") and body == {"recipient_id": int(uid)} \
            or (method, path) == ("POST", "/users/@me/channels") and body == {"recipient_id": uid} \
            or (method, path) in (("POST", f"/channels/{channel}/typing"), ("POST", f"/channels/{channel}/messages")) \
            or method == "PATCH" and re.fullmatch(rf"/channels/{channel}/messages/[0-9]+", path)
        if not allowed:
            return answer({"message": "Missing Access", "code": 50001}, 403)
        try:
            status, data, headers = await self.discord(method, path, body)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return answer({"message": "Couldn't reach Discord", "code": 0}, 502)
        if status < 300:
            self.links.used(who)  # also for someone who only gets reviews and never writes back
        if status == 401:  # that's about the relay's own token, not about this Coach Mike
            status = 503
        return web.Response(status=status, body=data, headers={**headers, **({"Content-Type": "application/json"} if data else {})})

    def me(self) -> dict:
        u = self.bot.user
        return {"id": str(u.id), "username": u.name, "discriminator": u.discriminator, "global_name": u.global_name, "avatar": None, "bot": True}

    def application(self) -> dict:
        """About the bot, without who owns it."""
        return {"id": str(self.bot.application_id), "name": self.bot.user.name, "description": "", "icon": None, "bot_public": True, "summary": "",
                "bot_require_code_grant": False, "verify_key": "", "owner": self.me(), "flags": 0}

    async def link(self, request: web.Request) -> web.Response:
        """Whether this Coach Mike is linked, and its code when it isn't. DELETE removes the link."""
        who = self.who(request)
        if not who:
            return answer({"error": "unauthorized"}, 401)
        if self.requests.wait(who):
            return answer({"error": "too many requests"}, 429)
        if request.method == "DELETE":
            self.links.remove(who)
        link, session = self.links.all.get(who), self.sessions.get(who)
        return answer({"user": link and link["user"], "code": session.code if session and not link else None})

    async def gateway(self, request: web.Request) -> web.StreamResponse:
        address = self.address(request)
        if not self.bot.is_ready() or self.connects.wait(address):
            return answer({"error": "try again later"}, 503)
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=64 * 1024)
        await ws.prepare(request)
        await ws.send_json({"op": 10, "d": {"heartbeat_interval": 41250}, "s": None, "t": None})
        session = None
        try:
            while True:
                raw = await ws.receive(timeout=None if session else 20)
                if raw.type is not aiohttp.WSMsgType.TEXT:
                    break
                m = json.loads(raw.data)
                if m["op"] == 1:
                    await ws.send_json({"op": 11, "d": None, "s": None, "t": None})
                elif m["op"] == 6:  # nothing is kept, so there's nothing to resume
                    await ws.send_json({"op": 9, "d": False, "s": None, "t": None})
                elif m["op"] == 2 and not session:
                    key = str(m["d"].get("token"))
                    if not KEY.fullmatch(key):
                        await ws.close(code=4004)
                        break
                    session = await self.welcome(hashed(key), ws, address)
                    if not session:
                        break
        except (asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError, ConnectionError):
            pass  # not a Coach Mike, or it's gone
        finally:
            if session and self.sessions.get(session.who) is session:
                del self.sessions[session.who]
            if session and session.ending:
                await session.ending
            await ws.close()
        return ws

    async def welcome(self, who: str, ws: web.WebSocketResponse, address: str) -> Session | None:
        if who not in self.links.all:
            waiting = self.waiting()
            if len(waiting) >= MAX_WAITING or sum(s.address == address for s in waiting) >= MAX_PER_ADDRESS:
                await ws.close(code=1013)
                return None
        session, old = Session(who, ws, address), self.sessions.get(who)
        self.sessions[who] = session  # the newest one wins, so nobody gets every answer twice
        if old:
            old.end(ELSEWHERE)
        await session.dispatch("READY", {"v": 10, "user": self.me(), "guilds": [], "session_id": secrets.token_hex(8), "resume_gateway_url": "wss://unused",
                                         "application": {"id": str(self.bot.application_id), "flags": 0}})
        return session

    # --- the page people see ----------------------------------------------------------------------
    async def page(self, _request) -> web.Response:
        contact = f"<h2>Questions</h2><p>Contact: {html.escape(self.contact)}</p>" if self.contact else ""
        invite = f"https://discord.com/oauth2/authorize?client_id={self.bot.application_id}&amp;scope=bot+applications.commands&amp;permissions=0" \
            if self.bot.application_id else "#"
        return web.Response(text=PAGE.replace("{contact}", contact).replace("{invite}", invite), content_type="text/html",
                            headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

    async def health(self, _request) -> web.Response:
        ok = self.bot.is_ready()
        return answer({"discord": ok}, 200 if ok else 503)

    # --- running ------------------------------------------------------------------------------------
    def site(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_get("/", self.page)
        app.router.add_get("/privacy", self.page)
        app.router.add_get("/health", self.health)
        app.router.add_get("/gateway", self.gateway)
        app.router.add_route("GET", "/link", self.link)
        app.router.add_route("DELETE", "/link", self.link)
        app.router.add_route("*", "/api/v10/{path:.*}", self.api)
        return app

    async def commands(self) -> None:
        """The commands are the same for everyone, so only the relay registers them."""
        from types import SimpleNamespace

        from .discord_bot import CoachBot

        bot = CoachBot(SimpleNamespace(chat=None), None)
        all_ = [c.to_dict(bot.tree) for c in bot.tree.get_commands()]
        all_.append({"name": "disconnect", "description": "Disconnect your Coach Mike from Discord", "type": 1, "contexts": [1]})
        status, data, _ = await self.discord("PUT", f"/applications/{self.bot.application_id}/commands", all_)
        if status >= 300:
            print(f"Discord didn't accept the commands ({status}): {data[:300]!r}")

    async def tidy(self) -> None:
        while True:
            await asyncio.sleep(3600)
            self.links.tidy()
            for limit in (self.requests, self.guesses, self.told, self.connects):
                limit.tidy()

    async def run(self, host: str, port: int) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as self.http, self.bot:
            runner = web.AppRunner(self.site(), access_log=None, shutdown_timeout=2)  # no log of who asked what
            await runner.setup()
            await web.TCPSite(runner, host, port).start()
            jobs = [asyncio.create_task(self.tidy())]
            try:
                await self.bot.login(self.token)
                await self.commands()
                print(f"The shared Coach Mike bot is running on port {port} as {self.bot.user}. {len(self.links.all)} linked.")
                await self.bot.connect()
            finally:
                for job in jobs:
                    job.cancel()
                await runner.cleanup()


def serve(host: str = "127.0.0.1", port: int = 8766) -> None:
    from . import settings as st

    token = st.get_key(st.DISCORD_KEY)
    if not token:
        raise SystemExit(f"Set {st.DISCORD_KEY} to the token of the shared bot first.")
    if os.environ.get("RELAY_TEST_DISCORD"):  # the tests bring their own Discord
        test = yarl.URL(os.environ["RELAY_TEST_DISCORD"])
        discord.http.Route.BASE = str(test / "api/v10")
        discord.gateway.DiscordWebSocket.DEFAULT_GATEWAY = test.with_scheme("ws") / "gateway"
    try:
        asyncio.run(Relay(token, os.environ.get("RELAY_CONTACT", "")).run(host, port))
    except discord.LoginFailure:
        raise SystemExit("Discord refused the token. Copy it again from the Developer Portal: Bot > Reset Token.")
    except KeyboardInterrupt:
        print("Stopped.")


PAGE = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Coach Mike on Discord</title>
<style>body{margin:0;background:#08131f;color:#e8eef5;font:17px/1.6 system-ui,sans-serif}main{max-width:660px;margin:auto;padding:48px 20px 72px}
h1{font-size:36px;line-height:1.15;margin:0 0 12px}h2{font-size:21px;margin:34px 0 6px}p,ul{margin:0 0 12px}li{margin:5px 0}a{color:#ff8a63}</style>
<main><h1>Coach Mike on Discord</h1>
<p>Coach Mike is a training dashboard you run yourself. This server only connects it to the Coach Mike bot on Discord, so you can get your session
reviews and set goals there. <a href="https://github.com/SeppeBudenaers/coach-mike">Get Coach Mike</a> or <a href="{invite}">add the bot to a Discord server</a>.</p>
<h2>Privacy</h2>
<ul><li><b>Your training data isn't here.</b> Your activities, goals and keys stay in your own Coach Mike.</li>
<li><b>Messages pass through and aren't kept.</b> What you write, and the reviews and answers sent to you, go through this server. They can say something
about your health, like your heart rate or an injury. They are passed on right away and never saved or logged. If your Coach Mike is off, your message is dropped.</li>
<li><b>What is kept:</b> your Discord account number, the number of your private chat with the bot, a scrambled form of your Coach Mike's key, and the last day you
used it. That's needed to know which Coach Mike is yours.</li>
<li><b>Deleting it:</b> send <b>/disconnect</b> to Coach Mike on Discord, or press Disconnect in your dashboard. It's deleted right away. A connection nobody used for
a year is deleted too.</li>
<li><b>Others involved:</b> Discord handles the chat itself, under its own privacy policy. If you chose Claude in your Coach Mike, your own Coach Mike sends your
messages to Claude, not this server.</li></ul>
<p>Don't want your messages to go through this server? You can use a Discord bot of your own instead, under Settings &gt; Connections in Coach Mike.</p>
{contact}</main></html>"""
