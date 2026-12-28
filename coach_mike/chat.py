"""Conversations with Coach Mike: session reviews, answers, goals, weekly recaps and check-ins.

Nothing in here knows about Discord, so another chat app could use it too. What was said, which sessions were
reviewed and how they felt is kept in data/chat.json on this computer.
"""

from __future__ import annotations

import json
import re
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import goal_text, reviews, service
from . import goals as goal_rules
from . import settings as st
from .config import Profile

REVIEWED = ("ride", "run", "swim", "strength")
MIN_SECONDS = 10 * 60  # shorter ones (a warm-up, a ride to the shop) don't get a review
FRESH_DAYS = 3  # older sessions that turn up later (an import) don't get one either
SAME = 120  # seconds: two activities starting this close together are the same one
KEEP_MESSAGES, SHOW_MESSAGES = 200, 16
QUIET_DAYS = 5  # days without training before Coach Mike asks how it's going
FELT = {"easy": "Easy", "good": "Good", "hard": "Hard", "toomuch": "Too much", "pain": "Something hurts"}
FELT_REPLY = {
    "easy": "Noted: that felt easy.", "good": "Noted: that felt good.", "hard": "Noted: that felt hard.",
    "toomuch": "Noted: that was too much. Take it easy until you feel like yourself again.",
    "pain": "Noted. Don't train through pain: rest it, and see a doctor or physio if it's sharp, swollen or still there in a few days."}
CAN_DO = ("Ask me about your last session, your week, your form or your goals. Or text me a new goal, like "
          "\"10k under 50 minutes by June\".")
MORE = " Text me if you want to talk about it."


@dataclass
class Review:
    activity: dict
    facts: dict
    text: str


@dataclass
class Answer:
    """A reply, and the goal it wants to set, if any. Goals are only saved after the athlete presses Save."""

    text: str
    goal: dict | None = None  # a draft for the menus; one with an id changes that goal
    remove: str | None = None  # id of a goal to drop
    pick_goal: bool = False  # open the menus from the start


class Chat:
    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()

    # --- memory ------------------------------------------------------------------
    @property
    def file(self):
        return service.DATA / ("demo-chat.json" if self.app.demo_data else "chat.json")

    def load(self) -> dict:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def update(self, **changes) -> dict:
        with self.lock:
            s = {**self.load(), **changes}
            self.file.parent.mkdir(exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.file)
            return s

    def remember(self, who: str, text: str) -> None:
        with self.lock:
            log = self.load().get("messages", [])
            log.append({"at": datetime.now().isoformat(timespec="minutes"), "who": who, "text": text[:3000]})
            self.update(messages=log[-KEEP_MESSAGES:])

    def forget(self) -> None:
        self.update(messages=[], about=None)

    @property
    def ai(self) -> bool:
        """Claude writes the answers only when that's switched on for Discord. Until then they're fixed ones."""
        return bool(st.load().get("discord", {}).get("ai")) and self.app.engine != "rules"

    # --- data ----------------------------------------------------------------------
    def data(self) -> dict:
        with self.app.lock:
            return self.app.get_library({})

    def goals(self) -> list[dict]:
        return [g.model_dump(exclude_none=True) for g in self.app.profile.goals]

    def find(self, data: dict, ts: int | None = None) -> dict | None:
        """A session by its start time, or the latest one worth talking about."""
        acts = [a for a in data["activities"] if a["sport"] in REVIEWED and a["seconds"] >= MIN_SECONDS or ts is not None]
        if ts is not None:
            return next((a for a in acts if abs(a["ts"] - ts) < SAME), None)
        return acts[-1] if acts else None

    def facts(self, data: dict, a: dict) -> dict:
        trace = None
        try:
            trace = self.app.get_activity({"id": a["id"]})
        except (ValueError, KeyError):  # only a summary, no file
            pass
        felt = self.load().get("felt", {}).get(str(a["ts"]))
        return reviews.facts(data, a, self.goals(), trace, FELT.get(felt))

    # --- reviews ----------------------------------------------------------------------
    def new_sessions(self, data: dict | None = None, now: float | None = None) -> list[dict]:
        """Sessions that still need a review, oldest first. The first look only remembers what's already there."""
        data, now = data or self.data(), now or time.time()
        with self.lock:
            seen = self.load().get("seen")
            if seen is None:
                self.update(seen=[a["ts"] for a in data["activities"]][-1000:])
                return []
            new = [a for a in data["activities"] if not any(abs(a["ts"] - t) < SAME for t in seen)]
            due = [a for a in new if a["sport"] in REVIEWED and a["seconds"] >= MIN_SECONDS and a["ts"] > now - FRESH_DAYS * 86400]
            skip = [a["ts"] for a in new if a not in due]
            if skip:
                self.update(seen=(seen + skip)[-2000:])
            return due

    def start(self) -> None:
        """A new athlete: what's there already doesn't need a review, and last week doesn't need a recap."""
        today = date.today()
        self.update(weekly=(today - timedelta(days=today.weekday() + 7)).isoformat())
        self.new_sessions()

    def mark_seen(self, a: dict) -> None:
        with self.lock:
            self.update(seen=(self.load().get("seen") or []) + [a["ts"]])

    def review(self, a: dict | None = None, data: dict | None = None) -> Review | None:
        """The review of a session, or of the latest one."""
        data = data or self.data()
        a = a or self.find(data)
        if not a:
            return None
        f = self.facts(data, a)
        return Review(a, f, self._write("review", f, reviews.plain))

    def reviewed(self, r: Review) -> None:
        """Call this once the review has reached the athlete: the talk that follows is about this session."""
        self.remember("coach", f"[Review of {r.facts['session']['name']}, {r.facts['session']['start']}] {r.text}")
        self.update(about=r.activity["ts"])

    def _write(self, task: str, facts: dict, plain) -> str:
        """Claude's words when there is one, the plain version otherwise. A review never fails because Claude does."""
        if not self.ai:
            return plain(facts)
        try:
            return getattr(self.app.coach, task)(facts) or plain(facts)
        except Exception as e:
            print(f"Claude couldn't write this {task}, so it was written without AI: {e!a}")
            return plain(facts)

    def set_felt(self, ts: int, how: str) -> str:
        if how not in FELT:
            raise ValueError("Unknown answer.")
        with self.lock:
            felt = self.load().get("felt", {})
            felt[str(ts)] = how
            self.update(felt=dict(list(felt.items())[-300:]), about=ts)
        self.remember("athlete", f"(pressed a button) That session felt: {FELT[how]}")
        reply = FELT_REPLY[how] + (MORE if self.ai else "")
        self.remember("coach", reply)
        return reply

    # --- talking -----------------------------------------------------------------------
    def context(self, data: dict) -> dict:
        """What Claude gets to see for a chat message: recent sessions, form and goals, not the whole history."""
        s, today = self.load(), date.fromisoformat(data["today"])
        month = (today - timedelta(days=28)).isoformat()
        felt = s.get("felt", {})
        goals = self.goals()
        out = {"now": datetime.now().strftime("%Y-%m-%d %H:%M (%A)"), "athlete_numbers": data["numbers"],
               "form": reviews._form(data),
               "sessions_last_4_weeks": [
                   {k: v for k, v in {"day": a["start"][:10], "sport": a["sport"], "name": a.get("name"), "time": reviews.hm(a["seconds"]),
                                      "km": a["km"], "load": a["load"], "avg_hr": a.get("hr"), "normalized_power": a.get("np"),
                                      "effort": reviews.effort(a, data["numbers"]), "felt": FELT.get(felt.get(str(a["ts"])))}.items() if v is not None}
                   for a in data["activities"] if a["start"][:10] > month],
               "goals": [self._goal_facts(g, data, goals) for g in goals]}
        about = s.get("about")
        a = self.find(data, about) if about and about > time.time() - 7 * 86400 else self.find(data)
        if a:
            out["session_being_discussed"] = self.facts(data, a)
        return out

    @staticmethod
    def _goal_facts(g: dict, data: dict, goals: list[dict]) -> dict:
        e = goal_rules.evaluate(g, data, goals)
        fields = {k: v for k, v in g.items() if k not in ("title", "type", "sport", "id")}
        return {"goal_id": g["id"], "title": g["title"], **fields, "progress": e["progress"], "what_it_takes": e["needs"],
                "where_they_are": e["now"], "note": e["note"]}

    def answer(self, text: str, about: int | None = None) -> Answer:
        """Reply to a message. about: the session it's about, when they replied to its review."""
        text = text.strip()[:4000]
        if about:
            self.update(about=about)
        history = [{"who": m["who"], "text": m["text"]} for m in self.load().get("messages", [])[-SHOW_MESSAGES:]]
        if not self.ai:
            out = self._plain_answer(text, about)
        else:
            try:
                data = self.data()
                out = self._from_claude(self.app.coach.chat(self.context(data), history, text), data)
            except Exception as e:
                traceback.print_exc()
                out = self._plain_answer(text, about)
                if not (out.goal or out.pick_goal):
                    return Answer(f"I couldn't think of an answer just now ({str(e)[:200]}). Try again in a minute.")
        self.remember("athlete", text)
        self.remember("coach", out.text)
        return out

    def _from_claude(self, r, data: dict) -> Answer:
        out, c = Answer(r.reply.strip() or "…"), r.goal_change
        if not c:
            return out
        mine = {g["id"]: g for g in self.goals()}
        if c.action == "remove":
            if c.goal_id in mine:
                out.remove = c.goal_id
            return out
        when = goal_text.clean_when(c.when)
        if c.kind in goal_rules.KINDS:
            g, _ = goal_text.draft(c.kind, {a.key: a.value for a in c.answers}, when, c.priority)
        elif c.title:
            g = {"type": "free", "title": c.title.strip()[:100], "priority": c.priority, **({"date": when} if when else {})}
        else:  # it wants a goal but didn't say which: let them pick
            out.pick_goal = True
            return out
        if c.action == "change" and c.goal_id in mine:
            g["id"] = c.goal_id
            old = mine[c.goal_id]
            if old.get("kind") == g.get("kind") == "weight" and old.get("current_kg"):
                g["current_kg"] = old["current_kg"]  # where they started doesn't change
        out.goal = g
        return out

    def _plain_answer(self, text: str, about: int | None = None) -> Answer:
        """Fixed answers: goals, a session, the week, form, or what you can ask."""
        def says(words: str) -> bool:
            return re.search(rf"\b(?:{words})\b", text, re.I) is not None

        # health first: "I want to run but my knee hurts" isn't a goal
        if says(r"hurts?|pain\w*|injur\w+|sick|ill|fever|sore throat|pijn|ziek|geblesseerd"):
            return Answer(FELT_REPLY["pain"].removeprefix("Noted. "))
        if re.match(r"\s*(?:what|which|show|list|how|wat|welke|toon|hoe)\b.*\b(?:goals|doelen)\b", text, re.I):
            return Answer(self.goal_lines())
        if goal_text.wants_goal(text):
            return self.goal_from_text(text)
        if says("goals?|doel(?:en)?"):
            return Answer(self.goal_lines())
        if says("week"):
            return Answer(reviews.plain_week(self.week_facts()))
        if says(r"tomorrow|intervals|rest|recover\w*|tired|fresh|form|fitness|fatigue|status|moe|morgen"):
            return Answer(self.status())
        if about or says("reviews?|sessions?|workouts?|training|(?:my|last) (?:ride|run|swim|race)|how did i do"):
            data = self.data()
            r = self.review(self.find(data, about) if about else None, data)
            if r:
                return Answer(f"**{r.facts['session']['name']}**, {r.facts['session']['start']}\n{r.text}")
            return Answer("I don't see any sessions yet.")
        if says("thanks?|thank you|thx|bedankt|merci"):
            return Answer("Anytime! 💪")
        if says("hi|hello|hey|hallo|hoi|good (?:morning|evening|afternoon)"):
            return Answer("Hey! " + CAN_DO)
        return Answer("I only know fixed answers for now, so I didn't get that. " + CAN_DO)

    def goal_lines(self) -> str:
        data, goals = self.data(), self.goals()
        if not goals:
            return "You have no goals yet. Text me one, like \"10k under 50 minutes by June\", or send `/goal`."
        out = []
        for g in goals:
            p = self.evaluate(g, data)["progress"]
            out.append(f"- {g['title']}" + (f": {int(p * 100)}%" if p is not None else ""))
        return "Your goals:\n" + "\n".join(out) + "\nSend `/goals` to change them."

    # --- goals ---------------------------------------------------------------------------
    def goal_from_text(self, text: str) -> Answer:
        """A goal with plain rules, for /goal and for when there's no AI."""
        data = self.data()
        g = goal_text.read(text, goal_rules.Now(data, []).kg, date.fromisoformat(data["today"]))
        if not g:
            return Answer("Tell me which goal: pick it from the menus.", pick_goal=True)
        gaps = goal_rules.missing(g)
        return Answer(f"Got it. Still to fill in: {' and '.join(gaps)}." if gaps else "Got it. Check it and press Save.", goal=g)

    def evaluate(self, goal: dict, data: dict | None = None) -> dict:
        data = data or self.data()
        others = [g for g in self.goals() if g["id"] != goal.get("id")]
        return goal_rules.evaluate(goal, data, [goal, *others])

    def save_goal(self, goal: dict) -> dict:
        """Add a goal, or change the one with the same id. Returns it as saved."""
        goal = {k: v for k, v in goal.items() if v not in (None, "")}
        if goal.get("kind") and goal_rules.missing(goal):
            raise ValueError("Fill in the " + " and ".join(goal_rules.missing(goal)) + " first.")
        now = goal_rules.Now(self.data(), []).kg if goal.get("kind") == "weight" and not goal.get("current_kg") else None
        with self.app.lock:
            p = self.app.profile.model_dump(exclude_none=True)
            ids = [g["id"] for g in p["goals"]]
            if now:
                goal["current_kg"] = now
            if goal.get("id") in ids:
                p["goals"][ids.index(goal["id"])] = goal
            else:
                goal["id"] = goal_text.new_id(goal, set(ids))
                p["goals"].append(goal)
            new = Profile.model_validate(p)
            self.app.save_profile(new)
        saved = next(g for g in new.goals if g.id == goal["id"]).model_dump(exclude_none=True)
        self.remember("athlete", f"(pressed Save) Goal saved: {saved['title']}")
        return saved

    def remove_goal(self, goal_id: str) -> str:
        with self.app.lock:
            p = self.app.profile.model_dump(exclude_none=True)
            gone = next((g for g in p["goals"] if g["id"] == goal_id), None)
            if not gone:
                raise ValueError("That goal is already gone.")
            p["goals"].remove(gone)
            self.app.save_profile(Profile.model_validate(p))
        self.remember("athlete", f"(pressed Remove) Goal removed: {gone['title']}")
        return gone["title"]

    # --- the week, form and check-ins --------------------------------------------------------
    def week_facts(self, monday: date | None = None, data: dict | None = None) -> dict:
        data = data or self.data()
        if not monday:
            today = date.fromisoformat(data["today"])
            monday = today - timedelta(days=today.weekday())
            if today == monday and not any(a["start"][:10] == today.isoformat() for a in data["activities"]):
                monday -= timedelta(days=7)  # on a Monday morning, "your week" is the one that just ended
        return reviews.week_facts(data, self.goals(), monday)

    def week(self, monday: date | None = None) -> tuple[dict, str]:
        f = self.week_facts(monday)
        return f, self._write("week", f, reviews.plain_week) if f["totals"]["sessions"] else reviews.plain_week(f)

    def status(self) -> str:
        data = self.data()
        f = reviews._form(data)
        if not f:
            return "I don't have any training to look at yet."
        word = "rest soon" if f["form"] < -25 else "training hard" if f["form"] < -10 else "balanced" if f["form"] <= 5 else "fresh"
        ratio = f" Acute to chronic ratio {f['acute_to_chronic']}." if f["acute_to_chronic"] else ""
        return f"Fitness {f['fitness']}, fatigue {f['fatigue']}, form {f['form']} ({word}).{ratio}\n{reviews.advice(f)}"

    @staticmethod
    def due_week(now: datetime) -> date | None:
        """The Monday of the week to recap: from Sunday 19:00, and on Monday if the app was off by then."""
        monday = now.date() - timedelta(days=now.weekday())
        if now.weekday() == 6 and now.hour >= 19:
            return monday
        return monday - timedelta(days=7) if now.weekday() == 0 and now.hour >= 8 else None

    def recap_due(self, now: datetime | None = None) -> date | None:
        monday = self.due_week(now or datetime.now())
        return monday if monday and (self.load().get("weekly") or "") < monday.isoformat() else None

    def check_in(self, now: datetime | None = None, data: dict | None = None) -> tuple[str, dict] | None:
        """A message for when they could use a hand, and what to remember once it's sent. At most one a day, in the daytime."""
        now, s = now or datetime.now(), self.load()
        if not 9 <= now.hour < 20 or s.get("checkin", {}).get("day") == now.date().isoformat():
            return None
        data, last = data or self.data(), s.get("checkin", {})
        acts = [a for a in data["activities"] if a["ts"] <= now.timestamp()]
        if not acts:
            return None
        synced = data.get("synced_at")
        if synced and now - datetime.fromisoformat(synced) > timedelta(days=1):
            return None  # the data is old, so silence says nothing
        newest = acts[-1]["ts"]
        quiet = (now - datetime.fromtimestamp(newest)).days
        usual = sum(a["ts"] > newest - 28 * 86400 for a in acts)
        if quiet >= QUIET_DAYS and usual >= 4 and last.get("after") != newest:
            return (f"It's been {quiet} days since I saw a session. Everything alright? If life got busy, 30 easy minutes is enough to get "
                    "going again. If you're ill or hurt, rest first, and tell me.",
                    {**last, "day": now.date().isoformat(), "after": newest})
        f = reviews._form(data)
        if f["form"] < -25 and (f["acute_to_chronic"] or 0) > 1.5 and (
                last.get("load") or "") < (now.date() - timedelta(days=7)).isoformat():
            return (f"Careful: your load of the last week is {f['acute_to_chronic']} times what you're used to, and your form is {f['form']}. "
                    "Take a rest day, or keep it really easy for a day or two. How are your legs?",
                    {**last, "day": now.date().isoformat(), "load": now.date().isoformat()})
        return None
