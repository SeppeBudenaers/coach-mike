"""Shared logic behind the command line and the web app."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from .coach import METRIC_KEYS, Coach, Snapshot, gather
from .config import Profile
from .intervals import TAG, is_ours, summarize_activity
from .workouts import WeekPlan, Workout, to_intervals_event, to_intervals_text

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


def history(ic, days: int = 90, today: date | None = None) -> dict:
    """Day-by-day fitness, fatigue, form and weight, plus weekly load per sport, for the charts."""
    today = today or date.today()
    days = max(14, min(days, 730))
    oldest = today - timedelta(days=days - 1)
    rows = ic.wellness(oldest, today)
    daily = []
    for r in rows:
        d = str(r.get("id") or r.get("date") or "")[:10]
        if not d or r.get("ctl") is None:
            continue
        ctl, atl = float(r["ctl"]), float(r.get("atl") or 0)
        daily.append({"date": d, "fitness": round(ctl, 1), "fatigue": round(atl, 1), "form": round(ctl - atl, 1),
                      "weight": r.get("weight")})
    daily.sort(key=lambda x: x["date"])

    acts = sorted((summarize_activity(a) for a in ic.activities(oldest, today)), key=lambda a: a["date"])
    first = week_start(oldest)
    weeks: dict[str, dict] = {}
    w = first
    while w <= today:
        weeks[w.isoformat()] = {"start": w.isoformat(), "load": {}, "minutes": {}}
        w += timedelta(weeks=1)
    for a in acts:
        k = week_start(date.fromisoformat(a["date"])).isoformat()
        if k in weeks:
            wk = weeks[k]
            wk["load"][a["sport"]] = wk["load"].get(a["sport"], 0) + (a["load"] or 0)
            wk["minutes"][a["sport"]] = wk["minutes"].get(a["sport"], 0) + a["minutes"]
    return {"from": oldest.isoformat(), "to": today.isoformat(), "daily": daily,
            "weeks": list(weeks.values()), "activities": acts[::-1]}


def metrics(profile: Profile, snap_numbers: dict) -> dict:
    """Your numbers: what Intervals.icu says, what you typed, and which one Coach Mike uses."""
    a = profile.athlete
    manual = {k: getattr(a, k) for k in METRIC_KEYS if getattr(a, k, None) is not None}
    return {"intervals": snap_numbers, "manual": manual, "effective": {**snap_numbers, **manual}}


def make_plan(profile: Profile, ic, start: date, days: int, coach=None, feedback: list[str] | None = None,
              prefix: str = "plan-", current: WeekPlan | None = None, block=None, **revision) -> tuple[WeekPlan, list[str], Path]:
    today = date.today()
    end = start + timedelta(days=days - 1)
    snap: Snapshot = gather(ic, today, start, end)
    if block is not None:
        bw = block.week_of(start)
        snap.block_week = bw.model_dump() if bw else None
    plan, errs = (coach or Coach(profile)).plan(snap, start, days, feedback=feedback, current=current, **revision)
    DATA.mkdir(exist_ok=True)
    out = DATA / f"{prefix}{start.isoformat()}.json"
    out.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return plan, errs, out


def push(ic, plan: WeekPlan, window: tuple[date, date] | None = None) -> tuple[int, int]:
    """Replace Coach Mike's workouts in the window (default: the plan's dates). Returns (pushed, replaced)."""
    days = sorted(w.day for w in plan.workouts)
    if window is None:
        if not days:
            return 0, 0
        window = (days[0], days[-1])
    removed = ic.delete_our_workouts(*window)
    events = [to_intervals_event(w, f"{TAG}{w.date}:{i}") for i, w in enumerate(plan.workouts)]
    if events:
        ic.create_events(events)
    return len(events), removed


def block_file(demo: bool = False) -> Path:
    return DATA / ("demo-block.json" if demo else "block.json")


def load_block(demo: bool = False):
    from .blocks import TrainingBlock

    f = block_file(demo)
    try:
        return TrainingBlock.model_validate_json(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def make_block(profile: Profile, ic, coach, goal_id: str, start: date, n_weeks: int, demo: bool = False):
    snap = gather(ic, date.today(), start, start + timedelta(days=6))
    block, errs = coach.block(snap, goal_id, start, n_weeks)
    if not errs:
        _write(block_file(demo), json.loads(block.model_dump_json()))
    return block, errs


def backup_file(demo: bool = False) -> Path:
    """Where removed workouts are kept. Demo mode has its own files so it can never touch the real calendar."""
    return DATA / ("demo-removed-workouts.json" if demo else "removed-workouts.json")


def feedback_file(demo: bool = False) -> Path:
    return DATA / ("demo-feedback.json" if demo else "feedback.json")
def sent_file(demo: bool = False) -> Path:
    """The sessions Coach Mike has put on the calendar, with their full structure."""
    return DATA / ("demo-sent.json" if demo else "sent.json")


def load_sent(demo: bool = False) -> list[Workout]:
    return [Workout.model_validate(w) for w in _read(sent_file(demo))]


def record_sent(plan: WeekPlan, start: date, end: date, demo: bool = False) -> None:
    """Remember what's now on the calendar between start and end (two weeks of history is kept)."""
    oldest = (date.today() - timedelta(days=14)).isoformat()
    keep = [w for w in load_sent(demo) if w.date >= oldest and not start <= w.day <= end]
    keep += plan.workouts
    _write(sent_file(demo), [w.model_dump() for w in sorted(keep, key=lambda w: w.date)])


# Fields copied back when restoring a removed workout.
RESTORE_FIELDS = ("category", "start_date_local", "type", "name", "description", "moving_time", "icu_training_load", "target")


def _read(path: Path) -> list:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _write(path: Path, data) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def take_over(ic, plan: WeekPlan, start: date, end: date, backup_path: Path | None = None) -> dict:
    """Make Coach Mike's plan the only workouts in [start, end]: back up and remove the others, replace ours.

    Only planned WORKOUT entries from today on are touched; notes, races and finished activities stay.
    """
    today = date.today()
    own = [e for e in ic.events(max(start, today), end, category="WORKOUT")
           if not is_ours(e) and str(e.get("start_date_local", ""))[:10] >= today.isoformat()]
    backup_path = backup_path or backup_file()
    if own:
        backup = _read(backup_path)
        stamp = datetime.now().isoformat(timespec="seconds")
        backup += [{"removed_at": stamp, **{k: e.get(k) for k in RESTORE_FIELDS if e.get(k) is not None}} for e in own]
        _write(backup_path, backup)  # saved before anything is deleted
        for e in own:
            ic.delete_event(e["id"])
    pushed, replaced = push(ic, plan, window=(start, end))
    return {"pushed": pushed, "replaced": replaced, "removed_own": len(own)}


def restore_removed(ic, backup_path: Path | None = None) -> int:
    """Put back the workouts Coach Mike removed (those still in the future) and remove Coach Mike's future ones."""
    today = date.today()
    ic.delete_our_workouts(today + timedelta(days=1), today + timedelta(days=365))
    backup_path = backup_path or backup_file()
    backup = _read(backup_path)
    future = [b for b in backup if str(b.get("start_date_local", ""))[:10] > today.isoformat()]
    if future:
        ic.create_events([{k: b[k] for k in RESTORE_FIELDS if k in b} for b in future])
    _write(backup_path, [b for b in backup if b not in future])
    return len(future)


def backup_count(backup_path: Path | None = None) -> int:
    today = date.today().isoformat()
    return sum(1 for b in _read(backup_path or backup_file()) if str(b.get("start_date_local", ""))[:10] > today)


def feedback_list(path: Path | None = None, week: str | None = None) -> list[dict]:
    """Feedback is about one week's plan: pass that plan's first day to get only its feedback."""
    fb = _read(path or feedback_file())
    return [f for f in fb if f.get("week") == week] if week is not None else fb


def add_feedback(text: str, path: Path | None = None, week: str | None = None) -> None:
    path = path or feedback_file()
    fb = _read(path)
    fb.append({"at": datetime.now().isoformat(timespec="seconds"), "week": week, "text": text.strip()[:1000]})
    _write(path, fb[-100:])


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
