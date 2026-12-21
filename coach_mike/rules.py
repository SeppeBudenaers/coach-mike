"""Safety rules, enforced in code. The AI proposes, these rules decide."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import Profile
from .workouts import HARD, WeekPlan

MAX_LOAD_RAMP = 1.10  # weekly load may grow at most 10% over the recent average...
LOAD_FLOOR = 150  # ...but a low recent week never blocks at least this much
MAX_HARD_SESSIONS = 3
MAX_HARD_SHARE = 0.20  # at most 20% of weekly time at threshold or above
MIN_SESSION_MIN = 15
DAY_SLACK_MIN = 5


@dataclass
class Done:
    """Training already done that counts against the limits of the days still to plan."""

    load: float = 0
    minutes: float = 0
    hard_days: set[date] = field(default_factory=set)
    span: int = 7  # days that the done training and the window cover together


def recent_weekly_load(activities: list[dict], today: date, weeks: int = 4) -> float:
    """Average weekly training load over the last `weeks` full weeks."""
    start = today - timedelta(days=7 * weeks)
    total = sum((a.get("load") or 0) for a in activities if a.get("date") and start <= date.fromisoformat(a["date"]) < today)
    return total / weeks


def load_cap(recent: float) -> int:
    return round(max(recent * MAX_LOAD_RAMP, LOAD_FLOOR))


def check_plan(plan: WeekPlan, profile: Profile, start: date, days: int, recent_load: float,
               done: Done | None = None) -> list[str]:
    """Return a list of problems; empty means the plan is safe to push."""
    errs: list[str] = []
    end = start + timedelta(days=days - 1)
    av = profile.availability
    per_day: Counter[date] = Counter()
    hard_days: set[date] = set()

    for w in plan.workouts:
        try:
            d = w.day
        except ValueError:
            errs.append(f"'{w.name}': bad date {w.date!r}")
            continue
        if not start <= d <= end:
            errs.append(f"'{w.name}' on {d} is outside the plan window {start}..{end}")
        if w.sport not in profile.sports:
            errs.append(f"'{w.name}': sport '{w.sport}' is not enabled in the profile")
        if w.minutes < MIN_SESSION_MIN:
            errs.append(f"'{w.name}' is only {w.minutes:.0f} min")
        for b in w.blocks:
            for s in b.steps:
                if s.minutes <= 0 or b.repeat < 1:
                    errs.append(f"'{w.name}' has an empty step or repeat")
                if s.high is not None and s.high < s.low:
                    errs.append(f"'{w.name}': step target {s.low}-{s.high}% is reversed")
                if s.low > 200 or (s.high or 0) > 200:
                    errs.append(f"'{w.name}': target above 200% of threshold")
        unknown = set(w.goal_ids) - {g.id for g in profile.goals}
        if unknown:
            errs.append(f"'{w.name}' refers to unknown goal ids {sorted(unknown)}")
        per_day[d] += w.minutes
        if w.intensity in HARD:
            hard_days.add(d)

    for d, mins in sorted(per_day.items()):
        allowed = av.minutes_on(d.weekday())
        if mins > allowed + DAY_SLACK_MIN:
            errs.append(f"{d} ({d.strftime('%a')}): {mins:.0f} min planned, only {allowed} available")

    total_min = sum(w.minutes for w in plan.workouts)
    weekly_limit = av.weekly_hours_max * 60 * days / 7
    if done:  # what's left after what's been done
        weekly_limit = max(av.weekly_hours_max * 60 * done.span / 7 - done.minutes, 0)
    if total_min > weekly_limit + DAY_SLACK_MIN:
        errs.append(f"{total_min/60:.1f} h planned, limit is {weekly_limit/60:.1f} h")

    if len(hard_days) > MAX_HARD_SESSIONS:
        errs.append(f"{len(hard_days)} hard days planned, max {MAX_HARD_SESSIONS}")
    for d in hard_days:
        if d + timedelta(days=1) in hard_days:
            errs.append(f"hard sessions on consecutive days {d} and {d + timedelta(days=1)}")

    if done:
        for d in sorted(hard_days):
            if d - timedelta(days=1) in done.hard_days:
                errs.append(f"hard session on {d} straight after a hard day")

    hard_min = sum(w.hard_minutes for w in plan.workouts)
    if total_min and hard_min / total_min > MAX_HARD_SHARE:
        errs.append(f"{hard_min/total_min:.0%} of time at threshold or above, max {MAX_HARD_SHARE:.0%}")

    load = sum(w.load for w in plan.workouts) * 7 / days
    cap = load_cap(recent_load)
    if done:
        planned = sum(w.load for w in plan.workouts)
        left = max(cap * done.span / 7 - done.load, 0)
        if planned > left:
            errs.append(f"load {planned:.0f} is above the {left:.0f} left under the safe ramp cap "
                        f"({done.load:.0f} already done, weekly cap {cap})")
    elif load > cap:
        errs.append(f"weekly load {load:.0f} is above the safe ramp cap {cap} (recent avg {recent_load:.0f})")

    return errs
