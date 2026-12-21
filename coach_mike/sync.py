"""Spots training that wasn't planned and works out what it means for the rest of the plan.

Code decides what counts as unplanned. Claude judges what to change; with the rule-based coach,
`rule_revision` does. Either way the result goes through the safety rules before the calendar.
"""

from __future__ import annotations

from datetime import date, timedelta

from .config import Profile
from .intervals import SPORT_OF_TYPE
from .rules import Done, check_plan
from .workouts import HARD, WeekPlan, Workout

MIN_MINUTES = 15  # shorter activities (a commute to the shop) don't change the plan
MIN_LOAD = 10
HARD_IF = 0.85  # average intensity (of threshold) from which a session counts as hard
LOOKBACK_DAYS = 7  # how far back to look for activities that arrived late


def is_race(a: dict) -> bool:
    name = (a.get("name") or "").lower()
    return name.startswith("race") or " race" in name or "racing" in name


def is_hard(a: dict) -> bool:
    if is_race(a):
        return True
    hours, load = a.get("minutes", 0) / 60, a.get("load") or 0
    return hours > 0 and (load / hours / 100) ** 0.5 >= HARD_IF


def is_planned_session(a: dict, planned: list[Workout]) -> bool:
    """True when the activity is simply the planned session of that day, done roughly as written."""
    for w in planned:
        if w.date != a["date"] or w.sport != a["sport"]:
            continue
        if is_race(a) and w.intensity != "race":
            continue
        if not 0.6 * w.minutes <= a["minutes"] <= 1.4 * w.minutes:
            continue
        if a.get("load") and w.load and a["load"] > 1.4 * w.load:
            continue
        return True
    return False


def is_known_type(a: dict) -> bool:
    return a.get("type") in SPORT_OF_TYPE


def matters(a: dict) -> bool:
    """Big enough to affect the plan (walks and short spins don't)."""
    load = a.get("load") or 0
    if a.get("minutes", 0) < MIN_MINUTES:
        return False
    return load >= MIN_LOAD if load else is_known_type(a)


def done_before(activities: list[dict], start: date, days: int, since: date) -> Done:
    """What's been done just before the revised days: enough to fill a week, and at least back to `since`."""
    past = max(7 - days, (start - since).days)
    first = start - timedelta(days=past)
    mine = [a for a in activities if first.isoformat() <= a["date"] < start.isoformat()]
    return Done(load=sum(a.get("load") or 0 for a in mine), minutes=sum(a["minutes"] for a in mine),
                hard_days={date.fromisoformat(a["date"]) for a in mine if is_hard(a)}, span=past + days)


def closest_session(a: dict, remaining: list[Workout]) -> Workout | None:
    """The next planned session of the same sport, within 3 days of the activity."""
    day = date.fromisoformat(a["date"])
    near = [w for w in remaining if w.sport == a["sport"] and 0 <= (w.day - day).days <= 3]
    return min(near, key=lambda w: (w.day, abs(w.load - (a.get("load") or 0))), default=None)


def covers(a: dict, w: Workout) -> bool:
    """The activity did this session's job: about as much load, and as hard if the session was hard."""
    if w.intensity in HARD and not is_hard(a):
        return False
    return (a.get("load") or 0) >= 0.75 * w.load and a["minutes"] >= 0.6 * w.minutes


def rule_revision(current: WeekPlan, unplanned: list[dict], profile: Profile, start: date, days: int,
                  recent_load: float, done: Done) -> tuple[WeekPlan, list[str]]:
    """Without AI: drop the session each activity covered, then drop more until the rules pass."""
    keep = list(current.workouts)
    notes = []
    for a in unplanned:
        w = closest_session(a, keep)
        if w and covers(a, w):
            keep.remove(w)
            notes.append(f"{a['name']} covered {w.name} on {w.day:%a}, so that's dropped.")
        else:
            notes.append(f"{a['name']} counts as extra load.")

    while True:
        plan = WeekPlan(summary="", workouts=keep)
        errs = check_plan(plan, profile, start, days, recent_load, done)
        if not errs or not keep:
            break
        hard = [w for w in keep if w.intensity in HARD]
        if hard and any("hard" in e or "threshold" in e for e in errs):
            gone = min(hard, key=lambda w: w.day)
        else:
            gone = max(keep, key=lambda w: w.load)
        keep.remove(gone)
        notes.append(f"Dropped {gone.name} on {gone.day:%a} to keep the week safe.")

    plan.summary = " ".join(notes)
    return plan, errs
