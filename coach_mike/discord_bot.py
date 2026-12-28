"""Coach Mike on Discord: a private chat with one person, the athlete.

The bot runs in its own thread next to the web app. It only talks in direct messages, and only to the person who sent
it the link code from Settings, because everything it says is about their training.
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
from discord import app_commands

from . import settings as st
from .discord_views import FeltButton, GoalsView, GoalView, RemoveView, felt_view, pieces, plain, remove_card, review_card, week_card

RETRY = 60  # seconds between attempts when Discord can't be reached
HELLO = ("Hi {name}, I'm Coach Mike! 👋 From now on this is our private chat.\n\n"
         "After every session I'll send you a review. You can ask me about your session, week or form, or text me a goal, like "
         "\"I want to run 10K under 50 minutes by June\".\n\n{help}")
HELP = ("`/goal` set a goal, from menus or in your own words\n`/goals` see, change or remove your goals\n`/review` your last session\n"
        "`/week` your week so far\n`/status` how fresh you are\n`/forget` clear our conversation")


class CoachBot(discord.Client):
    def __init__(self, app, runner):
        # Direct messages come with their text, so this needs none of Discord's privileged intents.
        super().__init__(intents=discord.Intents(guilds=True, dm_messages=True), allowed_mentions=discord.AllowedMentions.none())
        self.app, self.chat, self.runner = app, app.chat, runner
        self.tree = app_commands.CommandTree(self)
        self.turn = asyncio.Lock()  # one answer or review at a time, in order
        self.checked_hour = None
        self._commands()

    # --- who may talk ------------------------------------------------------------------
    async def allowed(self, interaction) -> bool:
        if str(interaction.user.id) == self.runner.config.get("owner"):
            return True
        await interaction.response.send_message("I only talk with my own athlete. Is that you? Open Settings > Discord in Coach Mike "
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
        await self.tree.sync()
        self.clock = asyncio.create_task(self._every_minute())

    async def on_ready(self) -> None:
        self.runner.online(self)
        await self.new_data()

    # --- messages --------------------------------------------------------------------------
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is not None:
            return
        if not self.runner.config.get("owner"):
            if self.runner.link(message.content, message.author):
                await message.channel.send(HELLO.format(name=plain(message.author.display_name), help=HELP))
                await asyncio.to_thread(self.chat.start)
            else:
                await message.channel.send("Hi! Are you my athlete? Open Settings > Discord in Coach Mike and send me the link code you see there.")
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
        said = re.sub(r"[^A-Z0-9]", "", text.upper())
        if not secrets.compare_digest(said.encode(), self.code.replace("-", "").encode()):
            return False
        self.configure(owner=str(user.id), owner_name=user.display_name)
        self.code = self._new_code()
        return True

    def unlink(self) -> None:
        self.configure(owner=None, owner_name=None)
        self.code = self._new_code()

    def view(self) -> dict:
        token, c = st.get_key(st.DISCORD_KEY), self.config
        return {"key_set": bool(token), "key_hint": st.hint(token), "state": self.state, "error": self.error, "bot": self.name,
                "invite": self.invite, "linked": c.get("owner_name") if c.get("owner") else None,
                "code": self.code if self.state == "online" and not c.get("owner") else None,
                **{k: c.get(k, True) for k in ("reviews", "weekly", "checkins")}, "ai": bool(c.get("ai"))}

    # called by the bot
    def online(self, bot: CoachBot) -> None:
        if bot is self.bot:
            self.state, self.error, self.name = "online", "", str(bot.user)
            self.invite = f"https://discord.com/oauth2/authorize?client_id={bot.application_id}&scope=bot+applications.commands&permissions=0"

    def warn(self, text: str) -> None:
        self.error = text

    # called by the web app
    def restart(self) -> None:
        self.stop()
        token = st.get_key(st.DISCORD_KEY)
        if token and not self.app.forced_demo:  # with --demo it would answer next to the real one
            self.state = "connecting"
            threading.Thread(target=self._thread, args=(token, self.run), daemon=True, name="discord").start()

    def stop(self) -> None:
        self.run += 1
        bot, loop = self.bot, self.loop
        self.bot = self.loop = self.name = self.invite = None
        self.state, self.error = "off", ""
        if bot and loop and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(bot.close(), loop)

    def new_data(self) -> None:
        if self.bot and self.loop and self.state == "online":
            asyncio.run_coroutine_threadsafe(self.bot.new_data(), self.loop)

    def _thread(self, token: str, run: int) -> None:
        while run == self.run:
            try:
                asyncio.run(self._connect(token, run))
            except discord.LoginFailure:
                if run == self.run:
                    self.state = "error"
                    self.error = ("That's the Application ID, not the bot token. In the Developer Portal, go to Bot, press Reset Token "
                                  "and copy the long code it shows." if token.strip().isdigit() else
                                  "Discord refused the token. Copy it again from the Developer Portal.")
                return
            except Exception as e:
                if run == self.run:
                    self.state, self.error = "error", f"Couldn't reach Discord ({type(e).__name__}). Trying again every minute."
            for _ in range(RETRY):
                if run != self.run:
                    return
                time.sleep(1)

    async def _connect(self, token: str, run: int) -> None:
        async with CoachBot(self.app, self) as bot:
            if run != self.run:
                return
            self.bot, self.loop = bot, asyncio.get_running_loop()
            await bot.start(token)
