"""Coach Mike on Discord: a private chat with one person, the athlete.

The bot runs in its own thread next to the web app. It only talks in direct messages, and only to the person who sent
it the link code from Settings, because everything it says is about their training.

It's either a bot of your own (with its token), or the shared Coach Mike bot. The shared one runs on a server (relay.py) that
passes messages on: this side then connects there with a key of its own, and everything else works the same.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import threading
import time
import traceback
from datetime import datetime

import discord
import requests
from discord import app_commands

from . import settings as st
from .discord_views import FeltButton, GoalsView, GoalView, RemoveView, felt_view, pieces, plain, remove_card, review_card, week_card

LOST = 20  # seconds without a connection before Settings says so
ELSEWHERE = 4013  # close code of the shared bot: this Coach Mike also runs in another place
RETRY = (5, 10, 20, 40, 60)  # seconds between attempts when Discord can't be reached
HELLO = ("Hi {name}, I'm Coach Mike! 👋 From now on this is our private chat.\n\n"
         "After every session I'll send you a review. You can ask me about your session, week or form, or text me a goal, like "
         "\"I want to run 10K under 50 minutes by June\".\n\n{help}")
HELP = ("`/goal` set a goal, from menus or in your own words\n`/goals` see, change or remove your goals\n`/review` your last session\n"
        "`/week` your week so far\n`/status` how fresh you are\n`/forget` clear our conversation")


class CoachBot(discord.Client):
    def __init__(self, app, runner, shared: str = ""):
        # Direct messages come with their text, so this needs none of Discord's privileged intents.
        super().__init__(intents=discord.Intents(guilds=True, dm_messages=True), allowed_mentions=discord.AllowedMentions.none())
        self.app, self.chat, self.runner = app, app.chat, runner
        self.tree = app_commands.CommandTree(self)
        self.turn = asyncio.Lock()  # one answer or review at a time, in order
        self.checked_hour = None
        self.shared = shared
        if shared:
            self._use(shared)
        self._commands()

    def _use(self, url: str) -> None:
        """Talk to the shared bot's server instead of to Discord. Only this bot, so a token of your own can never end up there."""
        request, connect = self.http.request, self.http.ws_connect

        async def request_there(route, **kw):
            route.url = url + "/api/v10" + route.url.removeprefix(discord.http.Route.BASE)
            return await request(route, **kw)

        async def connect_there(_url, **kw):
            return await connect(url.replace("http", "ws", 1) + "/gateway", **kw)
        self.http.request, self.http.ws_connect = request_there, connect_there

    # --- who may talk ------------------------------------------------------------------
    async def allowed(self, interaction) -> bool:
        if str(interaction.user.id) == self.runner.config.get("owner"):
            return True
        await interaction.response.send_message("I only talk with my own athlete. Is that you? Open Settings > Connections in Coach Mike "
                                                "and send me the link code.", ephemeral=True)
        return False

    async def owner(self) -> discord.User | None:
        uid = self.runner.config.get("owner")
        return (self.get_user(int(uid)) or await self.fetch_user(int(uid))) if uid else None

    async def sorry(self, interaction, error: Exception) -> None:
        """Say what went wrong instead of Discord's 'interaction failed'."""
        error = getattr(error, "original", error)
        if not isinstance(error, ValueError):
            traceback.print_exception(error)
        text = str(error) if isinstance(error, ValueError) else "Something went wrong on my side. Try again in a minute."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            pass

    # --- starting ------------------------------------------------------------------------
    async def setup_hook(self) -> None:
        self.add_dynamic_items(FeltButton)
        if not self.shared:  # the shared bot has its commands already
            await self.tree.sync()
        self.clock = asyncio.create_task(self._every_minute())

    async def on_ready(self) -> None:
        while not self.is_closed():
            try:
                await asyncio.to_thread(self.runner.online, self)
                break
            except ValueError as e:  # the shared bot didn't say who's linked
                self.runner.warn(str(e))
                await asyncio.sleep(10)
        await self.new_data()

    async def on_resumed(self) -> None:
        await self.on_ready()

    async def on_disconnect(self) -> None:
        self.runner.lost(self)

    # --- messages --------------------------------------------------------------------------
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is not None:
            return
        if not self.runner.config.get("owner"):
            if self.runner.link(message.content, message.author):
                await message.channel.send(HELLO.format(name=plain(message.author.display_name), help=HELP + (
                    "\n`/disconnect` stop, and delete the connection" if self.shared else "")))
                await asyncio.to_thread(self.chat.start)
            else:
                await message.channel.send("Hi! Are you my athlete? Open Settings > Connections in Coach Mike and send me the link code you see there.")
            return
        if str(message.author.id) != self.runner.config["owner"]:
            return
        if not message.content.strip():
            await message.channel.send("I can only read text for now.")
            return
        about = None
        if message.reference and message.reference.message_id:
            about = self.chat.load().get("cards", {}).get(str(message.reference.message_id))
        async with self.turn:
            try:
                async with message.channel.typing():
                    answer = await asyncio.to_thread(self.chat.answer, message.content, about)
                await self._send_answer(message.channel.send, answer)
            except discord.HTTPException:
                raise
            except Exception:
                traceback.print_exc()
                await message.channel.send("Something went wrong on my side. Try again in a minute.")

    async def _send_answer(self, send, answer) -> None:
        for text in pieces(answer.text):
            await send(text)
        if answer.remove:
            goal = next(g for g in self.chat.goals() if g["id"] == answer.remove)
            await send(embed=remove_card(goal), view=RemoveView(self.chat, goal["id"]))
        elif answer.goal or answer.pick_goal:
            view = GoalView(self.chat, answer.goal)
            view.message = await send(embed=await view.card(), view=view)

    # --- by itself ----------------------------------------------------------------------------
    async def new_data(self) -> None:
        """After a sync or an import: review the sessions that came in."""
        c = self.runner.config
        if not c.get("owner") or not c.get("reviews", True) or self.app.demo_data:
            return
        async with self.turn:
            try:
                data = await asyncio.to_thread(self.chat.data)
                for a in await asyncio.to_thread(self.chat.new_sessions, data):
                    review = await asyncio.to_thread(self.chat.review, a, data)
                    await self._send_review((await self.owner()).send, review)
                    await asyncio.to_thread(self.chat.mark_seen, a)
            except discord.Forbidden:
                self.runner.warn("Discord won't let me message you. Add me to a server you're in, and allow direct messages from its members.")
            except Exception:
                traceback.print_exc()  # what wasn't sent is tried again after the next sync

    async def _send_review(self, send, review) -> None:
        sent = await send(embed=review_card(review), view=felt_view(review.activity["ts"], self.chat.load().get("felt", {}).get(str(review.activity["ts"]))))
        await asyncio.to_thread(self.chat.reviewed, review)
        if sent:
            cards = {**self.chat.load().get("cards", {}), str(sent.id): review.activity["ts"]}
            self.chat.update(cards=dict(list(cards.items())[-200:]))

    async def _every_minute(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await self.on_time(datetime.now())
            except Exception:
                traceback.print_exc()
            await asyncio.sleep(60)

    async def on_time(self, now: datetime) -> None:
        """The weekly recap and check-ins."""
        c = self.runner.config
        if not c.get("owner") or self.app.demo_data:
            return
        monday = self.chat.recap_due(now) if c.get("weekly", True) else None
        if monday:
            async with self.turn:
                facts, text = await asyncio.to_thread(self.chat.week, monday)
                if facts["totals"]["sessions"]:  # after an empty week the check-in is kinder than a recap
                    await (await self.owner()).send(embed=week_card(facts, text))
                    self.chat.remember("coach", f"[Weekly recap] {text}")
                self.chat.update(weekly=monday.isoformat())
        if c.get("checkins", True) and self.checked_hour != (now.date(), now.hour):
            self.checked_hour = (now.date(), now.hour)
            due = await asyncio.to_thread(self.chat.check_in, now)
            if due:
                async with self.turn:
                    await (await self.owner()).send(due[0])
                    self.chat.remember("coach", due[0])
                    self.chat.update(checkin=due[1])

    # --- commands --------------------------------------------------------------------------------
    def _commands(self) -> None:
        bot, tree = self, self.tree

        def command(name: str, description: str):
            def wrap(fn):
                fn = app_commands.allowed_contexts(guilds=False, dms=True, private_channels=False)(fn)
                return tree.command(name=name, description=description)(fn)
            return wrap

        async def ready(interaction) -> bool:
            if not await bot.allowed(interaction):
                return False
            await interaction.response.defer(thinking=True)
            return True

        @command("goal", "Set a goal, from menus or in your own words")
        @app_commands.describe(text="For example: 10k under 50 minutes by June")
        async def goal(interaction: discord.Interaction, text: str | None = None):
            if not await ready(interaction):
                return
            answer = await asyncio.to_thread(bot.chat.goal_from_text, text) if text else None
            view = GoalView(bot.chat, answer and answer.goal, answer.text if answer else "")
            view.message = await interaction.followup.send(embed=await view.card(), view=view, wait=True)

        @command("goals", "See, change or remove your goals")
        async def goals(interaction: discord.Interaction):
            if await ready(interaction):
                view = GoalsView(bot.chat)
                await interaction.followup.send(embed=await view.card(), view=view)

        @command("review", "Review your last session")
        async def review(interaction: discord.Interaction):
            if not await ready(interaction):
                return
            async with bot.turn:
                r = await asyncio.to_thread(bot.chat.review)
                if not r:
                    await interaction.followup.send("I don't see any sessions yet.")
                    return

                async def send(**kw):
                    return await interaction.followup.send(wait=True, **kw)
                await bot._send_review(send, r)

        @command("week", "Your week so far")
        async def week(interaction: discord.Interaction):
            if await ready(interaction):
                facts, text = await asyncio.to_thread(bot.chat.week)
                await interaction.followup.send(embed=week_card(facts, text))

        @command("status", "Your fitness, fatigue and form")
        async def status(interaction: discord.Interaction):
            if await ready(interaction):
                await interaction.followup.send(await asyncio.to_thread(bot.chat.status))

        @command("forget", "Clear our conversation, so I start fresh")
        async def forget(interaction: discord.Interaction):
            if await ready(interaction):
                await asyncio.to_thread(bot.chat.forget)
                await interaction.followup.send("Done. I forgot what we talked about. Your goals and sessions are still here.")

        @command("help", "What I can do")
        async def help_(interaction: discord.Interaction):
            if await ready(interaction):
                await interaction.followup.send(HELP)

        @tree.error
        async def failed(interaction, error):
            await bot.sorry(interaction, error)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Menus from before a restart have nothing behind them any more: say so."""
        if interaction.type is not discord.InteractionType.component:
            return
        await asyncio.sleep(2)
        if not interaction.response.is_done():
            try:
                await interaction.response.send_message("That menu is too old. Send `/goal` or `/goals` to open a new one.", ephemeral=True)
            except discord.HTTPException:
                pass


class Runner:
    """Starts and stops the bot, and knows how it's doing for the Settings page."""

    def __init__(self, app):
        self.app, self.bot, self.loop, self.run = app, None, None, 0
        self.state, self.error, self.name, self.invite = "off", "", None, None
        self.lost_at = None
        self.code = self._new_code()

    @staticmethod
    def _new_code() -> str:
        letters = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
        return "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(2))

    @property
    def config(self) -> dict:
        return st.load().get("discord", {})

    def configure(self, **changes) -> None:
        s = st.load()
        s["discord"] = {k: v for k, v in {**s.get("discord", {}), **changes}.items() if v is not None}
        st.save(s)

    def link(self, text: str, user) -> bool:
        """The first person to send the code from Settings becomes the athlete."""
        if self.shared:  # the shared bot checked the code: it only passes on messages from the person who's linked
            self.configure(owner=str(user.id), owner_name=user.display_name)
            return True
        said = re.sub(r"[^A-Z0-9]", "", text.upper())
        if not secrets.compare_digest(said.encode(), self.code.replace("-", "").encode()):
            return False
        self.configure(owner=str(user.id), owner_name=user.display_name)
        self.code = self._new_code()
        return True

    def unlink(self) -> None:
        if self.shared:
            self._ask_shared("DELETE")
        self.configure(owner=None, owner_name=None)
        self.code = self._new_code()
        if self.shared:
            self.restart()

    # --- the shared bot ---------------------------------------------------------------------
    @property
    def shared(self) -> str:
        """The address of the shared bot when that's the one in use. A token of your own goes first."""
        return st.shared_bot() if self.config.get("shared") and not st.get_key(st.DISCORD_KEY) else ""

    def connect_shared(self) -> None:
        if not st.shared_bot():
            raise ValueError("There's no shared Coach Mike bot set up here. Use a bot of your own.")
        if not st.get_key(st.LINK_KEY):
            st.set_secret(st.LINK_KEY, "cm_" + secrets.token_urlsafe(32))
        self.configure(shared=True, owner=None, owner_name=None)
        self.restart()

    def disconnect_shared(self) -> None:
        note = ""
        if self.shared:
            try:
                self._ask_shared("DELETE")
            except ValueError:
                note = "Disconnected here, but the shared bot couldn't be reached. Send /disconnect to Coach Mike on Discord to delete it there too."
        self.configure(shared=None, owner=None, owner_name=None)
        st.clear_secret(st.LINK_KEY)
        self.restart()
        self.error = note

    def _ask_shared(self, method: str) -> dict:
        try:
            r = requests.request(method, self.shared + "/link", headers={"Authorization": "Bot " + st.get_key(st.LINK_KEY)}, timeout=10)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            raise ValueError("Couldn't reach the shared Coach Mike bot. Try again in a minute, or send /disconnect to Coach Mike on Discord.") from None

    def _check_shared(self) -> None:
        """The shared bot knows who's linked: you can also disconnect from Discord."""
        now = self._ask_shared("GET")
        self.code = now["code"]
        if now["user"] != self.config.get("owner"):
            self.configure(owner=now["user"], owner_name="you" if now["user"] else None)

    def view(self) -> dict:
        token, c = st.get_key(st.DISCORD_KEY), self.config
        if self.lost_at and time.monotonic() - self.lost_at > LOST:
            self.state, self.error = "error", f"Can't reach {'the shared Coach Mike bot' if self.shared else 'Discord'} right now. I keep trying."
        return {"shared": bool(self.shared), "can_share": bool(st.shared_bot()), "shared_url": st.shared_bot(), "key_set": bool(token), "key_hint": st.hint(token), "state": self.state, "error": self.error, "bot": self.name,
                "invite": self.invite, "linked": c.get("owner_name") if c.get("owner") else None,
                "code": self.code if self.state == "online" and not c.get("owner") else None,
                **{k: c.get(k, True) for k in ("reviews", "weekly", "checkins")}, "ai": bool(c.get("ai"))}

    # called by the bot
    def online(self, bot: CoachBot) -> None:
        if bot is self.bot:
            if bot.shared:
                self._check_shared()
            self.lost_at = None
            self.state, self.error, self.name = "online", "", str(bot.user)
            self.invite = f"https://discord.com/oauth2/authorize?client_id={bot.application_id}&scope=bot+applications.commands&permissions=0"

    def lost(self, bot: CoachBot) -> None:
        if bot is self.bot and self.state == "online":
            self.state, self.lost_at = "connecting", time.monotonic()

    def warn(self, text: str) -> None:
        self.error = text

    # called by the web app
    def restart(self) -> None:
        self.stop()
        token = st.get_key(st.LINK_KEY if self.shared else st.DISCORD_KEY)
        if token and not self.app.forced_demo:  # with --demo it would answer next to the real one
            self.state = "connecting"
            threading.Thread(target=self._thread, args=(token, self.run), daemon=True, name="discord").start()

    def stop(self) -> None:
        self.run += 1
        bot, loop = self.bot, self.loop
        self.bot = self.loop = self.name = self.invite = None
        self.state, self.error, self.lost_at = "off", "", None
        if bot and loop and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(bot.close(), loop)

    def new_data(self) -> None:
        if self.bot and self.loop and self.state == "online":
            asyncio.run_coroutine_threadsafe(self.bot.new_data(), self.loop)

    def _thread(self, token: str, run: int) -> None:
        tries = 0
        while run == self.run:
            started = time.monotonic()
            try:
                asyncio.run(self._connect(token, run))
            except discord.ConnectionClosed as e:
                if run == self.run:
                    self.state, self.lost_at = "error", None
                    if self.shared and e.code == ELSEWHERE:
                        self.error = ("Coach Mike is also running in another place with this same connection, so it stopped here. "
                                      "Close the other one and restart this one, or disconnect and connect again.")
                        return
                    self.error = "The connection was closed. I keep trying."
            except discord.LoginFailure:
                if run == self.run:
                    self.state = "error"
                    self.error = ("That's the Application ID, not the bot token. In the Developer Portal, go to Bot, press Reset Token "
                                  "and copy the long code it shows." if token.strip().isdigit() else
                                  "Discord refused the token. Copy it again from the Developer Portal.")
                return
            except Exception as e:
                if run == self.run:
                    self.state, self.lost_at = "error", None
                    where = "the shared Coach Mike bot" if self.shared else "Discord"
                    self.error = f"Couldn't reach {where} ({type(e).__name__}). I keep trying."
            tries = 0 if time.monotonic() - started > 300 else tries + 1  # it worked for a while: start over
            for _ in range(RETRY[min(max(tries - 1, 0), len(RETRY) - 1)]):
                if run != self.run:
                    return
                time.sleep(1)

    async def _connect(self, token: str, run: int) -> None:
        async with CoachBot(self.app, self, self.shared) as bot:
            if run != self.run:
                return
            self.bot, self.loop = bot, asyncio.get_running_loop()
            await bot.start(token)
