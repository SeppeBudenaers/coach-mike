"""What Coach Mike looks like on Discord: cards, menus and buttons."""

from __future__ import annotations

import asyncio
import re

import discord
from discord import ui

from . import goal_text, reviews
from . import goals as rules
from .chat import FELT, Chat, Review
from .goals import GROUPS, KINDS

CORAL = discord.Colour(0xFF6B4A)
COLOURS = {"ride": discord.Colour(0xF28C28), "run": discord.Colour(0x2E9E6B), "swim": discord.Colour(0x2F80ED)}
ICONS = {"ride": "🚴", "run": "🏃", "swim": "🏊", "strength": "🏋️"}
OWN_WORDS = "free"  # the goal without a menu
MENU_TIME = 3600  # seconds before unused menus stop working


def cut(text: str, size: int) -> str:
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def pieces(text: str, size: int = 1900) -> list[str]:
    """Discord takes 2,000 characters a message: split at a paragraph, line or space."""
    out = []
    text = text.strip()
    while len(text) > size:
        at = max(text.rfind(sep, size // 2, size) for sep in ("\n\n", "\n", " "))
        at = at if at > 0 else size
        out.append(text[:at].rstrip())
        text = text[at:].lstrip()
    return out + [text] if text else out


def plain(text) -> str:
    """Names of activities and goals can hold anything: show them as they are, without formatting or links."""
    return discord.utils.escape_markdown(str(text))


# --- cards -----------------------------------------------------------------------------
def review_card(r: Review) -> discord.Embed:
    s = r.facts["session"]
    e = discord.Embed(title=cut(f"{ICONS.get(s['sport'], '💪')} {plain(s['name'])}", 250), description=cut(r.text, 4000),
                      colour=COLOURS.get(s["sport"], CORAL))
    for label, value in reviews.rows(r.facts):
        e.add_field(name=label, value=value)
    e.set_footer(text=s["start"])
    return e


def week_card(facts: dict, text: str) -> discord.Embed:
    e = discord.Embed(title="Your week", description=cut(text, 4000), colour=CORAL)
    t = facts["totals"]
    for label, value in (("Sessions", t["sessions"]), ("Time", t["time"]), ("Load", t["load"])):
        e.add_field(name=label, value=str(value))
    e.set_footer(text=facts["week"])
    return e


def bar(progress: float) -> str:
    n = max(0, min(10, int(progress * 10)))
    return "█" * n + "░" * (10 - n)


def goal_state(info: dict) -> str:
    if info["missing"]:
        return "Still to fill in: " + " and ".join(info["missing"])
    if info["progress"] is None:
        return "Not measured yet"
    if info["progress"] >= 1:
        return bar(1) + (" You look ready" if info["estimate"] else " Reached")
    return f"{bar(info['progress'])} {int(info['progress'] * 100)}%"


def goal_card(goal: dict, info: dict, problems: list[str] = (), heading: str = "") -> discord.Embed:
    kind = KINDS.get(goal.get("kind"))
    where = [GROUPS[kind["group"]] if kind else "Your own words", f"priority {goal.get('priority', 'B')}", goal_text.when_label(goal.get("date"))]
    e = discord.Embed(title=cut(plain(goal.get("title") or "A goal in your own words"), 250), colour=COLOURS.get(goal.get("sport"), CORAL),
                      description="\n".join(x for x in [heading, " · ".join(w for w in where if w), goal_state(info) if kind else ""] if x))
    for title, rows in (("What it takes", info["needs"]), ("Where you are", info["now"])):
        if rows:
            e.add_field(name=title, inline=False, value=cut("\n".join(f"**{a}:** {b}" + (f" ({c})" if c else "") for a, b, c in rows), 1000))
    if info["note"]:
        e.add_field(name="Note", value=cut(info["note"], 1000), inline=False)
    if problems:
        e.add_field(name="⚠️ Couldn't use this", value=cut("\n".join(problems), 1000), inline=False)
    return e


def remove_card(goal: dict) -> discord.Embed:
    return discord.Embed(title=cut(plain(goal["title"]), 250), description="Remove this goal? This can't be undone.", colour=CORAL)


# --- how a session felt: these buttons keep working after a restart --------------------------
class FeltButton(ui.DynamicItem[ui.Button], template=r"felt:(?P<ts>\d+):(?P<how>[a-z]+)"):
    def __init__(self, ts: int, how: str):
        self.ts, self.how = ts, how
        super().__init__(ui.Button(label=FELT[how], custom_id=f"felt:{ts}:{how}",
                                   style=discord.ButtonStyle.danger if how == "pain" else discord.ButtonStyle.secondary))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["ts"]), match["how"])

    async def interaction_check(self, interaction) -> bool:
        return await interaction.client.allowed(interaction)

    async def callback(self, interaction) -> None:
        await interaction.response.edit_message(view=felt_view(self.ts, self.how))
        reply = await asyncio.to_thread(interaction.client.chat.set_felt, self.ts, self.how)
        await interaction.followup.send(reply)


def felt_view(ts: int, chosen: str | None = None) -> ui.View:
    v = ui.View(timeout=None)
    for how in FELT:
        b = FeltButton(ts, how)
        if how == chosen:
            b.item.style = discord.ButtonStyle.success
        v.add_item(b)
    return v


class Private(ui.View):
    """Menus only the athlete can use."""

    def __init__(self, chat: Chat):
        super().__init__(timeout=MENU_TIME)
        self.chat = chat

    def button(self, label: str, action, style=discord.ButtonStyle.secondary, off: bool = False) -> None:
        b = ui.Button(label=label, style=style, disabled=off, row=4)
        b.callback = action
        self.add_item(b)

    async def interaction_check(self, interaction) -> bool:
        return await interaction.client.allowed(interaction)

    async def on_error(self, interaction, error, item) -> None:
        await interaction.client.sorry(interaction, error)


# --- setting a goal ------------------------------------------------------------------------
class Menu(ui.Select):
    """A dropdown that hands the choice to a function."""

    def __init__(self, placeholder: str, options: dict[str, str], chosen: str | None, row: int, picked):
        super().__init__(placeholder=cut(placeholder, 150), row=row, options=[
            discord.SelectOption(label=cut(label, 100), value=v, default=v == chosen) for v, label in options.items()])
        self.picked = picked

    async def callback(self, interaction) -> None:
        self.picked(self.values[0])
        await self.view.show(interaction)


def _as_text(field: dict, value) -> str | None:
    if value is None:
        return None
    return rules.clock(value) if field["type"] == "time" else f"{value:g}" if abs(value) < 1e5 else str(value)


class Details(ui.Modal):
    """The numbers of a goal, its date and its priority. Discord has no menus for numbers, so these are typed."""

    def __init__(self, view: "GoalView"):
        super().__init__(title="Fill in your goal")
        self.view_, g, self.inputs = view, view.goal, {}
        if g.get("kind"):
            for f in KINDS[g["kind"]]["fields"]:
                if f["type"] == "select":
                    continue
                unit = {"w": "W", "wkg": "W/kg"}[g["unit"]] if f["key"] == "value" else f.get("unit")
                hint = ("h:mm:ss, like 1:05:00" if f["hours"] else "m:ss, like 5:30") if f["type"] == "time" else (
                    "a number" if f["key"] == "value" else f"{rules._n(f['min'], 1)} to {rules._n(f['max'])}")
                self._ask(f["key"], f["label"] + (f" ({unit})" if unit else ""), hint, _as_text(f, g.get(f["key"])))
        else:
            self._ask("title", "Your goal", "in your own words", g.get("title"), 100)
        self._ask("date", "When (you can leave this empty)", "12 May 2027, June, next summer", goal_text.when_label(g.get("date")) or None)
        self._ask("priority", "Priority: A, B or C", "A is the most important", g.get("priority", "B"), 1)

    def _ask(self, key: str, label: str, hint: str, value: str | None, size: int = 40) -> None:
        box = ui.TextInput(placeholder=hint, default=value, required=False, max_length=size)
        self.inputs[key] = box
        self.add_item(ui.Label(text=cut(label, 45), component=box))

    async def on_submit(self, interaction) -> None:
        self.view_.fill_in({k: str(box.value or "").strip() for k, box in self.inputs.items()})
        await self.view_.show(interaction)


class GoalView(Private):
    """Sport, kind and choices from menus, numbers in a form, then Save. Every change shows what the goal takes."""

    def __init__(self, chat: Chat, goal: dict | None = None, heading: str = ""):
        super().__init__(chat)
        self.heading, self.problems, self.data = heading, [], None
        self.goal = dict(goal or {})
        self.goal.setdefault("priority", "B")
        kind = self.goal.get("kind")
        self.group = KINDS[kind]["group"] if kind else "other" if self.goal.get("title") else None
        self.message: discord.Message | None = None
        self.build()

    # what the menus change
    def pick_group(self, group: str) -> None:
        self.group = group
        self.pick_kind(OWN_WORDS if group == "other" else next(k for k, v in KINDS.items() if v["group"] == group))

    def pick_kind(self, kind: str) -> None:
        """Another kind keeps only what belongs to every goal."""
        self.problems = []
        self.goal = {k: v for k, v in self.goal.items() if k in ("id", "priority", "date")}
        if kind == OWN_WORDS:
            self.goal["type"] = "free"
        else:
            self.goal = rules.tidy({**self.goal, "kind": kind})

    def pick_choice(self, key: str, value: str) -> None:
        if key == "unit" and self.goal.get("unit") != value:
            self.goal.pop("value", None)  # 280 W isn't 280 W/kg
        self.goal[key] = value
        self.goal = rules.tidy(self.goal)

    def fill_in(self, answers: dict[str, str]) -> None:
        self.problems, answers = [], dict(answers)
        when, priority = answers.pop("date", ""), answers.pop("priority", "").upper()
        if self.goal.get("kind"):
            fields = [f for f in KINDS[self.goal["kind"]]["fields"] if f["key"] in answers]
            for f in sorted(fields, key=lambda f: f["type"] == "time"):  # a climb's height decides how its time is read
                wrong = goal_text.set_value(self.goal, f, answers[f["key"]])
                if wrong:
                    self.problems.append(wrong)
            self.goal = rules.tidy(self.goal)
        else:
            self.goal["title"] = answers.get("title", "")
        self.goal.pop("date", None)
        if when:
            read = goal_text.read_when(when)
            if read:
                self.goal["date"] = read
            else:
                self.problems.append(f"When: I can't read '{when}'")
        if priority in ("A", "B", "C"):
            self.goal["priority"] = priority
        elif priority:
            self.problems.append("Priority: pick A, B or C")

    @property
    def ready(self) -> bool:
        if self.goal.get("kind"):
            return not rules.missing(self.goal)
        return bool(self.goal.get("title", "").strip())

    def build(self) -> None:
        self.clear_items()
        self.add_item(Menu("Pick a category", GROUPS, self.group, 0, self.pick_group))
        kind = self.goal.get("kind")
        if self.group and self.group != "other":
            kinds = {k: v["label"] for k, v in KINDS.items() if v["group"] == self.group}
            self.add_item(Menu("What kind of goal?", kinds, kind, 1, self.pick_kind))
        if kind:
            row = 2
            for f in KINDS[kind]["fields"]:
                if f["type"] == "select":
                    labels = {k: f"{f['label']}: {v}" for k, v in f["options"].items()}
                    self.add_item(Menu(f["label"], labels, self.goal.get(f["key"]), row, lambda v, key=f["key"]: self.pick_choice(key, v)))
                    row += 1
        if self.group:
            self.button("Fill in", self.details, discord.ButtonStyle.secondary if self.ready else discord.ButtonStyle.primary)
            self.button("Save goal", self.save, discord.ButtonStyle.success, not self.ready)
        self.button("Cancel", self.cancel)

    async def card(self) -> discord.Embed:
        if not self.group:
            return discord.Embed(title="New goal", description=self.heading or "Pick a category to start.", colour=CORAL)
        self.data = self.data or await asyncio.to_thread(self.chat.data)  # read once: the menus should react quickly
        info = (await asyncio.to_thread(self.chat.evaluate, self.goal, self.data) if self.goal.get("kind") else
                {"needs": [], "now": [], "progress": None, "note": "", "missing": [], "estimate": False})
        return goal_card(self.goal, info, self.problems, self.heading)

    async def show(self, interaction) -> None:
        """Redraw the card after a change."""
        self.message = interaction.message or self.message
        await interaction.response.defer()  # working out the goal can take longer than Discord waits
        self.build()
        await interaction.edit_original_response(embed=await self.card(), view=self)

    async def details(self, interaction) -> None:
        await interaction.response.send_modal(Details(self))

    async def save(self, interaction) -> None:
        await interaction.response.defer()
        new = not any(g["id"] == self.goal.get("id") for g in self.chat.goals())
        saved = await asyncio.to_thread(self.chat.save_goal, self.goal)
        self.heading, self.goal, self.problems = ("✅ Goal saved" if new else "✅ Goal changed"), saved, []
        warnings = [w for w in self.chat.app.profile.warnings() if f"'{saved['id']}'" in w]
        self.problems = [re.sub(r"^Goal '.*?': ", "", w).capitalize() for w in warnings]
        await interaction.edit_original_response(embed=await self.card(), view=None)
        self.stop()

    async def cancel(self, interaction) -> None:
        await interaction.response.edit_message(content="Okay, nothing changed.", embed=None, view=None)
        self.stop()

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class RemoveView(Private):
    """Really remove this goal?"""

    def __init__(self, chat: Chat, goal_id: str):
        super().__init__(chat)
        self.goal_id = goal_id
        self.button("Remove goal", self.remove, discord.ButtonStyle.danger)
        self.button("Keep it", self.keep)

    async def remove(self, interaction) -> None:
        await interaction.response.defer()
        title = await asyncio.to_thread(self.chat.remove_goal, self.goal_id)
        await interaction.edit_original_response(content=f"Removed: {plain(title)}", embed=None, view=None)
        self.stop()

    async def keep(self, interaction) -> None:
        await interaction.response.edit_message(content="Okay, it stays.", embed=None, view=None)
        self.stop()


class GoalsView(Private):
    """All goals, with a menu to open one and change or remove it."""

    def __init__(self, chat: Chat):
        super().__init__(chat)
        self.chosen = None
        self.build()

    def build(self) -> None:
        self.clear_items()
        goals = self.chat.goals()
        if goals:
            self.add_item(Menu("Open a goal", {g["id"]: g["title"] or g["id"] for g in goals[:25]}, self.chosen, 0, self.pick))
        if self.chosen:
            self.button("Change", self.change)
            self.button("Remove", self.remove, discord.ButtonStyle.danger)
        self.button("New goal", self.new, discord.ButtonStyle.primary)

    def pick(self, goal_id: str) -> None:
        self.chosen = goal_id

    def _goal(self) -> dict:
        g = next((g for g in self.chat.goals() if g["id"] == self.chosen), None)
        if not g:
            raise ValueError("That goal is gone. Send /goals to see the ones you have.")
        return g

    async def card(self) -> discord.Embed:
        def work():
            data, goals = self.chat.data(), self.chat.goals()
            return [(g, self.chat.evaluate(g, data)) for g in goals]
        pairs = await asyncio.to_thread(work)
        if self.chosen:
            for g, info in pairs:
                if g["id"] == self.chosen:
                    return goal_card(g, info)
        lines = [f"**{plain(g['title'])}**\n{goal_state(info) if g.get('kind') else 'In your own words'}" for g, info in pairs]
        return discord.Embed(title="Your goals", description=cut("\n\n".join(lines), 4000) or "No goals yet. Even a monster needs something to chase.",
                             colour=CORAL)

    async def show(self, interaction) -> None:
        await interaction.response.defer()
        self.build()
        await interaction.edit_original_response(embed=await self.card(), view=self)

    async def _open(self, interaction, view: ui.View, embed: discord.Embed | None = None) -> None:
        await interaction.response.defer()
        await interaction.edit_original_response(embed=embed or await view.card(), view=view)
        self.stop()

    async def change(self, interaction) -> None:
        await self._open(interaction, GoalView(self.chat, self._goal()))

    async def remove(self, interaction) -> None:
        g = self._goal()
        await self._open(interaction, RemoveView(self.chat, g["id"]), remove_card(g))

    async def new(self, interaction) -> None:
        await self._open(interaction, GoalView(self.chat))
