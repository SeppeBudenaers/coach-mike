"""Command line: coach-mike status | plan | today."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

from .config import load_profile
from .intervals import TAG, IntervalsClient
from .workouts import WeekPlan, to_intervals_event, to_intervals_text

DATA = Path("data")


def next_monday(d: date) -> date:
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7)


def cmd_status(args, profile, ic) -> None:
    from .coach import gather

    today = date.today()
    snap = gather(ic, today, today, today + timedelta(days=6))
    w = snap.wellness
    print(f"Coach Mike status for {profile.athlete.name}, {today:%a %d %b %Y}\n")
    if "error" in w:
        print(f"  {w['error']}")
    else:
        print(f"  Fitness {w['fitness_ctl']}  Fatigue {w['fatigue_atl']}  Form {w['form']}  Ramp {w['ramp_rate']}")
    print(f"  Avg weekly load (4 weeks): {snap.recent_load:.0f}")

    week = [a for a in snap.activities if date.fromisoformat(a["date"]) > today - timedelta(days=7)]
    by_sport: dict[str, int] = {}
    for a in week:
        by_sport[a["sport"]] = by_sport.get(a["sport"], 0) + a["minutes"]
    print("  Last 7 days: " + (", ".join(f"{s} {m // 60}h{m % 60:02d}" for s, m in by_sport.items()) or "nothing"))

    for g in profile.goals:
        if g.type == "body_weight" and g.current_kg and g.target_kg:
            now = w.get("weight_kg_latest") or g.current_kg
            done = (g.current_kg - now) / (g.current_kg - g.target_kg) if g.current_kg != g.target_kg else 1
            print(f"  {g.title}: {now} kg -> {g.target_kg} kg ({max(0, done):.0%} of the way)")

    print("\n  Next 7 days on your calendar:")
    for e in snap.calendar or [{"date": "", "name": "(nothing planned)", "category": "", "by_coach_mike": False}]:
        mark = " [Coach Mike]" if e["by_coach_mike"] else ""
        print(f"    {e['date']}  {e['name']}{mark}")
    for warn in profile.warnings():
        print(f"\n  Warning: {warn}")


def cmd_plan(args, profile, ic) -> None:
    from .coach import Coach, gather

    today = date.today()
    start = date.fromisoformat(args.start) if args.start else next_monday(today)
    if start < today:
        sys.exit("Can't plan in the past.")
    end = start + timedelta(days=args.days - 1)
    print(f"Planning {start:%a %d %b} to {end:%a %d %b} with {profile.models.plan}...", flush=True)
    snap = gather(ic, today, start, end)
    plan, errs = Coach(profile).plan(snap, start, args.days)
    show_plan(plan)

    DATA.mkdir(exist_ok=True)
    out = DATA / f"plan-{start.isoformat()}.json"
    out.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    print(f"\nSaved to {out}")

    if errs:
        print("\nThe plan still breaks these safety rules, so it was NOT sent to Intervals.icu:")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    if not args.push:
        print("\nDry run. Run again with --push to put these workouts on your Intervals.icu calendar.")
        return
    push(ic, plan, start, end)


def cmd_push(args, profile, ic) -> None:
    """Push a saved plan file without asking Claude again."""
    plan = WeekPlan.model_validate_json(Path(args.file).read_text(encoding="utf-8"))
    days = sorted(w.day for w in plan.workouts)
    if not days:
        sys.exit("Plan has no workouts.")
    show_plan(plan)
    push(ic, plan, days[0], days[-1])


def push(ic: IntervalsClient, plan: WeekPlan, start: date, end: date) -> None:
    removed = ic.delete_our_workouts(start, end)
    events = [to_intervals_event(w, f"{TAG}{w.date}:{i}") for i, w in enumerate(plan.workouts)]
    ic.create_events(events)
    print(f"\nPushed {len(events)} workouts to Intervals.icu" + (f" (replaced {removed} older Coach Mike workouts)." if removed else "."))
    print("Your calendar entries that Coach Mike didn't create were left alone.")


def show_plan(plan: WeekPlan) -> None:
    print(f"\n{plan.summary}\n")
    total = 0.0
    for w in sorted(plan.workouts, key=lambda w: w.date):
        total += w.minutes
        where = "indoor" if w.indoor else "outdoor"
        print(f"{w.day:%a %d %b}  {w.sport:<8} {w.name}  ({w.minutes:.0f} min, load ~{w.load}, {w.intensity}, {where})")
        print(f"    {w.purpose}")
        if w.sport != "strength":
            print("    " + to_intervals_text(w).replace("\n", "\n    "))
        print()
    print(f"Total: {total / 60:.1f} h, load ~{sum(w.load for w in plan.workouts)}")


def cmd_today(args, profile, ic) -> None:
    from .coach import Coach, gather

    today = date.today()
    snap = gather(ic, today, today - timedelta(days=1), today + timedelta(days=1))
    print(Coach(profile).today(snap))


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    ap = argparse.ArgumentParser(prog="coach-mike", description="Your AI endurance coach on top of Intervals.icu")
    ap.add_argument("--profile", help="athlete profile JSON (default: profiles/me.json or $COACH_MIKE_PROFILE)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="fitness, last week and what's planned (no AI, free)")
    p = sub.add_parser("plan", help="plan the coming days with Claude (dry run unless --push)")
    p.add_argument("--start", help="first day, YYYY-MM-DD (default: next Monday)")
    p.add_argument("--days", type=int, default=7, choices=range(1, 15), metavar="1-14")
    p.add_argument("--push", action="store_true", help="put the workouts on your Intervals.icu calendar")
    p = sub.add_parser("push", help="push a saved plan file from data/ without asking Claude again")
    p.add_argument("file")
    sub.add_parser("today", help="today's message from Coach Mike")
    args = ap.parse_args(argv)

    profile = load_profile(args.profile)
    ic = IntervalsClient(profile.api_key(), profile.intervals.athlete_id)
    {"status": cmd_status, "plan": cmd_plan, "push": cmd_push, "today": cmd_today}[args.cmd](args, profile, ic)


if __name__ == "__main__":
    main()
