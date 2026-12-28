"""The local web app: a small JSON API plus a few static files, served on this computer only (127.0.0.1)."""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
import traceback
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

import requests
from pydantic import ValidationError

from . import demo_library, files
from . import goals as goal_rules
from . import library, service, sync
from . import settings as st
from .chat import Chat
from .coach import find_claude_code
from .config import Profile, default_profile_path, load_profile
from .intervals import IntervalsError, summarize_activity
from .rules import check_plan
from .workouts import WeekPlan

STATIC = Path(__file__).parent / "static"
LAYOUT_PAGES = ("overview", "swim", "bike", "run", "triathlon")
WIDGET_SIZES = ("fifth", "quarter", "third", "half", "wide", "full")
SYNC_EVERY = timedelta(minutes=15)  # how often to look for new activities
EXAMPLE = Path("profiles/example.json")
STARTER = {
    "$schema": "./profile.schema.json",
    "athlete": {"name": "", "language": "en"},
    "sports": ["ride"],
    "availability": {"weekly_hours_max": 5, "days": {
        "mon": {"minutes": 0}, "tue": {"minutes": 60}, "wed": {"minutes": 0}, "thu": {"minutes": 60},
        "fri": {"minutes": 0}, "sat": {"minutes": 90}, "sun": {"minutes": 60}}},
    "goals": [],
}


class App:
    def __init__(self, profile_path: str | None, demo: bool | None):
        path = Path(profile_path) if profile_path else default_profile_path()
        if not path.exists():  # first start: a blank profile the user fills in from Settings
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(STARTER, indent=2) + "\n", encoding="utf-8")
        self.path = path
        self.profile = load_profile(path)
        self.forced_demo = demo  # --demo on the command line wins over the saved setting
        self.plan: WeekPlan | None = None
        self.window: tuple[date, int] | None = None
        self.lock = threading.Lock()
        self.plan_lock = threading.Lock()
        self._ic = None
        self._coach = None
        self._synced_at: datetime | None = None
        self.chat = Chat(self)
        self.discord = None  # started by serve()

    # --- mode and clients ----------------------------------------------------
    @property
    def demo(self) -> bool:
        if self.forced_demo is not None:
            return self.forced_demo
        saved = st.load().get("demo")
        return (not st.get_key(self.profile.intervals.api_key_env)) if saved is None else bool(saved)

    def reset(self) -> None:
        self._ic = self._coach = None
        self.plan = self.window = None

    @property
    def ic(self):
        if self._ic is None:
            if self.demo:
                from .demo import FakeIntervals

                self._ic = FakeIntervals(self.profile)
            else:
                from .intervals import IntervalsClient

                key = st.get_key(self.profile.intervals.api_key_env)
                if not key:
                    raise ValueError("Connect Intervals.icu first: Settings > Connections.")
                self._ic = IntervalsClient(key, self.profile.intervals.athlete_id)
        return self._ic

    @property
    def engine(self) -> str:
        """rules (no AI) | claude_code (your Claude subscription) | api (Claude API key)."""
        if self.demo:
            return "rules"
        saved = st.load().get("engine")
        if saved in ("rules", "claude_code", "api"):
            return saved
        if st.get_key(st.CLAUDE_KEY):
            return "api"
        return "claude_code" if find_claude_code() else "rules"

    @property
    def coach(self):
        if self._coach is None:
            if self.engine == "rules":
                from .demo import DemoCoach

                self._coach = DemoCoach(self.profile)
            else:
                from .coach import Coach

                self._coach = Coach(self.profile, engine=self.engine)
        return self._coach

    # --- calendar management -------------------------------------------------
    # Demo mode keeps its own manager state and files, so it can never act on the real calendar.
    def _mkey(self) -> str:
        return "demo_manager" if self.demo else "manager"

    def _mload(self) -> dict:
        return dict(st.load().get(self._mkey()) or {})

    def _msave(self, m: dict) -> None:
        with st.changing() as s:
            s[self._mkey()] = m

    @property
    def _backup(self):
        return service.backup_file(self.demo)

    @property
    def _fb(self):
        return service.feedback_file(self.demo)

    @property
    def _prefix(self) -> str:
        return "demo-plan-" if self.demo else "plan-"

    @property
    def managing(self) -> bool:
        return bool(self._mload().get("manage"))

    def autoplan(self, force: bool = False) -> dict | None:
        """Keep the coming week planned. Runs when management is on; returns what it did, or None."""
        if not self.managing or not self.plan_lock.acquire(blocking=force):
            return None
        try:
            s = self._mload()
            today = date.today()
            start = today + timedelta(days=1)  # today's session is never touched
            until = date.fromisoformat(s["planned_until"]) if s.get("planned_until") else None
            if not force:
                if until and until >= today + timedelta(days=3):
                    return None  # still planned far enough ahead
                if until and until >= start:
                    start = until + timedelta(days=1)  # extend the plan
                last = s.get("last_run") or {}
                if not last.get("ok", True) and last.get("at", "") > (datetime.now() - timedelta(minutes=30)).isoformat():
                    return None  # failed recently: wait before retrying
            days = 7 if not (force and until and until > start) else min(14, max(7, (until - start).days + 1))
            end = start + timedelta(days=days - 1)
            try:  # a new plan starts fresh: feedback belongs to the week it was given on
                plan, errs, _ = service.make_plan(self.profile, self.ic, start, days, coach=self.coach, prefix=self._prefix, block=service.load_block(self.demo))
                if errs:
                    raise ValueError("the plan broke the safety rules: " + "; ".join(errs[:3]))
                res = self._send(plan, start, end)
            except Exception as e:
                s["last_run"] = {"at": datetime.now().isoformat(timespec="seconds"), "ok": False,
                                 "msg": f"Couldn't update your plan: {e}"}
                self._msave(s)
                raise
            s.update(planned_until=end.isoformat(), plan_start=start.isoformat(), stale=None, last_run={
                "at": datetime.now().isoformat(timespec="seconds"), "ok": True,
                "msg": f"Planned {start:%a %d %b} to {end:%a %d %b}: {res['pushed']} sessions"
                       + (f", removed {res['removed_own']} of your own" if res["removed_own"] else "") + "."})
            self._msave(s)
            self.plan, self.window = plan, (start, days)
            return res
        finally:
            self.plan_lock.release()

    def _send(self, plan: WeekPlan, start: date, end: date) -> dict:
        """Put a plan on the calendar and remember what was sent."""
        res = service.take_over(self.ic, plan, start, end, self._backup)
        service.record_sent(plan, start, end, self.demo)
        return res

    # --- unplanned training ----------------------------------------------------
    def _sent(self) -> list:
        """What's on the calendar. Installs from before this was recorded fall back to the last plan sent."""
        if service.sent_file(self.demo).exists():
            return service.load_sent(self.demo)
        shown = self._shown()
        return shown[0].workouts if shown else []

    def sync(self) -> str | None:
        """Look for training that wasn't planned and revise the days ahead. Returns what it did, or None."""
        if not self.managing or not self.plan_lock.acquire(blocking=False):
            return None
        try:
            s = self._mload()
            today = date.today()
            raw = self.ic.activities(today - timedelta(days=42), today)
            recent = (today - timedelta(days=sync.LOOKBACK_DAYS)).isoformat()
            # activities without a duration can't be read (e.g. via Strava): leave them for later
            new = [(str(a.get("id") or a.get("start_date_local")), summarize_activity(a)) for a in raw
                   if a.get("moving_time") and str(a.get("start_date_local", ""))[:10] >= recent]
            if s.get("seen") is None:  # first look: what's there already was known when the plan was made
                s["seen"] = [i for i, _ in new]
                self._msave(s)
                return None
            new = [(i, a) for i, a in new if i not in s["seen"]]
            if not new:
                return None
            sent = self._sent()
            unplanned = sorted((a for _, a in new if sync.matters(a) and not sync.is_planned_session(a, sent)),
                               key=lambda a: a["date"])
            msg = None
            if unplanned:
                try:
                    msg = self._revise(s, unplanned, sent, [summarize_activity(a) for a in raw])
                except Exception as e:  # leave them unseen, so the next look tries again
                    s["last_run"] = {"at": datetime.now().isoformat(timespec="seconds"), "ok": False,
                                     "msg": f"Couldn't adjust your plan: {e}"}
                    self._msave(s)
                    raise
            s["seen"] = (s["seen"] + [i for i, _ in new])[-500:]
            if msg:
                s["last_run"] = {"at": datetime.now().isoformat(timespec="seconds"), "ok": True, "msg": msg}
            self._msave(s)
            return msg
        finally:
            self.plan_lock.release()

    def _revise(self, s: dict, unplanned: list[dict], sent: list, activities: list[dict]) -> str | None:
        """Judge the unplanned training against what's still planned, from tomorrow on."""
        start = date.today() + timedelta(days=1)  # today's session is never touched
        until = date.fromisoformat(s["planned_until"]) if s.get("planned_until") else None
        names = ", ".join(a["name"] or a["type"] or "activity" for a in unplanned)
        current = WeekPlan(summary="", workouts=[w for w in sent if until and start <= w.day <= until])
        if not current.workouts:
            return f"Saw {names}. Nothing left on the plan to change."
        days = (until - start).days + 1
        done = sync.done_before(activities, start, days, date.fromisoformat(unplanned[0]["date"]))
        block = service.load_block(self.demo)
        if self.engine == "rules":
            snap = service.gather(self.ic, date.today(), start, until)
            plan, errs = sync.rule_revision(current, unplanned, self.profile, start, days, snap.recent_load, done)
        else:
            plan, errs, _ = service.make_plan(self.profile, self.ic, start, days, coach=self.coach, prefix=self._prefix,
                                              current=current, block=block, unplanned=unplanned, done=done)
        if errs:
            raise ValueError("the revised plan broke the safety rules: " + "; ".join(errs[:3]))
        if plan.workouts == current.workouts:
            return f"Saw {names}. Your plan stays as it is."
        self._send(plan, start, until)
        # keep the week on the Plan page together: the earlier days plus the revised ones
        first = min(date.fromisoformat(s.get("plan_start") or start.isoformat()), start)
        week = WeekPlan(summary=plan.summary,
                        workouts=[w for w in sent if first <= w.day < start] + plan.workouts)
        service.DATA.mkdir(exist_ok=True)
        (service.DATA / f"{self._prefix}{first.isoformat()}.json").write_text(week.model_dump_json(indent=2),
                                                                              encoding="utf-8")
        s["plan_start"] = first.isoformat()
        self.plan, self.window = week, (first, max(7, (until - first).days + 1))
        return f"Saw {names} and updated your plan. {plan.summary}".strip()

    def tick(self) -> None:
        """Called every minute by the background thread."""
        s = self._mload()
        stale = s.get("stale")
        force = bool(stale) and stale < (datetime.now() - timedelta(minutes=2)).isoformat()
        try:
            self.autoplan(force=force)
            if not self._synced_at or datetime.now() - self._synced_at >= SYNC_EVERY:
                self._synced_at = datetime.now()
                self.sync()
        except Exception:
            traceback.print_exc()

    def get_manager(self, _body) -> dict:
        s = self._mload()
        out = {"manage": self.managing, "engine": self.engine, "planned_until": s.get("planned_until"),
               "last_run": s.get("last_run"), "stale": bool(s.get("stale")), "backups": service.backup_count(self._backup),
               "feedback": [], "busy": self.plan_lock.locked(), "plan": None}
        if self.plan and self.window:
            out["plan"] = self._view(self.plan, [], *self.window)
        else:
            # the plan Coach Mike last put on the calendar (not just any saved plan)
            f = service.DATA / f"{self._prefix}{s.get('plan_start', '')}.json"
            latest = [f] if s.get("plan_start") and f.is_file() else []
            if latest and out["manage"]:
                try:
                    p = WeekPlan.model_validate_json(latest[0].read_text(encoding="utf-8"))
                    start = date.fromisoformat(latest[0].stem[len(self._prefix):])
                    out["plan"] = self._view(p, [], start, 7)
                except Exception:
                    pass
        if out["plan"]:
            out["feedback"] = service.feedback_list(self._fb, week=out["plan"]["start"])
        return out

    def _shown(self) -> tuple[WeekPlan, date, int] | None:
        """The plan the athlete is looking at: the one in memory, or the one last put on the calendar."""
        if self.plan and self.window:
            return self.plan, *self.window
        s = self._mload()
        f = service.DATA / f"{self._prefix}{s.get('plan_start', '')}.json"
        if s.get("plan_start") and f.is_file():
            return WeekPlan.model_validate_json(f.read_text(encoding="utf-8")), date.fromisoformat(s["plan_start"]), 7
        return None

    def post_manager(self, body) -> dict:
        s = self._mload()
        if "manage" in body:
            s["manage"] = bool(body["manage"])
            if not s["manage"]:
                s.pop("planned_until", None)
                s.pop("seen", None)
            self._msave(s)
            if s["manage"]:
                self.autoplan(force=True)
        elif body.get("replan"):
            if not self.managing:
                raise ValueError("Turn on calendar management first.")
            self.autoplan(force=True)
        return self.get_manager({})

    def post_feedback(self, body) -> dict:
        """Revise the week the athlete is looking at. Feedback is about that week only and isn't carried over."""
        with self.plan_lock:  # not while the background job is changing the calendar
            return self._apply_feedback(body)

    def _apply_feedback(self, body) -> dict:
        text = str(body.get("text", "")).strip()
        if not text:
            raise ValueError("Write what you'd like to change.")
        shown = self._shown()
        if not shown:
            raise ValueError("Make or open a plan first, then tell Coach Mike what to change about it.")
        current, start, days = shown
        if self.engine == "rules":
            raise ValueError("The rule-based coach can't read feedback. Pick Claude Code or the Claude API under Settings > Coach.")
        week = start.isoformat()
        end = start + timedelta(days=days - 1)
        tomorrow = date.today() + timedelta(days=1)
        if end < tomorrow:
            raise ValueError("That week is over: there's nothing left to change.")
        new_start = max(start, tomorrow)  # days that have passed stay as they were
        keep = WeekPlan(summary=current.summary, workouts=[w for w in current.workouts if w.day >= new_start])
        service.add_feedback(text, self._fb, week=week)
        fb = [f["text"] for f in service.feedback_list(self._fb, week=week)]
        new_days = (end - new_start).days + 1
        plan, errs, _ = service.make_plan(self.profile, self.ic, new_start, new_days, coach=self.coach,
                                          feedback=fb, prefix=self._prefix, current=keep, block=service.load_block(self.demo))
        if errs:
            raise ValueError("The revised plan broke the safety rules, so nothing changed: " + "; ".join(errs[:3]))
        # keep the week together: earlier days of the shown plan plus the revised days
        merged = WeekPlan(summary=plan.summary, workouts=[w for w in current.workouts if w.day < new_start] + plan.workouts)
        (service.DATA / f"{self._prefix}{week}.json").write_text(merged.model_dump_json(indent=2), encoding="utf-8")
        note = "Coach Mike revised this week's plan."
        if self.managing:
            self._send(plan, new_start, end)
            s = self._mload()
            s["plan_start"] = week
            s["last_run"] = {"at": datetime.now().isoformat(timespec="seconds"), "ok": True,
                             "msg": f"Revised {new_start:%a %d %b} to {end:%a %d %b} with your feedback."}
            self._msave(s)
            note += " It's updated on your calendar."
        self.plan, self.window = merged, (start, days)
        return {**self.get_manager({}), "plan": self._view(merged, [], start, days), "note": note}
    def post_restore(self, _body) -> dict:
        s = self._mload()
        s["manage"] = False
        s.pop("planned_until", None)
        s.pop("seen", None)
        self._msave(s)
        n = service.restore_removed(self.ic, self._backup)
        service.record_sent(WeekPlan(summary="", workouts=[]), date.today() + timedelta(days=1),
                            date.today() + timedelta(days=365), self.demo)
        self.plan = self.window = None
        return {**self.get_manager({}), "restored": n}

    def can_save_profile(self) -> bool:
        return self.path.resolve() != EXAMPLE.resolve()

    def save_profile(self, new: Profile) -> None:
        if self.can_save_profile():
            data = {"$schema": "./profile.schema.json", **new.model_dump(exclude_none=True)}
            files.write(self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        self.profile = new
        self.reset()
        if self.managing:  # re-plan a couple of minutes after the last change
            s = self._mload()
            s["stale"] = datetime.now().isoformat(timespec="seconds")
            self._msave(s)

    # --- the visualizer -------------------------------------------------------
    @property
    def demo_data(self) -> bool:
        """The dashboard shows a made-up year until you connect Intervals.icu or import a file, and with --demo."""
        return bool(self.forced_demo) or (library.empty() and not st.get_key(self.profile.intervals.api_key_env))

    def get_library(self, _body) -> dict:
        demo = self.demo_data
        athlete = self.profile.athlete.model_dump(exclude_none=True)
        out = library.dataset(athlete, demo=demo)
        if not out["numbers"].get("weight_kg"):  # fall back to the weight goal's starting weight
            out["numbers"]["weight_kg"] = next(
                (g.current_kg for g in self.profile.goals if g.type == "body_weight" and g.current_kg), None)
        out["intervals_numbers"] = dict(demo_library.NUMBERS) if demo else library.remote_numbers()
        self.data = out  # goal previews use the same numbers
        goals = [g.model_dump() for g in self.profile.goals]
        out.update(demo=demo, athlete=self.profile.athlete.name, goal_menu=goal_rules.catalogue(),
                   goals=[{**g, "info": goal_rules.evaluate(g, out, goals)} for g in goals],
                   markers=st.load().get("markers", []), layout=st.load().get("layout", {}),
                   connected=bool(st.get_key(self.profile.intervals.api_key_env)))
        return out

    def post_goal(self, body) -> dict:
        """What a goal would take, before saving it."""
        if not getattr(self, "data", None):
            self.get_library({})
        goal = goal_rules.tidy(body)
        others = [g.model_dump() for g in self.profile.goals if g.id != goal.get("id")]
        return goal_rules.evaluate(goal, self.data, [goal, *others])

    def get_activity(self, body) -> dict:
        aid = str(body.get("id", ""))
        return demo_library.activity(aid) if self.demo_data else library.activity(aid)

    def post_import(self, body) -> dict:
        path = str(body.get("path", "")).strip()
        if not path:
            raise ValueError("Paste the path of a folder, zip or FIT file.")
        done = library.import_paths([path])
        self._new_data()
        return done

    def _new_data(self) -> None:
        if self.discord:
            self.discord.new_data()

    def post_sync(self, _body) -> dict:
        from .intervals import IntervalsClient

        key = st.get_key(self.profile.intervals.api_key_env)
        if not key:
            raise ValueError("Connect Intervals.icu first: Settings.")
        done = library.sync(IntervalsClient(key, self.profile.intervals.athlete_id))
        self._new_data()
        return done

    def put_layout(self, body) -> dict:
        """Your own arrangement of a dashboard page: [widget, width] pairs, or none for the standard one."""
        page, items = body.get("page"), body.get("items")
        if page not in LAYOUT_PAGES:
            raise ValueError("Unknown page.")
        with st.changing() as s:
            layout = s.get("layout", {})
            if items is None:
                layout.pop(page, None)
            else:
                if not isinstance(items, list) or len(items) > 100 or not all(
                        isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
                        and re.fullmatch(r"[a-z]+\.[a-z]+", x[0]) and x[1] in WIDGET_SIZES for x in items):
                    raise ValueError("That layout can't be read.")
                layout[page] = list({x[0]: x for x in items}.values())  # each widget once
            s["layout"] = layout
        return {"layout": layout}

    def put_markers(self, body) -> dict:
        """Dates to mark on the charts, such as a new trainer or power meter."""
        out = []
        for m in body.get("markers", []):
            label = str(m.get("label", "")).strip()[:40]
            if label:
                out.append({"date": date.fromisoformat(str(m.get("date"))).isoformat(), "label": label})
        with st.changing() as s:
            s["markers"] = sorted(out, key=lambda m: m["date"])
        return {"markers": s["markers"]}

    # --- data ----------------------------------------------------------------
    def get_status(self, _body) -> dict:
        base = {"demo": self.demo, "athlete": self.profile.athlete.name, "plan_model": self.profile.models.plan,
                "setup_needed": not self.profile.athlete.name or not self.profile.goals}
        s = service.status(self.profile, self.ic)
        return {**s, **base}

    def get_history(self, body) -> dict:
        try:
            days = int(body.get("days", 90))
        except (TypeError, ValueError):
            days = 90
        return service.history(self.ic, days)

    def get_block(self, _body) -> dict:
        b = service.load_block(self.demo)
        today = date.today()
        cur = b.week_of(today) if b else None
        return {"block": json.loads(b.model_dump_json()) if b else None, "current_week": cur.week_start if cur else None,
                "next_monday": service.next_monday(today).isoformat(), "engine": self.engine}

    def post_block(self, body) -> dict:
        if body.get("clear"):
            service.block_file(self.demo).unlink(missing_ok=True)
            return self.get_block({})
        goal_id = str(body.get("goal_id") or "")
        weeks = int(body.get("weeks") or 10)
        if not 4 <= weeks <= 16:
            raise ValueError("A block is 4 to 16 weeks.")
        if goal_id not in {g.id for g in self.profile.goals}:
            raise ValueError("Pick one of your goals.")
        start = date.fromisoformat(body.get("start") or service.next_monday(date.today()).isoformat())
        start -= timedelta(days=start.weekday())  # blocks start on a Monday
        block, errs = service.make_block(self.profile, self.ic, self.coach, goal_id, start, weeks, self.demo)
        if errs:
            raise ValueError("The block broke the safety rules, so it wasn't saved: " + "; ".join(errs[:3]))
        if self.managing:  # re-plan the coming week to follow the new block
            s = self._mload()
            s["stale"] = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")
            self._msave(s)
        return self.get_block({})

    def get_profile(self, _body) -> dict:
        return {"profile": self.profile.model_dump(), "can_save": self.can_save_profile()}

    def put_profile(self, body) -> dict:
        new = Profile.model_validate(body)
        self.save_profile(new)
        return {"saved": self.can_save_profile(), "warnings": new.warnings()}

    def post_plan(self, body) -> dict:
        start = date.fromisoformat(body.get("start") or service.next_monday(date.today()).isoformat())
        days = int(body.get("days") or 7)
        if start < date.today():
            raise ValueError("Can't plan in the past.")
        if not 1 <= days <= 14:
            raise ValueError("Plan between 1 and 14 days.")
        plan, errs, _ = service.make_plan(self.profile, self.ic, start, days, coach=self.coach, prefix=self._prefix, block=service.load_block(self.demo))
        self.plan, self.window = plan, (start, days)
        sent = None
        if self.managing and not errs:  # managed calendar: no send button, it goes straight on
            end = start + timedelta(days=days - 1)
            sent = self._send(plan, start, end)
            s = self._mload()
            if not s.get("planned_until") or s["planned_until"] < end.isoformat():
                s["planned_until"] = end.isoformat()
            self._msave(s)
        return {**self._view(plan, errs, start, days), "sent": sent}

    def _view(self, plan: WeekPlan, errs: list[str], start: date, days: int) -> dict:
        """Plan for the page, plus the athlete's own workouts already on those days."""
        v = service.plan_view(plan, errs)
        end = start + timedelta(days=days - 1)
        own = [e for e in self.ic.events(start, end, category="WORKOUT") if not str(e.get("external_id") or "").startswith("coach-mike:")]
        v["existing"] = [{"date": str(e.get("start_date_local", ""))[:10], "name": e.get("name"),
                          "minutes": round((e.get("moving_time") or 0) / 60), "load": e.get("icu_training_load")} for e in own]
        v["start"], v["days"] = start.isoformat(), days
        return v

    def get_plans(self, _body) -> dict:
        files = sorted(service.DATA.glob("plan-*.json"), reverse=True)
        out = []
        for f in files[:20]:
            try:
                p = WeekPlan.model_validate_json(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            out.append({"file": f.name, "start": f.stem[5:], "workouts": len(p.workouts),
                        "minutes": round(sum(w.minutes for w in p.workouts))})
        return {"plans": out}

    def post_open_plan(self, body) -> dict:
        name = str(body.get("file", ""))
        f = service.DATA / name
        if not (name.startswith("plan-") and name.endswith(".json") and f.parent == service.DATA and f.is_file()):
            raise ValueError("Unknown plan file.")
        plan = WeekPlan.model_validate_json(f.read_text(encoding="utf-8"))
        start = date.fromisoformat(f.stem[5:])
        last = max((w.day for w in plan.workouts), default=start)
        days = max(7, (last - start).days + 1)
        recent = service.gather(self.ic, date.today(), start, last).recent_load
        errs = check_plan(plan, self.profile, start, days, recent)
        if start < date.today():
            errs = errs + ["This plan starts in the past."]
        self.plan, self.window = plan, (start, days)
        return self._view(plan, errs, start, days)

    def post_push(self, _body) -> dict:
        if not self.plan or not self.window:
            raise ValueError("Make a plan first.")
        # Check again right before sending: the profile may have changed since planning.
        start, days = self.window
        recent = service.gather(self.ic, date.today(), start, start + timedelta(days=days - 1)).recent_load
        if check_plan(self.plan, self.profile, start, days, recent):
            raise ValueError("This plan breaks the safety rules, so it wasn't sent.")
        pushed, replaced = service.push(self.ic, self.plan)
        return {"pushed": pushed, "replaced": replaced, "demo": self.demo}

    def post_today(self, _body) -> dict:
        today = date.today()
        snap = service.gather(self.ic, today, today - timedelta(days=1), today + timedelta(days=1))
        return {"message": self.coach.today(snap)}

    # --- settings ------------------------------------------------------------
    def get_settings(self, _body) -> dict:
        ik = st.get_key(self.profile.intervals.api_key_env)
        ck = st.get_key(st.CLAUDE_KEY)
        return {
            "demo": self.demo,
            "demo_forced": self.forced_demo is not None,
            "intervals": {"key_set": bool(ik), "key_hint": st.hint(ik), "athlete_id": self.profile.intervals.athlete_id},
            "claude": {"key_set": bool(ck), "key_hint": st.hint(ck)},
            "models": self.profile.models.model_dump(),
            "engine": self.engine,
            "claude_code": find_claude_code(),
            "manage": self.managing,
            "discord": self.discord.view() if self.discord else None,
            "model_options": st.MODELS,
            "profile_file": str(self.path),
        }

    def put_settings(self, body) -> dict:
        if "intervals_key" in body and body["intervals_key"]:
            st.set_secret(self.profile.intervals.api_key_env, body["intervals_key"])
        if body.get("clear_intervals_key"):
            st.clear_secret(self.profile.intervals.api_key_env)
        if "claude_key" in body and body["claude_key"]:
            st.set_secret(st.CLAUDE_KEY, body["claude_key"])
        if body.get("clear_claude_key"):
            st.clear_secret(st.CLAUDE_KEY)
        self._put_discord(body)
        p = self.profile.model_dump()
        changed = False
        if "athlete_id" in body:
            p["intervals"]["athlete_id"] = str(body["athlete_id"]).strip() or "0"
            changed = True
        if "models" in body:
            p["models"] = {**p["models"], **body["models"]}
            changed = True
        if changed:
            self.save_profile(Profile.model_validate(p))
        if "demo" in body or "engine" in body:
            with st.changing() as s:
                if "demo" in body:
                    s["demo"] = bool(body["demo"])
                if body.get("engine") in ("rules", "claude_code", "api"):
                    s["engine"] = body["engine"]
        self.reset()
        return self.get_settings({})

    def _put_discord(self, body) -> None:
        if not self.discord:
            return
        if body.get("discord_key"):
            if self.discord.shared:
                self.discord.disconnect_shared()
            st.set_secret(st.DISCORD_KEY, body["discord_key"])
        if body.get("clear_discord_key"):
            st.clear_secret(st.DISCORD_KEY)
        if body.get("discord_key") or body.get("clear_discord_key"):
            self.discord.restart()
        if body.get("discord_connect"):
            self.discord.connect_shared()
        if body.get("discord_disconnect"):
            self.discord.disconnect_shared()
        if body.get("discord_unlink"):
            self.discord.unlink()
        wants = {k: bool(v) for k, v in (body.get("discord") or {}).items() if k in ("reviews", "weekly", "checkins", "ai")}
        if wants:
            self.discord.configure(**wants)

    def get_discord(self, _body) -> dict:
        return self.discord.view() if self.discord else {}

    def post_test_intervals(self, _body) -> dict:
        from .intervals import IntervalsClient

        key = st.get_key(self.profile.intervals.api_key_env)
        if not key:
            raise ValueError("No Intervals.icu key saved yet.")
        ic = IntervalsClient(key, self.profile.intervals.athlete_id)
        today = date.today()
        n = len(ic.activities(today - timedelta(days=7), today))
        return {"ok": True, "detail": f"Connected. Found {n} activit{'y' if n == 1 else 'ies'} in the last 7 days."}

    def post_test_claude(self, _body) -> dict:
        import anthropic

        model = self.profile.models.plan
        try:
            m = anthropic.Anthropic().models.retrieve(model)
        except anthropic.AuthenticationError:
            raise ValueError("Claude refused the key. Check it in the Claude Console.") from None
        except anthropic.NotFoundError:
            raise ValueError(f"The key works, but model {model} isn't available to it.") from None
        except anthropic.APIConnectionError:
            raise ValueError("Couldn't reach Claude. Check your internet connection.") from None
        except Exception as e:  # e.g. no credentials at all
            raise ValueError(f"Couldn't connect to Claude: {e}") from None
        return {"ok": True, "detail": f"Connected. {m.display_name} is ready."}


ROUTES = {
    ("GET", "/api/library"): App.get_library,
    ("GET", "/api/activity"): App.get_activity,
    ("POST", "/api/goal"): App.post_goal,
    ("POST", "/api/import"): App.post_import,
    ("POST", "/api/sync"): App.post_sync,
    ("PUT", "/api/markers"): App.put_markers,
    ("PUT", "/api/layout"): App.put_layout,
    ("GET", "/api/status"): App.get_status,
    ("GET", "/api/profile"): App.get_profile,
    ("GET", "/api/history"): App.get_history,
    ("GET", "/api/block"): App.get_block,
    ("POST", "/api/block"): App.post_block,
    ("PUT", "/api/profile"): App.put_profile,
    ("POST", "/api/plan"): App.post_plan,
    ("POST", "/api/push"): App.post_push,
    ("GET", "/api/manager"): App.get_manager,
    ("POST", "/api/manager"): App.post_manager,
    ("POST", "/api/feedback"): App.post_feedback,
    ("POST", "/api/restore"): App.post_restore,
    ("GET", "/api/plans"): App.get_plans,
    ("POST", "/api/plans/open"): App.post_open_plan,
    ("POST", "/api/today"): App.post_today,
    ("GET", "/api/settings"): App.get_settings,
    ("PUT", "/api/settings"): App.put_settings,
    ("GET", "/api/discord"): App.get_discord,
    ("POST", "/api/test/intervals"): App.post_test_intervals,
    ("POST", "/api/test/claude"): App.post_test_claude,
}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".webp": "image/webp"}


def make_handler(app: App, port: int):
    # On a server, COACH_MIKE_ALLOWED_HOSTS names the addresses you open it at, like coach.my-tailnet.ts.net
    extra = os.environ.get("COACH_MIKE_ALLOWED_HOSTS", "").replace(",", " ").split()
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", *extra}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _trusted(self, method: str) -> bool:
            """Only this app's own page may use the API: blocks other websites and DNS rebinding."""
            if self.headers.get("Host") not in allowed_hosts:
                return False
            origin = self.headers.get("Origin")
            if origin and origin.split("://", 1)[-1] not in allowed_hosts:
                return False
            if method != "GET" and not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return False
            return True

        def _handle(self, method: str) -> None:
            path = self.path.split("?")[0]
            if not self._trusted(method):
                return self._json(403, {"error": "forbidden"})
            fn = ROUTES.get((method, path))
            if fn:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n)) if n else {}
                    if method == "GET":  # GET passes its options in the query string
                        body = dict(parse_qsl(self.path.partition("?")[2]))
                    with app.lock:
                        self._json(200, fn(app, body))
                except ValidationError as e:
                    msgs = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]
                    self._json(400, {"error": "; ".join(msgs)})
                except (ValueError, SystemExit, IntervalsError) as e:
                    self._json(400, {"error": str(e)})
                except requests.ConnectionError:
                    self._json(502, {"error": "Couldn't reach Intervals.icu. Check your internet connection."})
                except Exception as e:
                    traceback.print_exc()
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})
                return
            if method != "GET":
                return self._json(404, {"error": "not found"})
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / name).resolve()
            if STATIC.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

    return Handler


class Server(ThreadingHTTPServer):
    # Two copies never share the port. On Windows, address reuse would allow that. On Linux and Mac it doesn't, and it's
    # needed there: connections from just before a restart keep the port busy for another minute.
    allow_reuse_address = sys.platform != "win32"
    allow_reuse_port = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(profile_path: str | None, port: int = 8765, demo: bool | None = None, open_browser: bool = True,
          host: str = "127.0.0.1") -> None:
    url = f"http://127.0.0.1:{port}/"
    app = App(profile_path, demo)
    try:
        httpd = Server((host, port), make_handler(app, port))
    except OSError:
        print(f"Coach Mike is already running (or port {port} is in use). Opening {url}")
        if open_browser:
            webbrowser.open(url)
        return
    print(f"Coach Mike is running at {url}" + ("  (demo data)" if app.demo else ""))
    if host == "127.0.0.1":
        print("Only this computer can open it. Close this window or press Ctrl+C to stop.")
    else:
        print("There's no password: only open it to a private network, never to the internet.")
    from .discord_bot import Runner

    app.discord = Runner(app)
    app.discord.restart()
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()

    def background():
        time.sleep(5)
        synced = None
        while True:
            # Coaching (planning and calendar management) is off unless switched on in data/settings.json.
            if st.load().get("coaching"):
                app.tick()
            if not app.forced_demo and st.get_key(app.profile.intervals.api_key_env):
                if not synced or datetime.now() - synced >= SYNC_EVERY:
                    synced = datetime.now()
                    try:
                        app.post_sync({})  # new activities from Intervals.icu (read-only)
                    except Exception as e:
                        print(f"Couldn't sync with Intervals.icu: {e}")
            time.sleep(60)

    threading.Thread(target=background, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
