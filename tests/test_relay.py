"""The shared bot: the real relay in its own process, the real bot code on this side, and a fake Discord behind it."""
import asyncio
import json
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import aiohttp
import pytest

from coach_mike import relay
from coach_mike import settings as st
from coach_mike.discord_bot import Runner
from fake_discord import ATHLETE, CHANNEL, STRANGER, FakeDiscord
from test_discord import add_session, app  # noqa: F401  (a fixture)

OTHER_CHANNEL = "800000000000000002"
KEY = "cm_" + "a" * 43


class TwoPeople(FakeDiscord):
    """Each person has a private channel of their own, and it remembers what was said where."""

    def __init__(self):
        super().__init__()
        self.said, self.calls = [], []

    async def route(self, method, parts, body):
        self.calls.append((method, "/".join(parts)))
        if method == "POST" and parts[0] == "channels" and parts[-1] == "messages":
            self.said.append((parts[1], body.get("content")))
        return await super().route(method, parts, body)

    def message(self, author, **fields):
        m = super().message(author, **fields)
        if author["id"] == STRANGER:
            m["channel_id"] = OTHER_CHANNEL
        return m


@asynccontextmanager
async def shared_bot(tmp_path, port=None):
    """The relay as it runs on the server, connected to the fake Discord."""
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    async with TwoPeople() as d:
        folder = tmp_path / "server"
        folder.mkdir(exist_ok=True)
        env = {**os.environ, "DISCORD_BOT_TOKEN": "good-token", "RELAY_TEST_DISCORD": f"http://127.0.0.1:{d.port}", "PYTHONUNBUFFERED": "1",
               "PYTHONPATH": os.path.dirname(os.path.dirname(relay.__file__))}
        d.url, d.folder, d.log = f"http://127.0.0.1:{port}", folder, tmp_path / "relay.log"

        def start():
            with d.log.open("ab") as log:
                d.process = subprocess.Popen([sys.executable, "-m", "coach_mike.cli", "relay", "--port", str(port)], cwd=folder, env=env, stdout=log, stderr=log)
        d.start = start
        start()
        try:
            async with aiohttp.ClientSession() as d.http:
                await healthy(d)
                yield d
        finally:
            d.process.kill()
            d.process.wait()


async def healthy(d):
    for _ in range(200):
        try:
            async with d.http.get(d.url + "/health") as r:
                if r.status == 200:
                    return
        except aiohttp.ClientError:
            pass
        await asyncio.sleep(0.05)
    raise AssertionError(d.log.read_text())


@asynccontextmanager
async def coach(app, d, monkeypatch):  # noqa: F811
    """Someone's own Coach Mike, connected to the shared bot from the dashboard."""
    monkeypatch.setenv("COACH_MIKE_SHARED_BOT", d.url)
    # answers to menus and buttons go straight to Discord
    monkeypatch.setattr("discord.http.Route.BASE", f"http://127.0.0.1:{d.port}/api/v10")
    app.discord = Runner(app)
    await asyncio.to_thread(app.put_settings, {"discord_connect": True})
    await d.until(lambda: app.discord.state == "online")
    try:
        yield app.discord
    finally:
        bot = app.discord.bot
        app.discord.stop()
        if bot:
            await d.until(bot.is_closed)


async def link(d, runner):
    await d.text(runner.view()["code"].lower())
    await d.until(lambda: any("I'm Coach Mike! 👋 From now" in (t or "") for _, t in d.said))
    await d.until(lambda: runner.view()["linked"])


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.setenv(st.LINK_KEY, "x")  # so it's put back after the test
    monkeypatch.delenv(st.LINK_KEY)


def test_connect_with_one_button_and_chat(app, monkeypatch, tmp_path):  # noqa: F811
    async def go():
        async with shared_bot(tmp_path) as d:
            assert {"goal", "review", "disconnect"} <= {c["name"] for c in d.commands}
            assert "press **Connect Discord**" in (await d.text("hello"))["content"]
            async with coach(app, d, monkeypatch) as runner:
                seen = runner.view()
                assert seen["shared"] and seen["code"] and "client_id=" in seen["invite"] and not seen["linked"] and not seen["key_set"]
                assert "good-token" not in st.ENV.read_text() and st.get_key(st.LINK_KEY) not in json.dumps(seen)
                await link(d, runner)
                assert runner.view()["linked"] == "Sam" and runner.view()["code"] is None
                assert any("send `/disconnect` right away" in (t or "") for _, t in d.said)
                # chat, a command, and a goal saved with the menus: all through the real bot code
                assert " sessions, " in (await d.text("how was my week"))["content"]
                assert (await d.command("goals"))["embeds"]
                card = await d.command("goal", text="10k under 50 minutes")
                await d.press(card, "Save goal")
                await d.until(lambda: app.chat.goals())
                # a review by itself, sent through the shared bot
                await d.until(lambda: app.chat.load().get("seen"))
                n = len(d.events)
                add_session()
                app._new_data()
                await d.until(lambda: any(e[0] == "message" and e[1]["embeds"] and "Zwift - Race" in e[1]["embeds"][0]["title"] for e in d.events[n:]))
                kept = (d.folder / "data/relay.json").read_text()
                assert ATHLETE in kept and st.get_key(st.LINK_KEY) not in kept and set(next(iter(json.loads(kept).values()))) == {"user", "channel", "used"}
                files = [f for f in d.folder.rglob("*") if f.is_file()]
                assert [f.name for f in files] == ["relay.json"] and "how was my week" not in d.log.read_text()
    asyncio.run(go())


def test_asleep_restart_and_disconnect(app, monkeypatch, tmp_path):  # noqa: F811
    async def go():
        async with shared_bot(tmp_path) as d:
            async with coach(app, d, monkeypatch) as runner:
                await link(d, runner)
                # the server restarts: the link is still there and he comes back by himself
                d.process.kill()
                d.process.wait()
                await d.until(lambda: runner.state != "online")
                d.start()
                await healthy(d)
                await d.until(lambda: runner.state == "online", 20)
                assert runner.view()["linked"] == "Sam"
                assert " sessions, " in (await d.text("how was my week"))["content"]
                # disconnecting from Discord shows up in the dashboard, with a new code
                assert "deleted the connection" in (await d.command("disconnect"))["content"]
                await d.until(lambda: runner.view()["linked"] is None and runner.view()["code"], 15)
                assert json.loads((d.folder / "data/relay.json").read_text()) == {}
                d.said.clear()
                await link(d, runner)
            assert "isn't running" in (await d.text("hello?"))["content"]
            assert "isn't running" in (await d.command("goals"))["content"]
            # and disconnecting from the dashboard deletes it on the server
            await asyncio.to_thread(app.put_settings, {"discord_disconnect": True})
            assert json.loads((d.folder / "data/relay.json").read_text()) == {}
            assert not runner.shared and not st.get_key(st.LINK_KEY) and runner.view()["linked"] is None
    asyncio.run(go())


async def raw(d, key):
    """A Coach Mike by hand, to see exactly what the relay sends it."""
    ws = await d.http.ws_connect(d.url + "/gateway")
    assert (await ws.receive_json())["op"] == 10
    await ws.send_json({"op": 2, "d": {"token": key}})
    return ws


async def ask(d, key, method, path, body=None, **kw):
    async with d.http.request(method, d.url + path, json=body, headers={"Authorization": f"Bot {key}"}, **kw) as r:
        return r.status, (await r.json() if r.content_type == "application/json" else None)


def test_two_people_never_see_each_other(tmp_path):
    async def go():
        async with shared_bot(tmp_path) as d:
            keys, sockets = ["cm_" + "a" * 43, "cm_" + "b" * 43], []
            for key, uid in zip(keys, (ATHLETE, STRANGER)):
                ws = await raw(d, key)
                assert (await ws.receive_json())["t"] == "READY"
                code = (await ask(d, key, "GET", "/link"))[1]["code"]
                await d.text(code, uid)
                assert (await ws.receive_json(timeout=5))["d"]["author"]["id"] == uid
                sockets.append(ws)
            # each gets only their own messages
            for uid, text in ((ATHLETE, "mine"), (STRANGER, "theirs")):
                await d.dispatch("MESSAGE_CREATE", d.message({"id": uid, "username": "x", "discriminator": "0", "avatar": None}, content=text))
            for ws, text in zip(sockets, ("mine", "theirs")):
                assert (await ws.receive_json(timeout=5))["d"]["content"] == text
                with pytest.raises(asyncio.TimeoutError):
                    await ws.receive_json(timeout=0.3)
            # and can only write to their own person
            a, hi = keys[0], {"content": "hi"}
            assert (await ask(d, a, "POST", f"/api/v10/channels/{CHANNEL}/messages", hi))[0] == 200
            n = len(d.calls)
            for method, path, body in [("POST", f"/channels/{OTHER_CHANNEL}/messages", hi), ("GET", f"/channels/{CHANNEL}/messages", None),
                                       ("GET", f"/users/{STRANGER}", None), ("POST", "/users/@me/channels", {"recipient_id": STRANGER}),
                                       ("PUT", "/applications/1/commands", []), ("GET", "/users/@me/guilds", None), ("PATCH", "/users/@me", {"username": "x"}),
                                       ("DELETE", f"/channels/{CHANNEL}", None), ("POST", f"/channels/{CHANNEL}/../{OTHER_CHANNEL}/messages", hi),
                                       ("PATCH", f"/channels/{CHANNEL}/messages/1%2F..%2F..", hi), ("POST", f"/channels/{CHANNEL}%2Fmessages%3Fx", hi)]:
                assert (await ask(d, a, method, "/api/v10" + path, body))[0] == 403, path
            assert len(d.calls) == n  # nothing of that reached Discord
            status, info = await ask(d, a, "GET", "/api/v10/oauth2/applications/@me")
            assert status == 200 and info["owner"]["bot"]  # not the person who hosts it
            assert (await ask(d, "good-token", "GET", "/api/v10/users/@me"))[0] == 401
            assert (await ask(d, "cm_" + "c" * 43, "POST", f"/api/v10/channels/{CHANNEL}/messages", hi))[0] == 403
            # nobody can flood it
            assert 429 in [(await ask(d, a, "GET", "/api/v10/users/@me"))[0] for _ in range(70)]
            assert (await ask(d, keys[1], "GET", "/api/v10/users/@me"))[0] == 200
            async with d.http.get(d.url + "/privacy") as r:
                page = await r.text()
                assert "/disconnect" in page and "{" not in page.split("</style>")[1]
    asyncio.run(go())


def test_the_newest_copy_wins_and_a_new_code_moves_the_link(tmp_path):
    async def go():
        async with shared_bot(tmp_path) as d:
            first = await raw(d, KEY)
            await first.receive_json()
            second = await raw(d, KEY)
            await second.receive_json()
            assert (await first.receive()).data == relay.ELSEWHERE
            await d.text((await ask(d, KEY, "GET", "/link"))[1]["code"])
            await second.receive_json()
            other = "cm_" + "b" * 43
            third = await raw(d, other)
            await third.receive_json()
            await d.text((await ask(d, other, "GET", "/link"))[1]["code"])
            assert (await third.receive_json(timeout=5))["t"] == "MESSAGE_CREATE"
            assert (await second.receive()).data == 4000 and (await ask(d, KEY, "GET", "/link"))[1]["user"] is None
            assert len(json.loads((d.folder / "data/relay.json").read_text())) == 1
            # not a Coach Mike
            bad = await raw(d, "nonsense")
            assert (await bad.receive()).data == 4004
    asyncio.run(go())


def test_a_second_copy_says_so_in_settings(app, monkeypatch, tmp_path):  # noqa: F811
    async def go():
        async with shared_bot(tmp_path) as d:
            async with coach(app, d, monkeypatch) as runner:
                ws = await raw(d, st.get_key(st.LINK_KEY))
                await ws.receive_json()
                await d.until(lambda: "also running in another place" in runner.view()["error"])
    asyncio.run(go())


def test_two_copies_dont_keep_pushing_each_other_out(app, monkeypatch, tmp_path):  # noqa: F811
    async def go():
        async with shared_bot(tmp_path) as d:
            async with coach(app, d, monkeypatch) as runner:
                other = Runner(app)
                other.restart()
                await d.until(lambda: other.state == "online" and runner.state == "error")
                await asyncio.sleep(2)
                assert other.state == "online" and "another place" in runner.error
                bot = other.bot
                other.stop()
                await d.until(bot.is_closed)
    asyncio.run(go())


def test_guessing_codes_stops(tmp_path):
    async def go():
        async with shared_bot(tmp_path) as d:
            for _ in range(10):
                await d.dispatch("MESSAGE_CREATE", d.message({"id": ATHLETE, "username": "x", "discriminator": "0", "avatar": None}, content="AAAA-BBBB"))
            await d.until(lambda: len(d.said) >= 3)
            assert "Wait an hour" in (await d.text("AAAA-BBBB"))["content"]
    asyncio.run(go())


def test_links_are_kept_safely(tmp_path):
    f = tmp_path / "relay.json"
    links = relay.Links(f)
    links.add("k1", "1", "c1")
    links.all["old"] = {"user": "2", "channel": "c2", "used": "2020-01-01"}
    links.save()
    assert set(relay.Links(f).all) == {"k1"}  # unused for over a year
    f.write_text("{broken")
    with pytest.raises(ValueError):  # never start empty and overwrite everyone's link
        relay.Links(f)


def test_the_visitors_address():
    def of(peer, forwarded=None):
        return relay.Relay.address(SimpleNamespace(remote=peer, headers={"X-Forwarded-For": forwarded} if forwarded else {}))
    assert of("172.18.0.3", "6.6.6.6, 81.82.83.84") == "81.82.83.84"  # what the visitor made up doesn't count
    assert of("81.82.83.84", "1.2.3.4") == "81.82.83.84"


def test_the_shared_bot_needs_https(monkeypatch):
    for url, ok in [("https://bot.example.com/", "https://bot.example.com"), ("http://bot.example.com", ""), ("", ""), ("http://127.0.0.1:1", "http://127.0.0.1:1")]:
        monkeypatch.setenv("COACH_MIKE_SHARED_BOT", url)
        assert st.shared_bot() == ok


def test_a_token_of_your_own_goes_first_and_never_to_the_shared_bot(app, monkeypatch):  # noqa: F811
    monkeypatch.setenv("COACH_MIKE_SHARED_BOT", "https://bot.example.com")
    monkeypatch.setattr(Runner, "restart", lambda self: None)
    asked = []
    monkeypatch.setattr("coach_mike.discord_bot.requests.request", lambda *a, **k: asked.append((a, k)) or SimpleNamespace(raise_for_status=lambda: None, json=lambda: {}))
    app.discord = Runner(app)
    app.put_settings({"discord_connect": True})
    assert app.discord.shared and st.get_key(st.LINK_KEY).startswith("cm_")
    out = app.put_settings({"discord_key": "own-token-1234"})["discord"]
    assert not out["shared"] and out["key_set"] and not st.get_key(st.LINK_KEY)
    assert asked and "own-token" not in str(asked)
