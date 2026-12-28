"""A made-up year of swims, rides and runs, so the dashboard has something to show before you connect anything.

A few template sessions are simulated second by second and go through the same code as real FIT files. The year is
then built from those templates, a little weaker the further back you go. Nothing is written to disk.
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from . import library

FTP, WEEKS = 235, 52
NUMBERS = {"weight_kg": 75.4, "height_cm": 180, "resting_hr_bpm": 52, "ftp_w": FTP, "indoor_ftp_w": 228, "lthr_bpm": 168,
           "max_hr_bpm": 189, "run_lthr_bpm": 172, "run_threshold_pace": "5:05", "swim_threshold_pace": "2:05"}

# Rides are (minutes, share of FTP) blocks; runs and swims are (minutes, km/h) blocks.
RIDES = {
    "Zwift - Sweet spot 2x15": [(12, .55), (15, .9), (5, .5), (15, .91), (8, .5)],
    "Zwift - VO2 max 5x3": [(12, .58), *[(3, 1.16), (3, .45)] * 5, (8, .5)],
    "Zwift - Race": [(10, .6), (1, 2.0), (12, .97), (.5, 2.5), (14, .95), (.25, 3.7), (6, .45)],
    "Zwift - Endurance": [(8, .55), (60, .68), (7, .5)],
    "Alpe du Zwift": [(12, .6), (58, .93), (10, .4)],
    "FTP test": [(15, .6), (5, 1.1), (8, .45), (20, 1.05), (10, .45)],
}
OUTSIDE = {"Long ride": [(20, .58), (45, .67), (10, .85), (50, .62), (8, .9), (30, .58)]}
RUNS = {"Easy run": [(38, 9.6)], "Long run": [(70, 9.4)], "Run intervals": [(10, 9.2), *[(4, 12.4), (2, 7.5)] * 5, (8, 9)],
        "Parkrun": [(25.5, 11.9)], "Run off the bike": [(20, 10.4)]}
SWIMS = {"Pool - technique": [(40, 2.35)], "Pool - endurance": [(50, 2.65)]}


def _simulate(sport: str, blocks: list[tuple], outside: bool, rng: random.Random) -> dict:
    records, hr, km, alt, i = [], 95.0, 0.0, 20.0, 0
    for minutes, level in blocks:
        for _ in range(int(minutes * 60)):
            effort = level if sport == "ride" else level / 11.8 if sport == "run" else level / 3.2
            watts = max(0, FTP * level * rng.gauss(1, .06)) if sport == "ride" else None
            target = min(186, 78 + 88 * effort + i / 600)  # heart rate lags behind effort and drifts up slowly
            hr += (target - hr) / 45
            speed = level if sport != "ride" else 31 * max(level, .3) ** .4
            km += speed / 3600
            alt += rng.uniform(-.25, .25) if outside else 0
            cadence = {"ride": 88, "run": 84, "swim": None}[sport]
            records.append((i, watts and round(watts), round(hr), cadence and cadence + rng.randint(-3, 3), km * 1000,
                            round(alt, 1) if outside else None, outside))
            i += 1
    names = {"ride": "cycling", "run": "running", "swim": "swimming"}
    climb = 420 if sport == "ride" and outside else 0
    return library.summarize(records, {"sport": names[sport], "total_timer_time": i, "total_ascent": climb})


@lru_cache(maxsize=1)
def _templates() -> dict[str, dict]:
    rng, out = random.Random(7), {}
    for sport, group, outside in (("ride", RIDES, False), ("ride", OUTSIDE, True), ("run", RUNS, True), ("swim", SWIMS, False)):
        for name, blocks in group.items():
            out[name] = _simulate(sport, blocks, outside, rng)
    out["Alpe du Zwift"].update(climb=1036, km=26.4)
    return out


def _scaled(a: dict, form: float) -> dict:
    """The same session at another fitness: more or fewer watts, or a faster or slower run."""
    a = dict(a)
    if a.get("best"):
        for k in ("power", "np", "max_power", "kj"):
            a[k] = round(a[k] * form)
        a["best"] = [round(x * form) for x in a["best"]]
        for key, step in (("watts", 10), ("hr_at", 25)):
            moved: dict = {}
            for w, v in a[key].items():
                band = str(int(int(w) * form // step * step))
                moved[band] = v if key == "hr_at" or band not in moved else moved[band] + v
            a[key] = moved
        a["trace"] = {**a["trace"], "power": [p and round(p * form) for p in a["trace"]["power"]]}
    else:
        a["seconds"] = round(a["seconds"] / form)
        if a.get("run_best"):
            a["run_best"] = {k: round(v / form) for k, v in a["run_best"].items()}
    return a


@lru_cache(maxsize=1)
def _year(today: date) -> list[dict]:
    rng, templates, out = random.Random(21), _templates(), []

    def add(day: date, at: time, name: str, form: float) -> None:
        start = datetime.combine(day, at) + timedelta(minutes=rng.randint(0, 25))
        if day >= today:
            return
        a = _scaled(templates[name], form * rng.uniform(.97, 1.01))
        a.update(ts=int(start.timestamp()), id=str(int(start.timestamp())), start=start.isoformat(timespec="seconds"), name=name)
        if a.get("drift") is not None:
            a["drift"] = round(max(.4, a["drift"] - rng.uniform(1, 6)), 1)
        if a["sport"] == "ride":
            a["ftp"] = FTP if day > today - timedelta(weeks=9) else round(FTP * form / 5) * 5
        out.append(a)

    monday = today - timedelta(days=today.weekday())
    for ago in range(WEEKS, -1, -1):
        week, n = monday - timedelta(weeks=ago), WEEKS - ago
        form = 1 - .16 * (ago - 8) / WEEKS if ago > 8 else 1 if ago > 6 else .92  # best shape two months ago
        if ago in (22, 23):  # two weeks of holiday
            continue
        easy = n % 4 == 3
        hard = "FTP test" if n % 8 == 4 else ("Zwift - Sweet spot 2x15", "Zwift - Race", "Zwift - VO2 max 5x3")[n % 3]
        plan = [(1, time(18, 30), "Zwift - Endurance" if easy else hard), (2, time(18), "Easy run"),
                (3, time(19), "Pool - technique" if n % 2 else "Pool - endurance"),
                (5, time(9), "Alpe du Zwift" if n % 6 == 5 else "Long ride"),
                (6, time(10), "Easy run" if easy else "Long run")]
        if n % 3 == 1:
            plan.append((5, time(12), "Run off the bike"))
        if n % 5 == 2:
            plan[1] = (2, time(18), "Run intervals")
        if n % 7 == 6:
            plan[-1] = (6, time(9), "Parkrun")
        for weekday, at, name in plan:
            if rng.random() > .1:  # life gets in the way now and then
                add(week + timedelta(days=weekday), at, name, form)
    return sorted(out, key=lambda a: a["ts"])


def activities(today: date | None = None) -> list[dict]:
    return [dict(a) for a in _year(today or date.today())]


def remote(today: date | None = None) -> dict:
    """The part that normally comes from Intervals.icu."""
    today, rng = today or date.today(), random.Random(3)
    weekly = [((today - timedelta(weeks=w)).isoformat(), w) for w in range(WEEKS, -1, -1)]
    return {"numbers": dict(NUMBERS),
            "weights": {d: round(75.4 + 3.4 * w / WEEKS + (rng.uniform(-.3, .3) if w else 0), 1) for d, w in weekly},
            "body_fat": {d: round(16.5 + 2.5 * w / WEEKS, 1) for d, w in weekly},
            "steps": {(today - timedelta(days=n)).isoformat(): rng.randint(5200, 12500) for n in range(120, 0, -1)}}


def activity(aid: str) -> dict:
    a = next((dict(a) for a in _year(date.today()) if a["id"] == aid), None)
    if a is None:
        raise ValueError("That demo activity doesn't exist.")
    a.pop("watts", None)
    a["step"] = library.STEP
    return a
