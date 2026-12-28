"""Goals you pick from menus, and what each one really asks of you.

KINDS lists every kind of goal and its fields; the Settings page builds its menus from it. evaluate() turns a
goal into numbers: a sub-60 Alpe du Zwift becomes watts for an hour at your weight, compared with what you can
do now. Everything is worked out again whenever your weight, FTP, best efforts or target weight change.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta

GROUPS = {"zwift": "Zwift", "ride": "Cycling", "run": "Running", "swim": "Swimming", "triathlon": "Triathlon",
          "health": "Health", "other": "Other"}

# --- facts ---------------------------------------------------------------------
# Zwift climbs: km and metres up, from zwiftinsider.com/koms
ZWIFT_CLIMBS = {"alpe": ("Alpe du Zwift", 12.2, 1036), "ventop": ("Ven-Top", 19.0, 1481), "epic": ("Epic KOM", 9.5, 416),
                "innsbruck": ("Innsbruck KOM", 7.4, 400), "keith": ("Keith Hill", 4.3, 225), "box": ("Box Hill", 3.0, 135),
                "leith": ("Leith Hill", 1.9, 133), "fox": ("Fox Hill", 2.4, 121), "volcano": ("Volcano KOM", 3.8, 129),
                "petit": ("Petit KOM", 2.7, 105), "hilly": ("Hilly KOM", 0.9, 51)}
# Zwift category limits for open races (FTP in W/kg, minimum watts, 5-minute-style maximal aerobic power in W/kg),
# from zwiftinsider.com/category-enforcement
CATEGORIES = {"A": (4.2, 250, 5.1), "B": (3.36, 200, 4.1), "C": (2.625, 150, 3.2)}
# Where each category starts on Zwift Racing Score, for standard races (zwiftinsider.com/racing-score). Organisers can differ.
# E is everything below D, so it isn't a goal.
SCORES = {"A": 690, "B": 520, "C": 350, "D": 180}
RUNS = {"5k": ("5K", 5), "10k": ("10K", 10), "15k": ("15K", 15), "10mi": ("10 miles", 16.09),
        "half": ("half marathon", 21.0975), "marathon": ("marathon", 42.195)}
SWIMS = {str(m): (f"{m} m", m) for m in (50, 100, 200, 400, 750, 1000, 1500, 1900, 3000, 3800, 5000)}
STROKES = {"free": "Freestyle", "breast": "Breaststroke", "back": "Backstroke", "fly": "Butterfly", "medley": "Medley"}
# name, swim km, ride km, run km, minutes in transition, usual weekly training hours
TRIS = {"sprint": ("sprint triathlon", 0.75, 20, 5, 6, "5 to 7"), "olympic": ("Olympic triathlon", 1.5, 40, 10, 6, "7 to 10"),
        "half": ("70.3", 1.9, 90, 21.1, 9, "10 to 14"), "full": ("full-distance triathlon", 3.8, 180, 42.2, 14, "14 to 20")}
POWER_TIMES = {"5": "5 seconds", "60": "1 minute", "300": "5 minutes", "1200": "20 minutes", "3600": "1 hour"}
PERIODS = {"once": "In one go", "week": "Per week", "month": "Per month", "year": "Per year"}
PERIOD_DAYS = {"week": 7, "month": 30, "year": 365}
READY = 0.7  # a longest session of 70% of an event's distance is a common rule of thumb for finishing it
DEFAULT_PACE = {"swim": 1350, "ride": 129, "run": 375}  # s per km when there is nothing recent: 2:15/100 m, 28 km/h, 6:15/km


def _names(table: dict) -> dict:
    return {k: (v[0] if isinstance(v, tuple) else v)[0].upper() + (v[0] if isinstance(v, tuple) else v)[1:]
            for k, v in table.items()}


# --- fields --------------------------------------------------------------------
def _select(key, label, options, default=None):
    return {"key": key, "label": label, "type": "select", "options": options, "default": default or next(iter(options))}


def _number(key, label, unit, lo, hi, step=1):
    return {"key": key, "label": label, "type": "number", "unit": unit, "min": lo, "max": hi, "step": step}


def _time(key, label, lo, hi, hours=True):  # stored in seconds
    return {"key": key, "label": label, "type": "time", "hours": hours, "min": lo, "max": hi}


_PERIOD = _select("period", "Counted", PERIODS)
_UNIT = _select("unit", "Measured in", {"wkg": "W/kg", "w": "Watts"})
_POWER = {"key": "value", "label": "Target", "type": "number", "unit": "", "min": 0.5, "max": 2500, "step": 0.01}

KINDS: dict[str, dict] = {
    # Zwift
    "zwift_climb": {"group": "zwift", "label": "Climb under a target time", "type": "event_time", "fields": [
        _select("climb", "Climb", _names(ZWIFT_CLIMBS)), _time("time_s", "Target time", 60, 18000)]},
    "zwift_category": {"group": "zwift", "label": "Race category", "type": "race_category", "fields": [
        _select("category", "Category", {"D": "D", "C": "C", "B": "B", "A": "A"}, "C"),
        _select("system", "Races sorted by", {"score": "Racing Score (most races)", "wkg": "W/kg (older system)"})]},
    "zwift_distance": {"group": "zwift", "label": "Distance", "type": "distance", "fields": [
        _number("km", "Distance", "km", 1, 60000), _PERIOD]},
    "zwift_elevation": {"group": "zwift", "label": "Climbing metres", "type": "distance", "fields": [
        _number("metres", "Climbing", "m", 10, 1000000), _PERIOD]},
    "zwift_races": {"group": "zwift", "label": "Number of races", "type": "distance", "fields": [
        _number("count", "Races", "", 1, 500), _select("period", "Counted", {k: v for k, v in PERIODS.items() if k != "once"}, "month")]},
    "zwift_score": {"group": "zwift", "label": "Racing Score", "type": "event_time", "fields": [
        _number("score", "Target score", "", 1, 1000)]},
    "zwift_podiums": {"group": "zwift", "label": "Podiums", "type": "distance", "fields": [
        _number("count", "Podiums", "", 1, 500), _number("podiums_now", "Podiums so far", "", 0, 500)]},
    # Cycling
    "ride_distance": {"group": "ride", "label": "Distance", "type": "distance", "fields": [
        _number("km", "Distance", "km", 1, 60000), _PERIOD]},
    "ride_elevation": {"group": "ride", "label": "Climbing metres", "type": "distance", "fields": [
        _number("metres", "Climbing", "m", 10, 1000000), _PERIOD]},
    "ride_speed": {"group": "ride", "label": "Average speed", "type": "event_time", "fields": [
        _number("kmh", "Average speed", "km/h", 10, 60, 0.5), _number("km", "Over", "km", 1, 400)]},
    "ride_climb": {"group": "ride", "label": "Climb under a target time", "type": "event_time", "fields": [
        _number("km", "Length", "km", 0.2, 60, 0.1), _number("metres", "Height gain", "m", 10, 4000),
        _time("time_s", "Target time", 60, 36000)]},
    "ride_event": {"group": "ride", "label": "Event: sportive or gran fondo", "type": "finish_event", "fields": [
        _number("km", "Distance", "km", 10, 500), _number("metres", "Climbing", "m", 0, 10000)]},
    "ride_tour": {"group": "ride", "label": "Cycling holiday", "type": "finish_event", "fields": [
        _number("days", "Riding days", "days", 2, 60), _number("km", "Distance per day", "km", 10, 300),
        _number("metres", "Climbing per day", "m", 0, 6000)]},
    "ride_ftp": {"group": "ride", "label": "FTP", "type": "event_time", "fields": [_UNIT, _POWER]},
    "ride_power": {"group": "ride", "label": "Best power", "type": "event_time", "fields": [
        _select("seconds", "For", POWER_TIMES, "300"), _UNIT, _POWER]},
    # Running
    "run_time": {"group": "run", "label": "Distance in a target time", "type": "event_time", "fields": [
        _select("distance", "Distance", _names(RUNS)), _time("time_s", "Target time", 600, 36000)]},
    "run_pace": {"group": "run", "label": "Pace over a distance", "type": "event_time", "fields": [
        _select("distance", "Distance", _names(RUNS)), _time("pace_s", "Pace per km", 150, 720, False)]},
    "run_event": {"group": "run", "label": "Finish an event", "type": "finish_event", "fields": [
        _select("distance", "Distance", _names(RUNS))]},
    "run_distance": {"group": "run", "label": "Distance", "type": "distance", "fields": [
        _number("km", "Distance", "km", 1, 10000), _PERIOD]},
    # Swimming
    "swim_time": {"group": "swim", "label": "Distance in a target time", "type": "event_time", "fields": [
        _select("distance", "Distance", _names(SWIMS), "400"), _select("stroke", "Stroke", STROKES),
        _time("time_s", "Target time", 20, 14400)]},
    "swim_pace": {"group": "swim", "label": "Pace over a distance", "type": "event_time", "fields": [
        _select("distance", "Distance", _names(SWIMS), "400"), _select("stroke", "Stroke", STROKES),
        _time("pace_s", "Pace per 100 m", 45, 360, False)]},
    "swim_event": {"group": "swim", "label": "Finish an event", "type": "finish_event", "fields": [
        _select("distance", "Distance", _names(SWIMS), "1000")]},
    "swim_distance": {"group": "swim", "label": "Distance", "type": "distance", "fields": [
        _number("metres", "Distance", "m", 25, 2000000), _select("stroke", "Stroke", STROKES), _PERIOD]},
    # Triathlon
    "tri_finish": {"group": "triathlon", "label": "Finish an event", "type": "finish_event", "fields": [
        _select("distance", "Distance", _names(TRIS))]},
    "tri_time": {"group": "triathlon", "label": "Event in a target time", "type": "event_time", "fields": [
        _select("distance", "Distance", _names(TRIS)), _time("time_s", "Target time", 2400, 61200)]},
    "tri_steps": {"group": "triathlon", "label": "Work up to a distance", "type": "progression", "fields": [
        _select("distance", "Up to", {k: v for k, v in _names(TRIS).items() if k != "sprint"}, "half"),
        _select("done", "Longest finished so far", {"none": "None yet", **_names(TRIS)})]},
    "tri_bricks": {"group": "triathlon", "label": "Brick sessions (ride, then run)", "type": "distance", "fields": [
        _number("count", "Bricks per month", "", 1, 30)]},
    # Health
    "weight": {"group": "health", "label": "Weight", "type": "body_weight", "fields": [
        _number("target_kg", "Target weight", "kg", 35, 200, 0.5)]},
    "body_fat": {"group": "health", "label": "Body fat", "type": "event_time", "fields": [
        _number("percent", "Target", "%", 5, 50, 0.5)]},
    "resting_hr": {"group": "health", "label": "Resting heart rate", "type": "event_time", "fields": [
        _number("bpm", "Target", "bpm", 35, 90)]},
    "steps": {"group": "health", "label": "Steps per day", "type": "distance", "fields": [
        _number("count", "Steps per day", "", 1000, 50000, 500)]},
    "hours": {"group": "health", "label": "Training hours per week", "type": "distance", "fields": [
        _number("count", "Hours per week", "h", 0.5, 35, 0.5)]},
    "sessions": {"group": "health", "label": "Training sessions per week", "type": "distance", "fields": [
        _number("count", "Sessions per week", "", 1, 21)]},
}
SPORTS = {"zwift": "ride", "ride": "ride", "run": "run", "swim": "swim", "triathlon": "triathlon"}


def catalogue() -> dict:
    return {"groups": GROUPS, "kinds": KINDS}


# --- keeping goals tidy ----------------------------------------------------------
def upgrade(g: dict) -> dict:
    """Give a goal written before the menus existed its kind, where that can be told for certain."""
    if g.get("kind"):
        return g
    g, t, s = dict(g), g.get("type"), g.get("sport")
    new: dict = {}
    if t == "body_weight" and g.get("target_kg"):
        new = {"kind": "weight"}
    elif t == "race_category" and s == "ride" and g.get("target") in CATEGORIES:
        new = {"kind": "zwift_category", "category": g["target"]}
    elif t == "event_time" and s == "run":
        name = next((k for k, v in RUNS.items() if v[1] == g.get("distance_km")), None)
        pace, took = _seconds(g.get("target_pace_min_per_km")), _seconds(g.get("target_time"))
        if name and pace:
            new = {"kind": "run_pace", "distance": name, "pace_s": pace}
        elif name and took:
            new = {"kind": "run_time", "distance": name, "time_s": took}
    elif t == "finish_event" and s == "ride":
        new = {"kind": "ride_event"}
    elif t == "distance" and s == "swim" and g.get("distance_m"):
        new = {"kind": "swim_distance", "metres": g["distance_m"], "stroke": "free", "period": "once"}
    elif t == "progression" and s == "triathlon":
        last = {"olympic": "olympic", "70.3": "half", "half": "half", "full": "full", "ironman": "full"}.get(
            str((g.get("steps") or [""])[-1]).lower())
        if last:
            new = {"kind": "tri_steps", "distance": last, "done": "none"}
    if new:
        for k in ("target", "current", "previous_best", "distance_km", "distance_m", "target_pace_min_per_km",
                  "target_time", "steps"):
            g.pop(k, None)
        g.update(new)
    return g


def _seconds(text) -> int | None:
    parts = str(text or "").split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        return None
    out = 0
    for p in parts:
        out = out * 60 + int(p)
    return out


def tidy(g: dict) -> dict:
    """Check a goal's fields and write its title, type and sport. Empty numbers are allowed: the page asks for them."""
    g = upgrade(g)
    kind = g.get("kind")
    if not kind:
        return g
    if kind not in KINDS:
        raise ValueError(f"unknown kind of goal '{kind}'")
    spec = KINDS[kind]
    for f in spec["fields"]:
        v = g.get(f["key"])
        if f["type"] == "select":
            v = f["default"] if v in (None, "") else str(v)
            if v not in f["options"]:
                raise ValueError(f"{f['label']}: '{v}' isn't one of the choices")
            g[f["key"]] = v
        elif v in (None, ""):
            g.pop(f["key"], None)
        else:
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{f['label']}: fill in a number") from None
            if not f["min"] <= v <= f["max"]:  # also refuses NaN
                lo, hi = (clock(f["min"]), clock(f["max"])) if f["type"] == "time" else (_n(f["min"]), _n(f["max"]))
                raise ValueError(f"{f['label']}: pick something between {lo} and {hi}")
            g[f["key"]] = int(v) if v == int(v) else v
    g["type"], g["sport"], g["title"] = spec["type"], SPORTS.get(spec["group"]), title(g)
    return g


def missing(g: dict) -> list[str]:
    return [f["label"].lower() for f in KINDS[g["kind"]]["fields"] if g.get(f["key"]) in (None, "")]


# --- wording -----------------------------------------------------------------------
def clock(s: float) -> str:
    s = round(s)
    h, m = s // 3600, s % 3600 // 60
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"


def _n(v: float, d: int = 0) -> str:
    out = f"{v:,.{d}f}"
    return out.rstrip("0").rstrip(".") if d else out


def _per(g: dict) -> str:
    return " in one go" if g["period"] == "once" else " a " + g["period"]


def _a(name: str) -> str:
    return ("an " if name[0] in "AEIOaeiou" else "a ") + name


def title(g: dict) -> str:
    k = g["kind"]
    if missing(g):
        return {"ride_event": "Ride a sportive", "ride_tour": "Go on a cycling holiday"}.get(k, KINDS[k]["label"])
    stroke = "" if g.get("stroke", "free") == "free" else " " + STROKES[g["stroke"]].lower()
    on = " on Zwift" if k.startswith("zwift") else ""
    if k == "zwift_climb":
        return f"{ZWIFT_CLIMBS[g['climb']][0]} under {clock(g['time_s'])}"
    if k == "zwift_category":
        return f"Reach Zwift category {g['category']}"
    if k == "zwift_races":
        return f"{_n(g['count'])} Zwift race{'' if g['count'] == 1 else 's'} a {g['period']}"
    if k == "zwift_score":
        return f"Zwift Racing Score of {_n(g['score'])}"
    if k == "zwift_podiums":
        return f"{_n(g['count'])} Zwift podium{'' if g['count'] == 1 else 's'}"
    if k in ("zwift_distance", "ride_distance"):
        return f"Ride {_n(g['km'])} km{on}{_per(g)}"
    if k in ("zwift_elevation", "ride_elevation"):
        return f"Climb {_n(g['metres'])} m{on}{_per(g)}"
    if k == "ride_speed":
        return f"Average {_n(g['kmh'], 1)} km/h over {_n(g['km'], 1)} km"
    if k == "ride_climb":
        return f"Climb {_n(g['km'], 1)} km at {_n(g['metres'] / g['km'] / 10, 1)}% under {clock(g['time_s'])}"
    if k == "ride_event":
        return f"Finish a {_n(g['km'])} km sportive"
    if k == "ride_tour":
        return f"{_n(g['days'])}-day cycling holiday, {_n(g['km'])} km a day"
    if k in ("ride_ftp", "ride_power"):
        value = f"{_n(g['value'], 2)} W/kg" if g["unit"] == "wkg" else f"{_n(g['value'])} W"
        return f"FTP of {value}" if k == "ride_ftp" else f"{value} for {POWER_TIMES[g['seconds']]}"
    if k == "run_time":
        return f"Run {_a(RUNS[g['distance']][0]) if g['distance'] in ('half', 'marathon') else RUNS[g['distance']][0]} under {clock(g['time_s'])}"
    if k == "run_pace":
        return f"Run {_a(RUNS[g['distance']][0]) if g['distance'] in ('half', 'marathon') else RUNS[g['distance']][0]} at {clock(g['pace_s'])} per km"
    if k == "run_event":
        return f"Finish a {RUNS[g['distance']][0]}" if g["distance"] != "10mi" else "Finish a 10-mile run"
    if k == "run_distance":
        return f"Run {_n(g['km'])} km{_per(g)}"
    if k == "swim_time":
        return f"Swim {SWIMS[g['distance']][0]}{stroke} under {clock(g['time_s'])}"
    if k == "swim_pace":
        return f"Swim {SWIMS[g['distance']][0]}{stroke} at {clock(g['pace_s'])} per 100 m"
    if k == "swim_event":
        return f"Finish a {SWIMS[g['distance']][0]} swim"
    if k == "swim_distance":
        return f"Swim {_n(g['metres'])} m{stroke}{_per(g)}"
    if k == "tri_finish":
        return f"Finish {_a(TRIS[g['distance']][0])}"
    if k == "tri_time":
        return f"{TRIS[g['distance']][0][0].upper()}{TRIS[g['distance']][0][1:]} under {clock(g['time_s'])}"
    if k == "tri_steps":
        return f"Work up to {_a(TRIS[g['distance']][0])}"
    return {"tri_bricks": "{} bricks a month", "weight": "Reach {} kg", "body_fat": "Reach {}% body fat",
            "resting_hr": "Resting heart rate of {}", "steps": "{} steps a day", "hours": "Train {} hours a week",
            "sessions": "Train {} times a week"}[k].format(_n(next(g[f["key"]] for f in KINDS[k]["fields"]), 1))


# --- cycling: power, speed and time ------------------------------------------------
# Share of FTP you can hold for a duration in seconds: the usual shape of a trained rider's power curve.
_CURVE = [(5, 4.0), (60, 1.9), (300, 1.2), (600, 1.10), (1200, 1.05), (2400, 1.02), (3600, 1.0), (5400, 0.95),
          (7200, 0.91), (10800, 0.86), (18000, 0.78), (36000, 0.68)]
# The formula lands about 4% above the times people really ride on Zwift (zwiftinsider.com/alpe-estimates).
ZWIFT_FACTOR = 0.96


def share_of_ftp(seconds: float) -> float:
    if seconds <= _CURVE[0][0]:
        return _CURVE[0][1]
    for (t0, f0), (t1, f1) in zip(_CURVE, _CURVE[1:]):
        if seconds <= t1:
            return f0 + (f1 - f0) * math.log(seconds / t0) / math.log(t1 / t0)
    return _CURVE[-1][1]


def climb_watts(km: float, metres: float, seconds: float, kg: float, zwift: bool = False) -> float:
    """Average power to cover a distance and height gain in a time: gravity, rolling and air, no wind or drafting."""
    slope = metres / (km * 1000)
    v = km * 1000 / seconds
    total = kg + (7 if zwift else 9)  # bike, bottles and clothes
    force = total * 9.81 * ((0.004 if zwift else 0.005) + slope) / math.sqrt(1 + slope ** 2) + 0.5 * 1.225 * 0.32 * v * v
    return force * v * (ZWIFT_FACTOR if zwift else 1 / 0.975)


def climb_time(km: float, metres: float, ftp: float, kg: float, zwift: bool = False) -> float:
    """How long the same stretch takes with this FTP, pacing it evenly."""
    lo, hi = km * 1000 / 25, km * 1000 / 0.3
    for _ in range(50):
        mid = math.sqrt(lo * hi)
        if climb_watts(km, metres, mid, kg, zwift) > ftp * share_of_ftp(mid):
            lo = mid
        else:
            hi = mid
    return hi


# --- what you can do now -------------------------------------------------------------
class Now:
    """Your current form, read from the library."""

    def __init__(self, data: dict, goals: list[dict]):
        self.d, self.today = data, date.fromisoformat(data["today"])
        self.acts, numbers, remote = data["activities"], data["numbers"], data.get("intervals_numbers") or data["numbers"]

        def override(k):
            return numbers.get(k) if numbers.get(k) != remote.get(k) else None

        last = next((a["ftp"] for a in reversed(self.of("ride")) if a.get("ftp") and a.get("ftp_known")), None)
        self.ftp = override("indoor_ftp_w") or override("ftp_w") or last or numbers.get("indoor_ftp_w") or numbers.get("ftp_w")
        self.kg = self.average("weights") or numbers.get("weight_kg")
        self.score = numbers.get("zwift_score")
        self.resting_hr = numbers.get("resting_hr_bpm")
        self.target_kg = next((g["target_kg"] for g in goals if g.get("type") == "body_weight" and g.get("target_kg")), None)
        if self.kg and self.target_kg and abs(self.kg - self.target_kg) < 0.05:
            self.target_kg = None

    def average(self, key: str) -> float | None:
        """Average of the 7 days up to the latest value."""
        rows = self.d.get(key) or {}
        if not rows:
            return None
        first = (date.fromisoformat(max(rows)) - timedelta(days=7)).isoformat()
        v = [x for k, x in rows.items() if k > first]
        return round(sum(v) / len(v), 1)

    def of(self, sport: str | None = None, days: int | None = None, indoor: bool | None = None) -> list[dict]:
        first = (self.today - timedelta(days=days)).isoformat() if days else ""
        return [a for a in self.acts if (sport is None or a["sport"] == sport) and a["start"][:10] > first
                and (indoor is None or bool(a.get("indoor")) == indoor)]

    def best_watts(self, seconds: int, days: int = 90) -> int | None:
        i = self.d["durations"].index(seconds)
        return max((a["best"][i] for a in self.of("ride", days) if a.get("best")), default=0) or None

    def predict(self, sport: str, km: float) -> tuple[float, str] | None:
        """Time over a distance from your best recent effort (Riegel's formula), and where it comes from."""
        out = []
        for a in self.of(sport, 180):
            efforts = [(int(m) / 1000, s) for m, s in (a.get("run_best") or {}).items() if int(m) >= 1000]
            if a["km"] and a["seconds"] and a["km"] >= (1 if sport == "run" else 0.1):
                efforts.append((a["km"], a["seconds"]))
            out += [(s * (km / d) ** 1.06, d, s, a["start"][:10]) for d, s in efforts]
        if not out:
            return None
        # a fast kilometre says little about a 10K: use efforts of at least 40% of the distance, or else your longest
        far = min(0.4 * km, max(o[1] for o in out) * 0.9)
        t, d, s, on = min(o for o in out if o[1] >= far)
        dist = f"{_n(d * 1000)} m" if sport == "swim" else f"{_n(d, 1)} km"
        return t, f"From {dist} in {clock(s)} on {day(on)}"

    def longest(self, sport: str, days: int, key: str = "km") -> float:
        return max((a.get(key) or 0 for a in self.of(sport, days)), default=0)


def day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b}"


ESTIMATED = {"zwift_climb", "ride_climb", "ride_speed", "ride_event", "ride_tour", "run_time", "run_pace", "run_event",
             "swim_time", "swim_pace", "swim_event", "tri_finish", "tri_time", "tri_steps"}


# --- what a goal takes ------------------------------------------------------------------
def evaluate(goal: dict, data: dict, goals: list[dict]) -> dict:
    """What a goal takes, where you are now and how far along that is.

    needs: [label, value, note]; now: the same for today; progress: 0 to 1, or None when it can't be measured.
    estimate: at 1 you look ready for it, which isn't the same as having done it.
    """
    out = {"title": goal.get("title", ""), "needs": [], "now": [], "progress": None, "note": "", "missing": [],
           "estimate": goal.get("kind") in ESTIMATED}
    if not goal.get("kind"):
        return out
    out["missing"] = missing(goal)
    if not out["missing"]:
        _RULES[goal["kind"]](goal, Now(data, goals), out)
        if out["progress"] is not None:
            out["progress"] = round(max(0.0, min(1.0, out["progress"])), 3)
    return out


def _power(out: dict, me: Now, need, seconds: float | None = None) -> None:
    """Rows for a power goal. need(kg) gives the FTP it takes; seconds, when set, also shows the power itself."""
    if not me.kg:
        out["note"] = "Needs your weight."
        return
    for kg, when in [(me.kg, "now"), (me.target_kg, "at your target weight")]:
        if not kg:
            continue
        ftp = need(kg)
        label = f"At {_n(kg, 1)} kg, {'your weight now' if when == 'now' else 'your target weight'}"
        if seconds and abs(share_of_ftp(seconds) - 1) > 0.005:
            w = ftp * share_of_ftp(seconds)
            out["needs"].append([label, f"{_n(w)} W, {_n(w / kg, 2)} W/kg", f"Held for {_length(seconds)}. That takes an FTP of about {_n(ftp)} W"])
        else:
            out["needs"].append([label, f"{_n(ftp)} W, {_n(ftp / kg, 2)} W/kg",
                                 f"Held for {_length(seconds)}, so about your FTP" if seconds else "FTP"])
    if me.ftp:
        out["now"].append(["FTP now", f"{_n(me.ftp)} W, {_n(me.ftp / me.kg, 2)} W/kg", ""])
        out["progress"] = me.ftp / need(me.kg)
        gap = need(me.kg) - me.ftp
        if gap > 0.5 and me.target_kg and me.target_kg < me.kg:
            then = need(me.target_kg) - me.ftp
            out["note"] = (f"{_n(gap)} W to go at your weight now. "
                           + (f"At {_n(me.target_kg, 1)} kg it's {_n(then)} W." if then > 0.5 else f"At {_n(me.target_kg, 1)} kg you're there."))
        elif gap > 0.5:
            out["note"] = f"{_n(gap)} W to go."
    else:
        out["note"] = "Needs your FTP."


def _length(seconds: float) -> str:
    m = round(seconds / 60)
    if m < 60:
        return f"{m} minutes" if m > 1 else f"{round(seconds)} seconds"
    return ("an hour" if m == 60 else f"{m // 60}h{m % 60:02d}")


def _climb(g, me, out, km, metres, zwift):
    T = g["time_s"]
    _power(out, me, lambda kg: climb_watts(km, metres, T, kg, zwift) / share_of_ftp(T), T)
    if me.ftp and me.kg:
        out["now"].append(["Your time now", "about " + clock(climb_time(km, metres, me.ftp, me.kg, zwift)), "Estimated from your FTP and weight"])
        if me.target_kg:
            out["now"].append([f"At {_n(me.target_kg, 1)} kg", "about " + clock(climb_time(km, metres, me.ftp, me.target_kg, zwift)), "With the same FTP"])


def _zwift_climb(g, me, out):
    _, km, metres = ZWIFT_CLIMBS[g["climb"]]
    _climb(g, me, out, km, metres, True)


def _ride_climb(g, me, out):
    _climb(g, me, out, g["km"], g["metres"], False)


_ADD_SCORE = "Fill in your Racing Score under Settings, You. It's on zwift.com/racing/me."


def _score(me, out, target):
    out["needs"].append(["Racing Score", _n(target), f"{_n(target - me.score)} points to go" if (me.score or 0) < target and me.score is not None else ""])
    if me.score is not None:
        out["now"].append(["Racing Score now", _n(me.score), "Filled in by you under Settings, You"])
        out["progress"] = me.score / target
    best = [f"{w} W for {label}" for s, label in ((30, "30 s"), (300, "5 min"), (600, "10 min")) if (w := me.best_watts(s))]
    if best:
        out["now"].append(["Best power", best[0], ", ".join(best[1:]) + ". Last 90 days"])


def _category(g, me, out):
    wkg, watts, peak = CATEGORIES.get(g["category"], (0, 0, 0))
    if g["system"] == "wkg" and not wkg:
        out["note"] = "D is the lowest category by W/kg, so there's no limit to reach. By Racing Score it starts at 180."
        return
    if g["system"] == "score":
        _score(me, out, SCORES[g["category"]])
        if me.kg and wkg:
            need = max(wkg * me.kg, watts)
            out["needs"].append(["In races that still use W/kg", f"{_n(need)} W, {_n(need / me.kg, 2)} W/kg", f"FTP, at {_n(me.kg, 1)} kg"])
            if me.ftp:
                out["now"].append(["FTP now", f"{_n(me.ftp)} W, {_n(me.ftp / me.kg, 2)} W/kg", ""])
        out["note"] = (_ADD_SCORE if me.score is None else
                       "Good results against strong fields raise your score, and so does better short power. Some organisers use other limits.")
        return
    _power(out, me, lambda kg: max(wkg * kg, watts))
    out["needs"].append(["Zwift's limit", f"{_n(wkg, 2)} W/kg and {watts} W", f"Or {peak} W/kg of maximal aerobic power, roughly your best 5 minutes"])
    best = me.best_watts(300)
    if best and me.kg:
        out["now"].append(["Best 5 minutes", f"{best} W, {_n(best / me.kg, 2)} W/kg", "Last 90 days"])


def _racing_score(g, me, out):
    _score(me, out, g["score"])
    if me.score is None:
        out["note"] = _ADD_SCORE
        return
    in_now, then = (next((c for c, s in SCORES.items() if x >= s), "E") for x in (me.score, g["score"]))
    out["note"] = f"In standard races that's category {in_now} now" + (f", and {then} at {_n(g['score'])}." if then != in_now else ".")


# Zwift names its events "Race: ...", "TT: ..." and "TTT: ...", so warm-ups and group rides don't match
_RACE = re.compile(r"(?:^|- )(Race|TT|TTT): ")


def _races(g, me, out):
    days = PERIOD_DAYS[g["period"]]
    races = [a for a in me.of("ride") if _RACE.search(a.get("name") or "")]
    first = (me.today - timedelta(days=days)).isoformat()
    n = sum(a["start"][:10] > first for a in races)
    out["now"].append([f"Last {days} days", str(n), "Counted from your ride names: races, TTs and TTTs"])
    if races:
        out["now"].append(["Last race", day(races[-1]["start"][:10]), races[-1]["name"].removeprefix("Zwift - ")])
    out["progress"] = n / g["count"]


def _typed(target, now, unit):
    """Numbers Zwift doesn't share with other apps, so you type them in."""
    def rule(g, me, out):
        have, want = g[now], g[target]
        out["now"].append(["Now", _n(have), "Filled in by you: press Edit to update it"])
        if have < want:
            out["needs"].append(["To go", f"{_n(want - have)} {unit}", ""])
        out["progress"] = have / want
        out["note"] = "Find it on zwift.com/racing/me."
    return rule


def _speed(g, me, out):
    T = g["km"] / g["kmh"] * 3600
    _power(out, me, lambda kg: climb_watts(g["km"], 0, T, kg) / share_of_ftp(T), T)
    if me.ftp and me.kg:
        t = climb_time(g["km"], 0, me.ftp, me.kg)
        out["now"].append(["Your speed now", f"about {_n(g['km'] / t * 3600, 1)} km/h", "Alone, flat and without wind"])


def _ftp(g, me, out):
    _power(out, me, lambda kg: g["value"] * kg if g["unit"] == "wkg" else g["value"])


def _best_power(g, me, out):
    s = int(g["seconds"])
    if not me.kg:
        out["note"] = "Needs your weight."
        return
    need = lambda kg: g["value"] * kg if g["unit"] == "wkg" else g["value"]
    out["needs"].append([f"For {POWER_TIMES[g['seconds']]}", f"{_n(need(me.kg))} W, {_n(need(me.kg) / me.kg, 2)} W/kg", f"At {_n(me.kg, 1)} kg"])
    if me.target_kg:
        out["needs"].append(["At your target weight", f"{_n(need(me.target_kg))} W, {_n(need(me.target_kg) / me.target_kg, 2)} W/kg", f"At {_n(me.target_kg, 1)} kg"])
    best = me.best_watts(s)
    if best:
        out["now"].append(["Your best", f"{best} W, {_n(best / me.kg, 2)} W/kg", "Last 90 days"])
        out["progress"] = best / need(me.kg)


def _amount(sport, key, unit, indoor=None, scale=1):
    """A total or a longest session: distance or climbing."""
    def rule(g, me, out):
        target = g["metres"] if unit == "m" else g["km"]
        if g.get("stroke", "free") != "free":
            out["note"] = "Your swims don't record the stroke, so this one can't be measured."
            return
        if g["period"] == "once":
            a = max(me.of(sport, 365, indoor), key=lambda a: a.get(key) or 0, default=None)
            have = (a.get(key) or 0) * scale if a else 0
            out["now"].append(["Your best in one go", f"{_n(have, 1 if unit == 'km' else 0)} {unit}", f"On {day(a['start'][:10])}, last 12 months" if a else ""])
            if sport == "swim" and a:
                out["note"] = "Rests at the wall count too, because your swims don't record them."
                out["estimate"] = True
        else:
            days = PERIOD_DAYS[g["period"]]
            have = sum(a.get(key) or 0 for a in me.of(sport, days, indoor)) * scale
            out["now"].append([f"Last {days} days", f"{_n(have, 1 if unit == 'km' else 0)} {unit}", ""])
            if g["period"] != "week":
                out["needs"].append(["Per week", f"{_n(target / days * 7, 1 if unit == 'km' else 0)} {unit}", "On average"])
        out["progress"] = have / target
    return rule


def _ready(out, me, sport, km, metres=0):
    long = me.longest(sport, 90)
    shares = [long / km]
    fmt = (lambda v: f"{_n(v * 1000)} m") if sport == "swim" else (lambda v: f"{_n(v, 1)} km")
    out["needs"].append(["Longest session first", fmt(km * READY), "About 70% of the distance is enough to finish"])
    out["now"].append(["Longest in 90 days", fmt(long), ""])
    if metres:
        up = me.longest(sport, 90, "climb")
        shares.append(up / metres)
        out["needs"].append(["Most climbing in one ride", f"{_n(metres * READY)} m", ""])
        out["now"].append(["Most climbing in 90 days", f"{_n(up)} m", ""])
    out["progress"] = min(shares) / READY


def _ride_event(g, me, out):
    _ready(out, me, "ride", g["km"], g["metres"])


def _tour(g, me, out):
    """Your best stretch of as many days in a row, against the holiday's total."""
    _ready(out, me, "ride", g["km"], g["metres"])
    days = int(g["days"])
    by_day: dict[str, float] = {}
    for a in me.of("ride", 90):
        by_day[a["start"][:10]] = by_day.get(a["start"][:10], 0) + (a["km"] or 0)
    best = max((sum(by_day.get((me.today - timedelta(days=e + i)).isoformat(), 0) for i in range(days)) for e in range(90)), default=0)
    whole = g["km"] * days
    out["needs"].append([f"In {days} days", f"{_n(whole)} km", "Practise with two or three longer days in a row"])
    out["now"].append([f"Your biggest {days} days", f"{_n(best)} km", "Last 90 days"])
    out["progress"] = min(out["progress"], best / whole / READY)


def _run(g, me, out):
    name, km = RUNS[g["distance"]]
    T = g["time_s"] if g["kind"] == "run_time" else g["pace_s"] * km
    out["needs"].append(["Pace", f"{clock(T / km)} per km", f"{clock(T)} over {_n(km, 1)} km"])
    if km > 5:
        out["needs"].append(["Same fitness over 5 km", clock(T * (5 / km) ** 1.06), f"{clock(T * (5 / km) ** 1.06 / 5)} per km"])
    now = me.predict("run", km)
    if now:
        out["now"].append(["Your time now", "about " + clock(now[0]), f"{clock(now[0] / km)} per km. {now[1]}"])
        out["progress"] = T / now[0]
    out["now"].append(["Longest run in 90 days", f"{_n(me.longest('run', 90), 1)} km", ""])


def _run_event(g, me, out):
    _ready(out, me, "run", RUNS[g["distance"]][1])


def _swim(g, me, out):
    m = SWIMS[g["distance"]][1]
    T = g["time_s"] if g["kind"] == "swim_time" else g["pace_s"] * m / 100
    out["needs"].append(["Pace", f"{clock(T / m * 100)} per 100 m", f"{clock(T)} over {_n(m)} m"])
    if g["stroke"] != "free":
        out["note"] = "Your swims don't record the stroke, so this one can't be measured."
        return
    now = me.predict("swim", m / 1000)
    if now:
        out["now"].append(["Your time now", "about " + clock(now[0]), f"{clock(now[0] / m * 100)} per 100 m. {now[1]}, rests included"])
        out["progress"] = T / now[0]
    else:
        out["note"] = "No swims in the last 6 months to compare with."


def _swim_event(g, me, out):
    _ready(out, me, "swim", SWIMS[g["distance"]][1] / 1000)


def _tri_legs(me, key):
    _, swim, ride, run, t, hours = TRIS[key]
    return [("swim", "Swim", swim), ("ride", "Bike", ride), ("run", "Run", run)], t * 60, hours


def _tri_ready(key, me, out):
    legs, _, hours = _tri_legs(me, key)
    shares = []
    for sport, label, km in legs:
        long = me.longest(sport, 90)
        fmt = (lambda v: f"{_n(v * 1000)} m") if sport == "swim" else (lambda v: f"{_n(v, 1)} km")
        shares.append(min(1, long / km / READY))
        out["needs"].append([label, fmt(km), f"Train up to at least {fmt(km * READY)} in one session"])
        out["now"].append([label, fmt(long), "Longest in 90 days"])
    out["needs"].append(["Training", f"{hours} hours a week", "What people usually do for this distance"])
    out["now"].append(["Training", f"{_n(sum(a['seconds'] for a in me.of(None, 56)) / 8 / 3600, 1)} hours a week", "Last 8 weeks"])
    out["progress"] = sum(shares) / 3
    if min(shares) < 1:
        out["note"] = f"Furthest from ready: the {['swim', 'bike', 'run'][shares.index(min(shares))]}."


def _tri_finish(g, me, out):
    _tri_ready(g["distance"], me, out)


def _tri_time(g, me, out):
    legs, change, _ = _tri_legs(me, g["distance"])
    now, guessed = [], []
    for sport, label, km in legs:
        if sport == "ride":
            t = climb_time(km, 0, me.ftp * 0.9, me.kg) if me.ftp and me.kg else None  # held back a little for the run
        else:
            p = me.predict(sport, km)
            t = p and p[0]
        if not t:
            guessed.append(label.lower())
        now.append(t or km * DEFAULT_PACE[sport])
    left = g["time_s"] - change
    if left <= 0:
        out["note"] = "That's less than the time the transitions take."
        return
    f = left / sum(now)
    show = {"swim": lambda km, t: f"{clock(t / km / 10)} per 100 m", "ride": lambda km, t: f"{_n(km / t * 3600, 1)} km/h",
            "run": lambda km, t: f"{clock(t / km)} per km"}
    for (sport, label, km), t in zip(legs, now):
        out["needs"].append([label, clock(t * f), show[sport](km, t * f)])
        out["now"].append([label, "about " + clock(t) if label.lower() not in guessed else "no recent sessions",
                           show[sport](km, t) if label.lower() not in guessed else f"Counted at {show[sport](km, t)}"])
        if sport == "swim" and "swim" not in guessed:
            out["now"][-1][2] += ", rests included"
    out["needs"].append(["Transitions", clock(change), ""])
    out["now"].append(["Total", "about " + clock(sum(now) + change), "Flat course, no wind"])
    out["progress"] = g["time_s"] / (sum(now) + change) if len(guessed) < 3 else None


def _tri_steps(g, me, out):
    order = list(TRIS)
    end, done = order.index(g["distance"]), order.index(g["done"]) if g["done"] != "none" else -1
    if done >= end:
        out["progress"], out["estimate"] = 1, False
        return
    step = order[done + 1]
    _tri_ready(step, me, out)
    out["progress"] = (done + 1 + out["progress"]) / (end + 1)
    out["note"] = f"Next step: {_a(TRIS[step][0])}. " + out["note"]


def _bricks(g, me, out):
    rides, n = me.of("ride", 30), 0
    for r in me.of("run", 30):
        n += any(-300 <= r["ts"] - (b["ts"] + b["seconds"]) <= 3600 for b in rides)
    out["needs"].append(["A brick", "a run within an hour of a ride", "Gets your legs used to running off the bike"])
    out["now"].append(["Last 30 days", str(n), ""])
    out["progress"] = n / g["count"]


def _weight(g, me, out):
    if not me.kg:
        out["note"] = "Needs your weight."
        return
    start, target = g.get("current_kg") or me.kg, g["target_kg"]
    out["now"].append(["Weight now", f"{_n(me.kg, 1)} kg", f"7-day average. You started at {_n(start, 1)} kg"])
    left = me.kg - target
    done = left <= 0 if start >= target else left >= 0
    out["progress"] = 1 if done else (start - me.kg) / (start - target) if start != target else 0
    if not done:
        weeks = math.ceil(abs(left) / 0.5)
        out["needs"].append(["To go", f"{_n(abs(left), 1)} kg", f"At least {weeks} weeks, at a healthy 0.5 kg a week or less"])
        if left > 0 and me.ftp:
            out["needs"].append(["What it brings", f"{_n(me.ftp / target, 2)} W/kg", f"With the same FTP. Now it's {_n(me.ftp / me.kg, 2)}"])


def _lower(key, value, unit, text):
    """Health values where lower is the goal."""
    def rule(g, me, out):
        now = value(me)
        if now is None:
            out["note"] = f"No {text} on Intervals.icu yet."
            return
        out["now"].append(["Now", f"{_n(now, 1)}{unit}", "7-day average" if key == "percent" else ""])
        if now > g[key]:
            out["needs"].append(["To go", f"{_n(now - g[key], 1)}{unit}", ""])
        out["progress"] = min(1, g[key] / now)
    return rule


def _weekly(value, unit):
    def rule(g, me, out):
        now = value(me)
        if now is None:
            out["note"] = "Nothing on Intervals.icu yet."
            return
        out["now"].append(["Your average", f"{_n(now, 1)}{unit}", "Last 4 weeks" if unit != " steps" else "Last 7 days with steps"])
        out["progress"] = now / g["count"]
    return rule


_RULES = {
    "zwift_climb": _zwift_climb, "zwift_category": _category, "ride_climb": _ride_climb, "ride_speed": _speed,
    "zwift_races": _races, "zwift_score": _racing_score,
    "zwift_podiums": _typed("count", "podiums_now", "podiums"),
    "zwift_distance": _amount("ride", "km", "km", True), "zwift_elevation": _amount("ride", "climb", "m", True),
    "ride_distance": _amount("ride", "km", "km"), "ride_elevation": _amount("ride", "climb", "m"),
    "ride_event": _ride_event, "ride_tour": _tour, "ride_ftp": _ftp, "ride_power": _best_power,
    "run_time": _run, "run_pace": _run, "run_event": _run_event, "run_distance": _amount("run", "km", "km"),
    "swim_time": _swim, "swim_pace": _swim, "swim_event": _swim_event, "swim_distance": _amount("swim", "km", "m", scale=1000),
    "tri_finish": _tri_finish, "tri_time": _tri_time, "tri_steps": _tri_steps, "tri_bricks": _bricks,
    "weight": _weight, "body_fat": _lower("percent", lambda me: me.average("body_fat"), "%", "body fat"),
    "resting_hr": _lower("bpm", lambda me: me.resting_hr, " bpm", "resting heart rate"),
    "steps": _weekly(lambda me: me.average("steps"), " steps"),
    "hours": _weekly(lambda me: sum(a["seconds"] for a in me.of(None, 28)) / 3600 / 4, " hours"),
    "sessions": _weekly(lambda me: len(me.of(None, 28)) / 4, " sessions"),
}
