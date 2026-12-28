import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import pytest

from coach_mike import demo_library, library, service
from coach_mike import settings as st
from coach_mike.coach import ChatReply, CoachError, GoalAnswer, GoalChange
from coach_mike.discord_bot import Runner
from coach_mike.discord_views import KINDS, GoalView, pieces
from coach_mike.web import App
from fake_discord import ATHLETE, STRANGER, FakeDiscord


class FakeClaude:
    """Stands in for Claude: remembers what it was asked and answers what the test says."""

    def __init__(self, reply=None):
        self.asked, self.reply = [], reply or ChatReply(reply="Nice work.", goal_change=None)

    def review(self, facts):
        self.asked.append(facts)
        return "Claude's review: strong finish."

    def week(self, facts):
        return "Claude's week."

    def chat(self, context, history, text):
        self.asked.append((context, history, text))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def use(monkeypatch, claude: FakeClaude) -> FakeClaude:
    monkeypatch.setattr(App, "engine", "api")
    monkeypatch.setattr(App, "coach", claude)
    st.save({**st.load(), "discord": {**st.load().get("discord", {}), "ai": True}})
    return claude


@pytest.fixture
def app(monkeypatch, tmp_path):
    """The app with a year of made-up sessions that count as your own, and a rule-based coach."""
    monkeypatch.chdir(tmp_path)
    for key in ("INTERVALS_API_KEY", st.DISCORD_KEY, st.CLAUDE_KEY):
        monkeypatch.delenv(key, raising=False)
    st.save({"engine": "rules", "demo": False})
    a = App(None, None)
    for x in demo_library.activities()[-40:]:
        x["id"] = str(x["ts"])
        library._write(library.LIB / f"{x['id']}.json", x)
    library._write(library.REMOTE, {k: v for k, v in demo_library.remote().items()})
    assert not a.demo_data and a.engine == "rules"
    return a


def add_session(name="Zwift - Race", hours_ago=2, form=1.1) -> int:
    start = datetime.now() - timedelta(hours=hours_ago)
    a = demo_library._scaled(demo_library._templates()[name], form)
    a.update(ts=int(start.timestamp()), id=str(int(start.timestamp())), start=start.isoformat(timespec="seconds"), name=name)
    library._write(library.LIB / f"{a['id']}.json", a)
    return a["ts"]


@asynccontextmanager
async def online(app, monkeypatch, linked=True, token="good-token"):
    """The real bot, connected to the fake Discord."""
    monkeypatch.setenv(st.DISCORD_KEY, token)
    async with FakeDiscord() as d:
        d.patch(monkeypatch)
        app.discord = Runner(app)
        if linked:
            app.discord.configure(owner=ATHLETE, owner_name="Sam")
            app.chat.update(weekly="2999-01-01", checkin={"day": datetime.now().date().isoformat()})  # nothing by itself, unless a test wants it
            app.chat.new_sessions()
        app.discord.restart()
        await d.until(lambda: app.discord.state in ("online", "error"))
        assert app.discord.state == "online" or token != "good-token", app.discord.error
        try:
            yield d
        finally:
            thread_bot = app.discord.bot
            app.discord.stop()
            if thread_bot:
                await d.until(thread_bot.is_closed)


def embed(message):
    return message["embeds"][0]


# --- connecting -------------------------------------------------------------------------------
def test_linking_with_the_code_from_settings(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch, linked=False) as d:
            seen = app.discord.view()
            assert seen["state"] == "online" and seen["linked"] is None and "client_id=" in seen["invite"]
            assert d.intents == 1 << 0 | 1 << 12  # servers and direct messages: nothing privileged
            assert "link code" in (await d.text("hello"))["content"]
            assert "link code" in (await d.text("AAAA-AAAA", STRANGER))["content"]
            assert "I'm Coach Mike" in (await d.text(f" {seen['code'].lower()} "))["content"]
            seen = app.discord.view()
            await d.until(lambda: app.chat.load().get("seen") and app.chat.recap_due() is None)
            assert seen["linked"] == "Sam" and seen["code"] is None and app.discord.config["owner"] == ATHLETE
            # from now on nobody else gets an answer, not even with a code
            n = len(d.events)
            await d.dispatch("MESSAGE_CREATE", d.message({"id": STRANGER, "username": "x", "discriminator": "0", "avatar": None}, content="how is Sam?"))
            await asyncio.sleep(0.3)
            assert len(d.events) == n
            assert "only talk with my own athlete" in (await d.command("goals", STRANGER))["content"]
    asyncio.run(go())


def test_a_wrong_token_is_explained(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch, token="bad-token"):
            assert app.discord.state == "error" and "refused the token" in app.discord.error
        async with online(app, monkeypatch, token="123456789012345678"):
            assert app.discord.state == "error" and "Application ID" in app.discord.error
    asyncio.run(go())


def test_settings_keep_the_token_private(app, monkeypatch):
    monkeypatch.setattr(Runner, "restart", lambda self: None)
    app.discord = Runner(app)
    out = app.put_settings({"discord_key": "secret-token-1234", "discord": {"weekly": False, "owner": "666"}})
    assert out["discord"]["key_set"] and not out["discord"]["weekly"] and out["discord"]["reviews"]
    assert "secret-token" not in json.dumps(out) and "owner" not in app.discord.config
    assert "secret-token-1234" in st.ENV.read_text()
    assert not app.put_settings({"clear_discord_key": True})["discord"]["key_set"]


def test_demo_never_connects(app, monkeypatch):
    monkeypatch.setenv(st.DISCORD_KEY, "good-token")
    app.forced_demo = True
    r = Runner(app)
    r.restart()
    assert r.state == "off"


# --- reviews ------------------------------------------------------------------------------------
def test_a_review_after_every_session(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            await d.until(lambda: app.chat.load().get("seen"))
            assert not [e for e in d.events if e[0] == "message"]  # nothing about what was there already
            ts = add_session()
            app._new_data()
            card = (await d.until(lambda: [e[1] for e in d.events if e[0] == "message"]))[0]
            assert "Zwift - Race" in embed(card)["title"] and "New bests" in embed(card)["description"]
            assert {"Time", "Power", "Load"} <= {f["name"] for f in embed(card)["fields"]}
            await d.until(lambda: ts in app.chat.load()["seen"])
            app._new_data()  # the same data again: no second review
            await asyncio.sleep(0.4)
            assert len([e for e in d.events if e[0] == "message"]) == 1
            # say how it felt
            reply = await d.press(card, "Something hurts", kinds=("message",))
            assert "see a doctor" in reply["content"] and app.chat.load()["felt"] == {str(ts): "pain"}
            assert d.button(d.messages[card["id"]], "Something hurts")["style"] == 3
    asyncio.run(go())


def test_reviews_wait_until_they_can_be_sent(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            await d.until(lambda: app.chat.load().get("seen"))
            ts, d.dm_closed = add_session(), True
            app._new_data()
            await d.until(lambda: "allow direct messages" in app.discord.error)
            assert ts not in app.chat.load()["seen"]
            d.dm_closed = False
            app._new_data()
            await d.until(lambda: [e for e in d.events if e[0] == "message"])
    asyncio.run(go())


def test_which_sessions_get_a_review(app):
    assert app.chat.new_sessions() == []  # the first look
    fresh = add_session()
    add_session("Easy run", hours_ago=24 * 10)
    assert [a["ts"] for a in app.chat.new_sessions()] == [fresh]
    short = add_session("Easy run", hours_ago=5)
    f = library.LIB / f"{short}.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "seconds": 300}))
    assert [a["ts"] for a in app.chat.new_sessions()] == [fresh]
    app.chat.mark_seen({"ts": fresh + 40})  # the same session, from another source
    assert app.chat.new_sessions() == []


def test_claude_writes_the_review_and_plain_rules_take_over_when_it_fails(app, monkeypatch):
    claude = use(monkeypatch, FakeClaude())
    add_session()
    r = app.chat.review()
    assert r.text.startswith("Claude's review")
    f = claude.asked[0]
    assert len(f["start_to_end"]) == 10 and f["session"]["normalized_power"] and f["usual_last_4_weeks"] and f["records"]
    monkeypatch.setattr(claude, "review", lambda facts: (_ for _ in ()).throw(CoachError("down")))
    assert "This week so far" in app.chat.review().text


# --- talking ---------------------------------------------------------------------------------------
def test_a_conversation_about_the_session(app, monkeypatch):
    claude = use(monkeypatch, FakeClaude())

    async def go():
        async with online(app, monkeypatch) as d:
            await d.until(lambda: app.chat.load().get("seen"))
            race = add_session("Zwift - Race", 4)
            first = await d.command("review")
            add_session("Easy run", 1)
            await d.command("review")
            assert (await d.text("why did I fade?"))["content"] == "Nice work."
            context, history, text = claude.asked[-1]
            assert text == "why did I fade?" and context["session_being_discussed"]["session"]["name"] == "Easy run"
            assert any("Claude's review" in m["text"] for m in history)
            # replying to the older card is about that session
            await d.text("and this one?", reply_to=first["id"])
            context, history, _ = claude.asked[-1]
            assert context["session_being_discussed"]["session"]["name"] == "Zwift - Race" and history[-1]["text"] == "Nice work."
            assert app.chat.load()["about"] == race
            # it survives Claude being away
            claude.reply = CoachError("Claude Code isn't signed in.")
            assert "isn't signed in" in (await d.text("hello?"))["content"]
            await d.command("forget")
            assert app.chat.load()["messages"] == []
    asyncio.run(go())


def test_long_answers_are_split():
    text = "\n\n".join(["word " * 100] * 12)
    out = pieces(text)
    assert all(len(p) <= 1900 for p in out) and "".join("".join(out).split()) == "".join(text.split())
    assert pieces("x" * 5000)[0] == "x" * 1900 and pieces("") == []


def test_answers_without_ai(app):
    add_session()
    for text, expected in (("how was my last workout", "Zwift - Race"), ("how is my week", "session"), ("am I tired?", "Fitness"),
                           ("tell me a joke", "fixed answers"), ("my knee hurts", "doctor"),
                           ("I want to run but my knee hurts", "doctor"), ("will I be faster?", "fixed answers"), ("thanks!", "Anytime"),
                           ("hey mike", "Ask me about"), ("what are my goals", "no goals yet"), ("can I do intervals tomorrow?", "Fitness")):
        assert expected in app.chat.answer(text).text, text
    assert app.chat.answer("10k under 50 minutes").goal["time_s"] == 3000
    assert app.chat.answer("I ran 10k today, legs are dead").goal is None


# --- goals --------------------------------------------------------------------------------------------
def test_texting_a_goal_opens_the_card_and_save_keeps_it(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            first = await d.text("I want to run a sub 50 10k by June")
            assert "Check it" in first["content"]
            card = (await d.until(lambda: [m for m in d.messages.values() if m["components"]]))[0]
            assert embed(card)["title"] == "Run 10K under 50:00" and "What it takes" in [f["name"] for f in embed(card)["fields"]]
            assert app.profile.goals == []  # nothing is saved before Save
            done = await d.press(card, "Save goal")
            assert "Goal saved" in embed(done)["description"] and done["components"] == []
            g = app.profile.goals[0]
            assert (g.kind, g.time_s, g.id) == ("run_time", 3000, "run-time") and g.date.endswith("-06")
            assert json.loads(app.path.read_text(encoding="utf-8"))["goals"][0]["title"] == "Run 10K under 50:00"
    asyncio.run(go())


def test_setting_a_goal_with_only_the_menus(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            card = await d.command("goal")
            assert len(d.items(card)) == 2
            card = await d.pick(card, "zwift")
            card = await d.pick(card, "ride")
            card = await d.pick(card, "ride_climb")
            assert d.button(card, "Save goal")["disabled"] and "Still to fill in" in embed(card)["description"]
            card = await d.fill_in(card, length="7,5", height="600", time="1:05:00", when="12 May 2030", priority="a")
            assert "Couldn't use" not in json.dumps(card, ensure_ascii=False) and "12 May 2030" in embed(card)["description"]
            await d.press(card, "Save goal")
            g = app.profile.goals[0]
            assert (g.km, g.metres, g.time_s, g.priority, g.date) == (7.5, 600, 3900, "A", "2030-05-12")
            # wrong answers are explained, and the rest is kept
            card = await d.command("goal", text="10k under 50 minutes")
            card = await d.fill_in(card, time="soon", when="whenever", priority="Z")
            problems = embed(card)["fields"][-1]["value"]
            assert all(x in problems for x in ("can't read 'soon'", "can't read 'whenever'", "A, B or C"))
            card = await d.pick(card, "other")
            card = await d.fill_in(card, goal="Enjoy the Alps")
            await d.press(card, "Save goal")
            assert app.profile.goals[1].title == "Enjoy the Alps" and app.profile.goals[1].type == "free"
    asyncio.run(go())


def test_changing_and_removing_goals(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            app.chat.save_goal({"kind": "weight", "target_kg": 72})
            started = app.profile.goals[0].current_kg
            assert started and app.chat.save_goal({"kind": "ride_ftp", "unit": "w", "value": 280})["id"] == "ride-ftp"
            card = await d.command("goals")
            assert "Reach 72 kg" in embed(card)["description"]
            card = await d.pick(card, "weight")
            card = await d.press(card, "Change")
            card = await d.fill_in(card, weight="70")
            assert "Goal changed" in embed(await d.press(card, "Save goal"))["description"]
            assert [g.target_kg for g in app.profile.goals if g.kind == "weight"] == [70] and app.profile.goals[0].current_kg == started
            card = await d.pick(await d.command("goals"), "ride-ftp")
            card = await d.press(card, "Remove")
            assert len(app.profile.goals) == 2  # it asks first
            assert "Removed" in (await d.press(card, "Remove goal"))["content"]
            assert [g.id for g in app.profile.goals] == ["weight"]
    asyncio.run(go())


def test_claude_turns_a_wish_into_a_goal_but_only_the_athlete_saves_it(app, monkeypatch):
    change = GoalChange(action="add", goal_id=None, kind="ride_ftp", title=None, priority="A", when="2030 summer",
                        answers=[GoalAnswer(key="unit", value="wkg"), GoalAnswer(key="value", value="3.5"), GoalAnswer(key="hack", value="1")])
    claude = use(monkeypatch, FakeClaude(ChatReply(reply="Let's go for 3.5 W/kg.", goal_change=change)))
    a = app.chat.answer("I want to climb better")
    assert a.goal["title"] == "FTP of 3.5 W/kg" and a.goal["date"] == "2030 summer" and "hack" not in a.goal and app.profile.goals == []
    app.chat.save_goal(a.goal)
    # what doesn't fit the menus is left out, not saved
    change.answers, change.when = [GoalAnswer(key="value", value="99999")], "someday"
    a = app.chat.answer("more!")
    assert "value" not in a.goal and "date" not in a.goal
    with pytest.raises(ValueError, match="Fill in the target"):
        app.chat.save_goal(a.goal)
    change.kind = "made_up"
    assert app.chat.answer("hm").pick_goal
    change.action, change.goal_id = "remove", "ride-ftp"
    assert app.chat.answer("drop it").remove == "ride-ftp" and len(app.profile.goals) == 1
    change.goal_id = "nope"
    assert app.chat.answer("drop it").remove is None
    assert {g["goal_id"] for g in claude.asked[-1][0]["goals"]} == {"ride-ftp"}


def test_every_kind_of_goal_fits_in_discords_menus(app):
    async def go():
        for kind, spec in KINDS.items():
            v = GoalView(app.chat)
            v.pick_group(spec["group"])
            v.pick_kind(kind)
            v.build()
            rows = v.to_components()
            FakeDiscord.check({"components": rows})
            assert sum(f["type"] != "select" for f in spec["fields"]) <= 3, f"{kind}: a form holds 5 boxes, and 2 are taken"
            answers = {f["key"]: "0:55:00" if f["type"] == "time" and f["hours"] else "5:00" if f["type"] == "time" else str(max(f["min"], 60 if f["max"] > 60 else f["min"]))
                       for f in spec["fields"] if f["type"] != "select"}
            v.fill_in(answers)
            assert v.ready, (kind, v.problems)
            FakeDiscord.check({"embeds": [(await v.card()).to_dict()]})
    asyncio.run(go())


def test_old_menus_say_so_and_felt_buttons_survive_a_restart(app, monkeypatch):
    async def go():
        async with online(app, monkeypatch) as d:
            ts = add_session()
            app.chat.mark_seen({"ts": ts})
            old = await d.command("goal")
            card = await d.command("review")
        async with online(app, monkeypatch) as d2:
            d2.messages.update({old["id"]: old, card["id"]: card})
            assert "too old" in (await d2.press(old, "Cancel"))["content"]
            await d2.press(card, "Good", kinds=("message",))
            assert app.chat.load()["felt"][str(ts)] == "good"
    asyncio.run(go())


# --- by itself ----------------------------------------------------------------------------------------
def test_weekly_recap_once_a_week(app, monkeypatch):
    sunday = datetime.now() - timedelta(days=datetime.now().weekday() + 1)
    sunday = sunday.replace(hour=19, minute=5)

    async def go():
        async with online(app, monkeypatch) as d:
            bot = app.discord.bot
            app.discord.configure(checkins=False)

            async def at(now):
                await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(bot.on_time(now), app.discord.loop))
            app.chat.update(weekly="2000-01-01")
            n = len([e for e in d.events if e[0] == "message"])
            await at(sunday - timedelta(hours=1))
            assert len([e for e in d.events if e[0] == "message"]) == n
            await at(sunday)
            await at(sunday + timedelta(minutes=1))
            await at(sunday + timedelta(hours=14))  # Monday morning: already sent
            cards = [e[1] for e in d.events if e[0] == "message"][n:]
            assert len(cards) == 1 and embed(cards[0])["title"] == "Your week"
    asyncio.run(go())


def test_check_ins(app):
    noon = datetime.now().replace(hour=12, minute=0)
    data = app.chat.data()
    data["synced_at"] = None
    assert app.chat.check_in(noon.replace(hour=22), data) is None
    last = data["activities"][-1]["ts"]
    quiet = datetime.fromtimestamp(last).replace(hour=12) + timedelta(days=7)
    text, remember = app.chat.check_in(quiet, data)
    assert "since I saw a session" in text
    app.chat.update(checkin=remember)
    assert app.chat.check_in(quiet + timedelta(days=1), data) is None  # once per quiet spell
    data["synced_at"] = (quiet - timedelta(days=3)).isoformat()
    app.chat.update(checkin={})
    assert app.chat.check_in(quiet, data) is None  # no news from Intervals.icu isn't the same as no training
    # too much, too soon
    data["synced_at"] = None
    data["days"] = {"start": data["today"], "load": [1], "fitness": [40], "fatigue": [80], "acwr": [1.8]}
    data["activities"][-1]["ts"] = int(time.time()) - 86400 * 2
    now = datetime.fromtimestamp(time.time()).replace(hour=12)
    text, remember = app.chat.check_in(now, data)
    assert "1.8 times" in text
    app.chat.update(checkin=remember)
    assert app.chat.check_in(now + timedelta(days=3), data) is None


def test_demo_data_is_never_reviewed_by_itself(app, monkeypatch):
    monkeypatch.setattr(App, "demo_data", True)

    async def go():
        async with online(app, monkeypatch) as d:
            app.chat.update(seen=[])
            app._new_data()
            await asyncio.sleep(0.4)
            assert not [e for e in d.events if e[0] == "message"]
            assert "Your goals" == embed(await d.command("goals"))["title"]  # asking still works
    asyncio.run(go())
    assert service.DATA.joinpath("demo-chat.json").exists()


# --- on a server ------------------------------------------------------------------------------------------
def test_only_known_addresses_can_open_the_app(app, monkeypatch):
    import threading
    import urllib.error
    import urllib.request

    from coach_mike.web import Server, make_handler

    monkeypatch.setenv("COACH_MIKE_ALLOWED_HOSTS", "box.tail1.ts.net, 10.0.0.5:9000")
    server = Server(("127.0.0.1", 0), make_handler(app, 8765))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def status(host, origin=None):
        r = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/discord", headers={"Host": host, **({"Origin": origin} if origin else {})})
        try:
            return urllib.request.urlopen(r, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code
    try:
        assert [status(h) for h in ("localhost:8765", "box.tail1.ts.net", "10.0.0.5:9000", "evil.com")] == [200, 200, 200, 403]
        assert status("box.tail1.ts.net", "https://box.tail1.ts.net") == 200 and status("box.tail1.ts.net", "https://evil.com") == 403
    finally:
        server.shutdown()
        server.server_close()


def test_claude_code_keeps_only_its_own_sign_in(monkeypatch):
    from types import SimpleNamespace

    from coach_mike import coach

    seen = {}
    monkeypatch.setattr(coach, "find_claude_code", lambda: "claude")
    monkeypatch.setattr(coach.subprocess, "run", lambda args, env, **kw: seen.update(env) or SimpleNamespace(stdout='{"result": "hi"}', stderr=""))
    for k in ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_SESSION", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "x")
    assert coach.ask_claude_code([], "hello", "m") == "hi"
    assert "CLAUDE_CODE_OAUTH_TOKEN" in seen and not {"CLAUDE_CODE_SESSION", "ANTHROPIC_API_KEY"} & set(seen)


def test_monday_mornings_look_back_at_last_week(app):
    data = app.chat.data()
    monday = datetime.now().date() - timedelta(days=datetime.now().weekday())
    data["today"] = monday.isoformat()
    data["activities"] = [a for a in data["activities"] if a["start"][:10] < monday.isoformat()]
    assert app.chat.week_facts(data=data)["week"].startswith((monday - timedelta(days=7)).isoformat())


def test_the_load_ratio_is_explained_in_words(app):
    from coach_mike.reviews import _form

    def words(ratio):
        return _form({"days": {"start": "2027-01-01", "load": [1], "fitness": [40], "fatigue": [38], "acwr": [ratio]}}).get("last_7_days_compared_with_last_4_weeks")
    assert [words(r) for r in (0.73, 1.0, 1.4, 1.8, None)] == [
        "less training than usual", "about as much as usual", "more than usual", "far more than usual, be careful", None]


def test_fixed_answers_until_ai_is_switched_on(app, monkeypatch):
    claude = use(monkeypatch, FakeClaude())
    app.discord = Runner(app)
    assert app.put_settings({"discord": {"ai": False}})["discord"]["ai"] is False
    assert "fixed answers" in app.chat.answer("tell me a joke").text and "This week so far" in app.chat.review().text and claude.asked == []
    assert app.put_settings({"discord": {"ai": True}})["discord"]["ai"] is True
    assert app.chat.answer("tell me a joke").text == "Nice work."


def test_replying_to_an_older_card_is_about_that_session(app):
    race = add_session("Zwift - Race", 4)
    add_session("Easy run", 1)
    assert "Zwift - Race" in app.chat.answer("explain", about=race).text and "Easy run" in app.chat.answer("my last session?").text
