"""Shared logic behind the command line and the web app."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from .coach import METRIC_KEYS, Coach, Snapshot, gather
from .config import Profile
from .intervals import TAG
from .workouts import WeekPlan, to_intervals_event, to_intervals_text

DATA = Path("data")


def next_monday(d: date) -> date:
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7)


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def status(profile: Profile, ic, today: date | None = None) -> dict:
    """Everything the dashboard shows, without calling Claude."""
    today = today or date.today()
    snap = gather(ic, today, today, today + timedelta(days=6))
    w = snap.wellness

    # Hours per sport for each of the last 6 weeks (Monday-based), oldest first.
    first = week_start(today) - timedelta(weeks=5)
    weeks = [{"start": (first + timedelta(weeks=i)).isoformat(), "minutes": {}} for i in range(6)]
    for a in snap.activities:
        d = date.fromisoformat(a["date"])
        i = (week_start(d) - first).days // 7
        if 0 <= i < 6:
            m = weeks[i]["minutes"]
            m[a["sport"]] = m.get(a["sport"], 0) + a["minutes"]

    nums = metrics(profile, snap.numbers)
    weight_now = w.get("weight_kg_latest") or nums["effective"].get("weight_kg")
    goals = []
    for g in profile.goals:
        item = g.model_dump()
        if g.type == "body_weight" and g.current_kg and g.target_kg:
            now = weight_now or g.current_kg
            span = g.current_kg - g.target_kg
            item["now_kg"] = now
            item["progress"] = round(max(0.0, min(1.0, (g.current_kg - now) / span)), 3) if span else 1.0
        goals.append(item)

    return {
        "today": today.isoformat(),
        "athlete": profile.athlete.name,
        "wellness": w,
        "recent_load": round(snap.recent_load),
        "weeks": weeks,
        "recent": [a for a in snap.activities if date.fromisoformat(a["date"]) > today - timedelta(days=7)][::-1],
        "calendar": snap.calendar,
        "goals": goals,
        "numbers": nums,
        "warnings": profile.warnings(),
        "next_monday": next_monday(today).isoformat(),
    }


def metrics(profile: Profile, snap_numbers: dict) -> dict:
    """Your numbers: what Intervals.icu says, what you typed, and which one Coach Mike uses."""
    a = profile.athlete
    manual = {k: getattr(a, k) for k in METRIC_KEYS if getattr(a, k, None) is not None}
    return {"intervals": snap_numbers, "manual": manual, "effective": {**snap_numbers, **manual}}


def make_plan(profile: Profile, ic, start: date, days: int, coach=None) -> tuple[WeekPlan, list[str], Path]:
    today = date.today()
    end = start + timedelta(days=days - 1)
    snap: Snapshot = gather(ic, today, start, end)
    plan, errs = (coach or Coach(profile)).plan(snap, start, days)
    DATA.mkdir(exist_ok=True)
    out = DATA / f"plan-{start.isoformat()}.json"
    out.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return plan, errs, out


def push(ic, plan: WeekPlan) -> tuple[int, int]:
    """Replace Coach Mike's workouts in the plan's date range. Returns (pushed, replaced)."""
    days = sorted(w.day for w in plan.workouts)
    if not days:
        return 0, 0
    removed = ic.delete_our_workouts(days[0], days[-1])
    events = [to_intervals_event(w, f"{TAG}{w.date}:{i}") for i, w in enumerate(plan.workouts)]
    ic.create_events(events)
    return len(events), removed


def plan_view(plan: WeekPlan, errs: list[str]) -> dict:
    """Plan as JSON for the web page, with the numbers the code computes."""
    ws = []
    for w in sorted(plan.workouts, key=lambda w: w.date):
        d = w.model_dump()
        d.update(minutes=round(w.minutes), load=w.load, text=to_intervals_text(w) if w.sport != "strength" else "")
        ws.append(d)
    return {
        "summary": plan.summary,
        "workouts": ws,
        "total_minutes": round(sum(w.minutes for w in plan.workouts)),
        "total_load": sum(w.load for w in plan.workouts),
        "errors": errs,
    }
