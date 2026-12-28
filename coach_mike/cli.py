"""Command line: coach-mike status | plan | push | today | serve."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

from . import service
from . import settings as st
from .config import load_profile
from .intervals import IntervalsClient
from .workouts import WeekPlan, to_intervals_text


def cmd_status(args, profile, ic) -> None:
    s = service.status(profile, ic)
    w = s["wellness"]
    print(f"Coach Mike status for {s['athlete']}, {date.today():%a %d %b %Y}\n")
    if "error" in w:
        print(f"  {w['error']}")
    else:
        print(f"  Fitness {w['fitness_ctl']}  Fatigue {w['fatigue_atl']}  Form {w['form']}  Ramp {w['ramp_rate']}")
    print(f"  Avg weekly load (4 weeks): {s['recent_load']}")
    by_sport: dict[str, int] = {}
    for a in s["recent"]:
        by_sport[a["sport"]] = by_sport.get(a["sport"], 0) + a["minutes"]
    print("  Last 7 days: " + (", ".join(f"{k} {m // 60}h{m % 60:02d}" for k, m in by_sport.items()) or "nothing"))
    for g in s["goals"]:
        if "progress" in g:
            print(f"  {g['title']}: {g['now_kg']} kg -> {g['target_kg']} kg ({g['progress']:.0%} of the way)")
    print("\n  Next 7 days on your calendar:")
    for e in s["calendar"] or [{"date": "", "name": "(nothing planned)", "by_coach_mike": False}]:
        print(f"    {e['date']}  {e['name']}" + (" [Coach Mike]" if e["by_coach_mike"] else ""))
    for warn in s["warnings"]:
        print(f"\n  Warning: {warn}")


def cmd_plan(args, profile, ic) -> None:
    today = date.today()
    start = date.fromisoformat(args.start) if args.start else service.next_monday(today)
    if start < today:
        sys.exit("Can't plan in the past.")
    end = start + timedelta(days=args.days - 1)
    print(f"Planning {start:%a %d %b} to {end:%a %d %b} with {profile.models.plan}...", flush=True)
    plan, errs, out = service.make_plan(profile, ic, start, args.days)
    show_plan(plan)
    print(f"\nSaved to {out}")
    if errs:
        print("\nThe plan still breaks these safety rules, so it was NOT sent to Intervals.icu:")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    if not args.push:
        print("\nDry run. Run again with --push to put these workouts on your Intervals.icu calendar.")
        return
    report_push(*service.push(ic, plan))


def cmd_push(args, profile, ic) -> None:
    """Push a saved plan file without asking Claude again."""
    plan = WeekPlan.model_validate_json(Path(args.file).read_text(encoding="utf-8"))
    if not plan.workouts:
        sys.exit("Plan has no workouts.")
    show_plan(plan)
    report_push(*service.push(ic, plan))


def report_push(pushed: int, removed: int) -> None:
    print(f"\nPushed {pushed} workouts to Intervals.icu" + (f" (replaced {removed} older Coach Mike workouts)." if removed else "."))
    print("Your calendar entries that Coach Mike didn't create were left alone.")


def show_plan(plan: WeekPlan) -> None:
    print(f"\n{plan.summary}\n")
    for w in sorted(plan.workouts, key=lambda w: w.date):
        where = "indoor" if w.indoor else "outdoor"
        print(f"{w.day:%a %d %b}  {w.sport:<8} {w.name}  ({w.minutes:.0f} min, load ~{w.load}, {w.intensity}, {where})")
        print(f"    {w.purpose}")
        if w.sport != "strength":
            print("    " + to_intervals_text(w).replace("\n", "\n    "))
        print()
    print(f"Total: {sum(w.minutes for w in plan.workouts) / 60:.1f} h, load ~{sum(w.load for w in plan.workouts)}")


def cmd_today(args, profile, ic) -> None:
    from .coach import Coach, gather

    today = date.today()
    snap = gather(ic, today, today - timedelta(days=1), today + timedelta(days=1))
    print(Coach(profile).today(snap))


def main(argv: list[str] | None = None) -> None:
    load_dotenv(st.ENV)  # next to data/ and profiles/, also when Coach Mike is installed somewhere else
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
    p = sub.add_parser("serve", help="open the Coach Mike web app on this computer")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default=os.environ.get("COACH_MIKE_HOST", "127.0.0.1"),
                   help="address to listen on (default: this computer only; there is no password, so keep it private)")
    p.add_argument("--demo", action="store_true", help="always use made-up data (otherwise: the choice in Settings)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    p = sub.add_parser("relay", help="run the shared Discord bot for other people's Coach Mikes (only for whoever hosts it)")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--host", default="127.0.0.1", help="address to listen on; put a proxy with https in front of it")
    p = sub.add_parser("import", help="add FIT files (folders, zips or files) to your activity library")
    p.add_argument("paths", nargs="+")
    sub.add_parser("sync", help="fetch new activities from Intervals.icu into the library (read-only there)")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        from .web import serve

        serve(args.profile, port=args.port, demo=True if args.demo else None, open_browser=not args.no_browser, host=args.host)
        return
    if args.cmd == "relay":
        from .relay import serve

        serve(args.host, args.port)
        return
    if args.cmd == "import":
        from . import library

        r = library.import_paths(args.paths)
        print(f"{r['files']} files: {r['new']} new, {r['duplicate']} already there, {len(r['failed'])} unreadable.")
        return
    profile = load_profile(args.profile)
    ic = IntervalsClient(profile.api_key(), profile.intervals.athlete_id)
    if args.cmd == "sync":
        from . import library

        r = library.sync(ic)
        print(f"Added {r['new']} activities ({r['remote']} on Intervals.icu).")
        return
    {"status": cmd_status, "plan": cmd_plan, "push": cmd_push, "today": cmd_today}[args.cmd](args, profile, ic)


if __name__ == "__main__":
    main()
