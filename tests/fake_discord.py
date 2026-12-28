"""A tiny Discord on this computer, so the tests drive the real discord.py client without an account or internet."""

from __future__ import annotations

import asyncio
import itertools
import json

import yarl
from aiohttp import web

BOT, ATHLETE, STRANGER, CHANNEL = "900000000000000001", "100000000000000001", "100000000000000002", "800000000000000001"


def user(uid: str, name: str, bot: bool = False) -> dict:
    return {"id": uid, "username": name, "discriminator": "0", "global_name": name, "avatar": None, "bot": bot}


def answer(data, status: int = 200) -> web.Response:
    """discord.py wants the content type without a charset, as Discord sends it."""
    return web.Response(body=json.dumps(data).encode(), status=status, headers={"Content-Type": "application/json"})


class FakeDiscord:
    def __init__(self, token: str = "good-token"):
        self.token, self.ids = token, itertools.count(10 ** 18)
        self.commands, self.messages, self.events = [], {}, []  # events: everything the bot sent, in order
        self.ws, self.seq, self.dm_closed = None, 0, False
        self.tokens = {}  # interaction token -> message id it answers with

    async def __aenter__(self):
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self.handle)
        self.runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        await self.runner.cleanup()

    def patch(self, monkeypatch) -> None:
        import discord

        monkeypatch.setattr(discord.http.Route, "BASE", f"http://127.0.0.1:{self.port}/api/v10")
        monkeypatch.setattr(discord.gateway.DiscordWebSocket, "DEFAULT_GATEWAY", yarl.URL(f"ws://127.0.0.1:{self.port}/gateway"))

    # --- the server ------------------------------------------------------------------
    async def handle(self, request: web.Request):
        path = request.path.removeprefix("/api/v10")
        if path == "/gateway":
            return await self.gateway(request)
        body = {}
        if request.content_type == "application/json":
            body = await request.json()
        elif request.content_type.startswith("multipart/"):
            body = json.loads((await request.post())["payload_json"])
        parts = path.strip("/").split("/")
        if parts[0] not in ("interactions", "webhooks") and request.headers.get("Authorization") != f"Bot {self.token}":
            return answer({"message": "401: Unauthorized", "code": 0}, status=401)
        return await self.route(request.method, parts, body)

    async def route(self, method: str, parts: list[str], body: dict):
        ok = answer
        match (method, *parts):
            case ("GET", "users", "@me"):
                return ok(user(BOT, "Coach Mike", True))
            case ("GET", "users", uid):
                return ok(user(uid, "Sam"))
            case ("GET", "oauth2", "applications", "@me") | ("GET", "applications", "@me"):
                return ok({"id": BOT, "name": "Coach Mike", "description": "", "icon": None, "bot_public": False, "summary": "",
                           "bot_require_code_grant": False, "verify_key": "x", "owner": user(ATHLETE, "Sam"), "flags": 0})
            case ("PUT", "applications", _, "commands"):
                self.commands = body
                return ok([{**c, "id": str(next(self.ids)), "application_id": BOT, "version": "1", "default_member_permissions": None} for c in body])
            case ("POST", "users", "@me", "channels"):
                return ok(self.channel())
            case ("POST", "channels", _, "typing"):
                self.events.append(("typing", None))
                return web.Response(status=204)
            case ("POST", "channels", _, "messages"):
                if self.dm_closed:
                    return ok({"message": "Cannot send messages to this user", "code": 50007}, status=403)
                return ok(self.say(body))
            case ("PATCH", "channels", _, "messages", mid):
                return ok(self.edit(mid, body))
            case ("POST", "interactions", _, token, "callback"):
                kind, data = body["type"], body.get("data") or {}
                self.events.append((f"callback:{kind}", data))
                if kind == 4:
                    self.tokens[token] = self.say(data)["id"]
                elif kind == 5:
                    self.tokens[token] = None  # "thinking…"
                elif kind == 7:
                    self.edit(self.tokens[token], data)
                mid = self.tokens.get(token)
                return ok({"interaction": {"id": "1", "type": 2, "response_message_id": mid}, "resource": {"type": kind}})
            case ("POST", "webhooks", _, token):
                m = self.say(body)
                if self.tokens.get(token) is None:
                    self.tokens[token] = m["id"]
                return ok(m)
            case ("PATCH", "webhooks", _, token, "messages", "@original"):
                return ok(self.edit(self.tokens[token], body))
        raise web.HTTPNotFound(text=f"fake Discord doesn't know {method} {'/'.join(parts)}")

    def channel(self) -> dict:
        return {"id": CHANNEL, "type": 1, "last_message_id": None, "recipients": [user(ATHLETE, "Sam")]}

    def message(self, author: dict, **fields) -> dict:
        return {"id": str(next(self.ids)), "channel_id": CHANNEL, "author": author, "content": "", "timestamp": "2027-01-01T00:00:00+00:00",
                "edited_timestamp": None, "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [],
                "embeds": [], "pinned": False, "type": 0, "components": [], **{k: v for k, v in fields.items() if v is not None}}

    def say(self, body: dict) -> dict:
        assert len(body.get("content") or "") <= 2000, "Discord refuses messages over 2,000 characters"
        self.check(body)
        m = self.message(user(BOT, "Coach Mike", True), **{k: body.get(k) for k in ("content", "embeds", "components")})
        self.messages[m["id"]] = m
        self.events.append(("message", m))
        return m

    def edit(self, mid: str, body: dict) -> dict:
        self.check(body)
        m = self.messages[mid]
        m.update({k: body[k] if body[k] is not None else ("" if k == "content" else []) for k in ("content", "embeds", "components") if k in body})
        self.events.append(("edit", m))
        return m

    @staticmethod
    def check(body: dict) -> None:
        """Discord's own limits: it refuses the whole message when one is broken."""
        for e in body.get("embeds") or []:
            assert len(e.get("title") or "") <= 256 and len(e.get("description") or "") <= 4096 and len(e.get("fields") or []) <= 25
            for f in e.get("fields") or []:
                assert 1 <= len(f["name"]) <= 256 and 1 <= len(f["value"]) <= 1024
        rows = body.get("components") or []
        assert len(rows) <= 5
        for row in rows:
            assert 1 <= len(row["components"]) <= 5
            for c in row["components"]:
                if c["type"] == 3:
                    assert 1 <= len(c["options"]) <= 25 and len(row["components"]) == 1
                    assert all(1 <= len(o["label"]) <= 100 and len(o["value"]) <= 100 for o in c["options"])
                    assert sum(bool(o.get("default")) for o in c["options"]) <= 1

    async def gateway(self, request):
        self.ws = web.WebSocketResponse()
        await self.ws.prepare(request)
        await self.ws.send_json({"op": 10, "d": {"heartbeat_interval": 40000}, "s": None, "t": None})
        async for raw in self.ws:
            m = json.loads(raw.data)
            if m["op"] == 1:
                await self.ws.send_json({"op": 11, "d": None, "s": None, "t": None})
            elif m["op"] == 2:
                self.intents = m["d"]["intents"]
                await self.dispatch("READY", {"v": 10, "user": user(BOT, "Coach Mike", True), "guilds": [], "session_id": "s", "resume_gateway_url":
                                              f"ws://127.0.0.1:{self.port}/gateway", "application": {"id": BOT, "flags": 0}})
        return self.ws

    async def dispatch(self, name: str, data: dict) -> None:
        self.seq += 1
        await self.ws.send_json({"op": 0, "t": name, "s": self.seq, "d": data})

    # --- what a person does --------------------------------------------------------------
    async def until(self, test, seconds: float = 8):
        for _ in range(int(seconds / 0.02)):
            found = test()
            if found:
                return found
            await asyncio.sleep(0.02)
        raise AssertionError(f"nothing happened; last events: {json.dumps(self.events[-3:], default=str)[:1500]}")

    async def _after(self, do, kinds=("message", "edit")) -> dict:
        """The first message or edit the bot makes after something happens."""
        n = len(self.events)
        await do
        return (await self.until(lambda: next((e for e in self.events[n:] if e[0] in kinds), None)))[1]

    async def text(self, content: str, uid: str = ATHLETE, reply_to: str | None = None) -> dict:
        m = self.message(user(uid, "Sam"), content=content)
        if reply_to:
            m.update(type=19, message_reference={"message_id": reply_to, "channel_id": CHANNEL})
        return await self._after(self.dispatch("MESSAGE_CREATE", m), ("message",))

    def _interaction(self, kind: int, data: dict, uid: str, message: dict | None = None) -> dict:
        i = next(self.ids)
        out = {"id": str(i), "application_id": BOT, "type": kind, "token": f"tok{i}", "version": 1, "data": data, "channel_id": CHANNEL,
               "channel": self.channel(), "user": user(uid, "Sam"), "locale": "en-US", "app_permissions": "0", "entitlements": [],
               "authorizing_integration_owners": {}, "context": 1, "attachment_size_limit": 1000}
        if message:
            out["message"] = message
            self.tokens[out["token"]] = message["id"]
        return out

    async def command(self, name: str, uid: str = ATHLETE, **options) -> dict:
        c = next(c for c in self.commands if c["name"] == name)
        data = {"id": "1", "name": c["name"], "type": 1, "options": [{"name": k, "type": 3, "value": v} for k, v in options.items()]}
        return await self._after(self.dispatch("INTERACTION_CREATE", self._interaction(2, data, uid)), ("message",))

    @staticmethod
    def items(message: dict) -> list[dict]:
        return [c for row in message["components"] for c in row["components"]]

    def button(self, message: dict, label: str) -> dict:
        return next(c for c in self.items(message) if c.get("label") == label)

    async def press(self, message: dict, label: str, uid: str = ATHLETE, kinds=("message", "edit")) -> dict:
        b = self.button(message, label)
        assert not b.get("disabled"), f"{label} is disabled"
        data = {"component_type": 2, "custom_id": b["custom_id"]}
        return await self._after(self.dispatch("INTERACTION_CREATE", self._interaction(3, data, uid, message)), kinds)

    async def pick(self, message: dict, value: str) -> dict:
        menu = next(c for c in self.items(message) if c["type"] == 3 and any(o["value"] == value for o in c["options"]))
        data = {"component_type": 3, "custom_id": menu["custom_id"], "values": [value]}
        return await self._after(self.dispatch("INTERACTION_CREATE", self._interaction(3, data, ATHLETE, message)))

    async def fill_in(self, message: dict, **answers) -> dict:
        """Press Fill in, type the answers into the form (by part of the label), and submit it."""
        form = await self.press(message, "Fill in", kinds=("callback:9",))
        assert len(form["components"]) <= 5 and len(form["title"]) <= 45
        rows = []
        for label in form["components"]:
            assert len(label["label"]) <= 45
            box = label["component"]
            value = next((v for k, v in answers.items() if k in label["label"].lower()), box.get("value") or "")
            rows.append({"type": 18, "id": 1, "component": {"type": 4, "id": 2, "custom_id": box["custom_id"], "value": value}})
        data = {"custom_id": form["custom_id"], "components": rows}
        return await self._after(self.dispatch("INTERACTION_CREATE", self._interaction(5, data, ATHLETE, message)))
