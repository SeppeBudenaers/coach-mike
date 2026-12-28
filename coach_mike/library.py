"""The activity library: every FIT file you have, parsed once and kept on this computer.

Files come from folders or zip exports you import, and from Intervals.icu. The same activity from two
places is stored once. Nothing here writes to Intervals.icu.

data/library/<id>.json   one activity: summary, best efforts and a 5-second trace
data/intervals.json      what Intervals.icu knows about your activities (names, FTP, load)
"""

from __future__ import annotations

import gzip
import io
import json
import math
import re
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitdecode

LIB = Path("data/library")
REMOTE = Path("data/intervals.json")
DURATIONS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 300, 420, 600, 900, 1200, 1800, 2400, 3000,
             3600, 5400, 7200]
ZONES = [0.55, 0.75, 0.90, 1.05, 1.20, 1.50]  # upper edges of power zones 1-6, as a share of FTP
RUN_DISTANCES = [400, 1000, 5000, 10000, 21097, 42195]  # metres
STEP = 5  # seconds per point in the stored trace
SAME = 120  # activities starting within this many seconds are the same one
SPORTS = {"cycling": "ride", "e_biking": "ride", "running": "run", "swimming": "swim", "training": "strength",
          "Ride": "ride", "VirtualRide": "ride", "GravelRide": "ride", "MountainBikeRide": "ride",
          "EBikeRide": "ride", "Run": "run", "VirtualRun": "run", "TrailRun": "run", "Swim": "swim",
          "OpenWaterSwim": "swim", "WeightTraining": "strength"}


# --- reading one FIT file ----------------------------------------------------
def _num(v):
    return v if isinstance(v, (int, float)) else None


def read_fit(data: bytes) -> tuple[list[tuple], dict]:
    """Records as (unix time, power, heart rate, cadence, distance, altitude, has GPS), and the session fields."""
    records, session = [], {}
    with fitdecode.FitReader(io.BytesIO(data), error_handling=fitdecode.ErrorHandling.IGNORE) as fit:
        for m in fit:
            if not isinstance(m, fitdecode.FitDataMessage):
                continue
            if m.name == "record":
                t = m.get_value("timestamp", fallback=None)
                if not isinstance(t, datetime):
                    continue
                alt = _num(m.get_value("enhanced_altitude", fallback=None))
                if alt is None:
                    alt = _num(m.get_value("altitude", fallback=None))
                records.append((int(t.timestamp()), _num(m.get_value("power", fallback=None)),
                                _num(m.get_value("heart_rate", fallback=None)),
                                _num(m.get_value("cadence", fallback=None)),
                                _num(m.get_value("distance", fallback=None)), alt,
                                bool(m.get_value("position_lat", fallback=None))))
            elif m.name == "session" and not session:
                session = {f.name: f.value for f in m.fields if f.value is not None}
    records.sort(key=lambda r: r[0])
    return records, session


def _mean(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _rolling(values: list[float], width: int) -> list[float]:
    total, out = sum(values[:width]), []
    for i in range(width - 1, len(values)):
        if i >= width:
            total += values[i] - values[i - width]
        out.append(total / width)
    return out


def best_efforts(power: list[float]) -> list[int]:
    """Best average power for every duration in DURATIONS (0 when the activity is shorter)."""
    cum = [0.0]
    for p in power:
        cum.append(cum[-1] + p)
    return [round(max(b - a for a, b in zip(cum, cum[d:])) / d) if len(power) >= d else 0 for d in DURATIONS]


def _title(filename: str) -> str | None:
    """The activity name in an Intervals.icu export, like 'i123_Morning_Ride.fit'; None for other file names."""
    m = re.fullmatch(r"i?\d+_(.+?)\.fit(\.gz)?", Path(filename).name, re.IGNORECASE)
    return m[1].replace("_", " ").strip() or None if m else None


def parse_activity(data: bytes, filename: str = "") -> dict | None:
    """One activity from the bytes of a FIT file, or None if there's nothing usable in it."""
    records, ses = read_fit(data)
    return summarize(records, ses, filename)


def summarize(records: list[tuple], ses: dict, filename: str = "") -> dict | None:
    """One activity from its records and session fields, as read_fit returns them."""
    start = records[0][0] if records else None
    if start is None:
        t = ses.get("start_time")
        if not isinstance(t, datetime):
            return None
        start = int(t.timestamp())

    # one value per second; gaps of a few seconds keep the last power, longer ones are stops
    n = records[-1][0] - start + 1 if records else 0
    if n > 48 * 3600:
        return None
    power, hr, cad, alt = ([None] * n for _ in range(4))
    for t, p, h, c, _, a, _ in records:
        i = t - start
        power[i], hr[i], cad[i], alt[i] = p, h or None, c, a
    has_power = sum(v is not None for v in power) > 100
    filled, last, gap = [], 0, 99
    for v in power:
        if v is None:
            gap += 1
            filled.append(last if gap <= 3 else 0)
        else:
            last, gap = v, 0
            filled.append(v)

    # hand-logged activities have no records, only a duration and an average speed
    moving = ses.get("total_timer_time") or len(records) or ses.get("total_elapsed_time") or 0
    dist = max((r[4] for r in records if r[4]), default=None) or ses.get("total_distance") or 0
    if not dist and not records:
        dist = (ses.get("enhanced_avg_speed") or ses.get("avg_speed") or 0) * moving
    sport = SPORTS.get(str(ses.get("sport")), str(ses.get("sport") or "other"))
    gps = sum(r[6] for r in records) > 10
    a = {
        "start": datetime.fromtimestamp(start).isoformat(timespec="seconds"),  # local time
        "ts": start,
        "sport": sport,
        "name": _title(filename),
        "indoor": str(ses.get("sub_sport")) in ("virtual_activity", "indoor_cycling") or (has_power and not gps),
        "seconds": round(moving),
        "km": round(dist / 1000, 2),
        "climb": round(ses.get("total_ascent") or 0),
        "hr": round(_mean(hr)) if _mean(hr) else None,
        "max_hr": max((v for v in hr if v), default=None),
        "cadence": round(_mean(v for v in cad if v)) if any(cad) else None,
    }
    if not records:
        a["by_hand"] = True
    if ses.get("training_stress_score") and not has_power:
        a["file_load"] = round(ses["training_stress_score"])
    if has_power:
        recorded = [filled[i] for i in range(n) if power[i] is not None]
        smooth = _rolling(filled, 30) if len(filled) > 30 else filled
        a.update(
            power=round(sum(filled) / max(1, len(records))),
            np=round(_mean([v ** 4 for v in smooth]) ** 0.25),
            max_power=round(max(recorded)),
            kj=round(sum(filled) / 1000),
            best=best_efforts(filled),
            watts=_histogram(recorded),
        )
        if sport == "ride" and any(hr):
            a["hr_at"] = _heart_rate_by_power(filled, hr)
            a["drift"] = _drift(filled, hr)
    if sport == "run":
        a["run_best"] = _fastest(records)
        km = a["run_best"].get("1000")
        if km and a["km"] and a["seconds"] / a["km"] < km:  # average faster than the best km: the timer is wrong
            a["seconds"] = n
    a["trace"] = {}
    every = lambda xs, digits=0: [None if (m := _mean(xs[i:i + STEP])) is None else round(m, digits) or 0
                                  for i in range(0, n, STEP)]
    a["trace"] = {"distance": every([r[4] for r in _per_second(records, start, n)]), "power": every(filled) if has_power else [], "hr": every(hr) if any(hr) else [],
                  "cadence": every(cad) if any(cad) else [],
                  "altitude": every(alt, 1) if any(v is not None for v in alt) else []}
    return a


def _per_second(records: list[tuple], start: int, n: int) -> list[tuple]:
    out = [(None,) * 7] * n
    for r in records:
        out[r[0] - start] = r
    return out


def _fastest(records: list[tuple]) -> dict[str, int]:
    """Fastest time in seconds for each running distance covered within the activity."""
    points = [(r[0], r[4]) for r in records if r[4] is not None]
    out = {}
    for d in RUN_DISTANCES:
        best, i = None, 0
        for t, x in points:
            while i + 1 < len(points) and x - points[i + 1][1] >= d:
                i += 1
            if x - points[i][1] >= d:
                took = t - points[i][0]
                best = took if best is None else min(best, took)
        if best and d / best < 7.5:  # faster than about 2:13/km means a GPS jump
            out[str(d)] = best
    return out


def _histogram(power: list[float]) -> dict[str, int]:
    """Seconds spent in each 10 W step, so power zones can be worked out for any FTP later."""
    out: dict[str, int] = {}
    for p in power:
        k = str(int(p // 10 * 10))
        out[k] = out.get(k, 0) + 1
    return out


def _heart_rate_by_power(power: list[float], hr: list) -> dict[str, list[int]]:
    """Average heart rate per 25 W band of 3-minute power, after the warm-up: {band: [bpm, seconds]}."""
    out: dict[int, list[int]] = {}
    if len(power) <= 600:
        return {}
    for i, p in enumerate(_rolling(power, 180), start=179):
        if i >= 400 and hr[i] and p >= 75:
            band = out.setdefault(int(p // 25 * 25), [0, 0])
            band[0] += hr[i]
            band[1] += 1
    return {str(k): [round(s / c), c] for k, (s, c) in sorted(out.items()) if c >= 60}


def _drift(power: list[float], hr: list) -> float | None:
    """How much power per heartbeat falls from the first half to the second (%), skipping the warm-up."""
    pairs = [(p, h) for p, h in zip(power[600:], hr[600:]) if h and p > 40]
    if len(pairs) < 30 * 60:
        return None
    half = len(pairs) // 2
    first, second = (sum(p for p, _ in x) / sum(h for _, h in x) for x in (pairs[:half], pairs[half:]))
    return round((first - second) / first * 100, 1)


# --- storing and importing ---------------------------------------------------
def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def stored() -> list[dict]:
    """Every activity in the library, oldest first."""
    out = [a for f in LIB.glob("*.json") if (a := _read(f, None))]
    return sorted(out, key=lambda a: a["ts"])


def add(activity: dict, known: list[int]) -> bool:
    """Store an activity unless one starting at about the same time is already there."""
    if any(abs(activity["ts"] - t) < SAME for t in known):
        return False
    activity["id"] = str(activity["ts"])
    _write(LIB / f"{activity['id']}.json", activity)
    known.append(activity["ts"])
    return True


def _fit_files(path: Path):
    """(name, bytes) for every FIT file in a file, folder or zip."""
    if path.is_dir():
        for p in sorted(path.iterdir()):
            if p.is_file() and p.name.lower().endswith((".fit", ".fit.gz", ".zip")):
                yield from _fit_files(p)
        return
    name = path.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if i.filename.lower().endswith((".fit", ".fit.gz")) and i.file_size < 50_000_000:
                    data = z.read(i)
                    yield i.filename, gzip.decompress(data) if i.filename.lower().endswith(".gz") else data
    elif name.endswith(".fit.gz"):
        yield path.name, gzip.decompress(path.read_bytes())
    elif name.endswith(".fit"):
        yield path.name, path.read_bytes()


def _parse_safe(item: tuple[str, bytes]) -> tuple[str, dict | None]:
    try:
        return item[0], parse_activity(item[1], item[0])
    except Exception:  # a damaged file shouldn't stop the import
        return item[0], None


def import_paths(paths: list[str], workers: int | None = None) -> dict:
    """Read FIT files from files, folders or zips into the library."""
    files = []
    for raw in paths:
        p = Path(raw.strip().strip('"')).expanduser()
        if not p.exists():
            raise ValueError(f"{p} doesn't exist.")
        files += list(_fit_files(p))
    if len(files) > 8 and workers != 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            parsed = list(pool.map(_parse_safe, files, chunksize=4))
    else:
        parsed = [_parse_safe(f) for f in files]
    known = [a["ts"] for a in stored()]
    new = duplicate = 0
    failed = []
    for name, a in parsed:
        if a is None:
            failed.append(name)
        elif add(a, known):
            new += 1
        else:
            duplicate += 1
    return {"files": len(files), "new": new, "duplicate": duplicate, "failed": failed}


def _timestamp(a: dict) -> int | None:
    """Start of an Intervals.icu activity as a unix time."""
    try:
        if a.get("start_date"):
            return int(datetime.fromisoformat(a["start_date"].replace("Z", "+00:00")).timestamp())
        return int(datetime.fromisoformat(a["start_date_local"]).timestamp())
    except (KeyError, ValueError, TypeError):
        return None


REMOTE_FIELDS = ("id", "start_date", "start_date_local", "type", "name", "moving_time", "distance",
                 "total_elevation_gain", "icu_training_load", "icu_ftp", "icu_rolling_ftp", "average_heartrate")


def sync(ic, today: date | None = None, limit: int = 1000) -> dict:
    """Fetch new activities (and their files) from Intervals.icu. Read-only there."""
    today = today or date.today()
    remote = ic.activities(date(2000, 1, 1), today + timedelta(days=1))
    athlete = ic.athlete()
    wellness = ic.wellness(today - timedelta(days=800), today)
    old = _read(REMOTE, {})
    skipped = set(old.get("unreadable", []))
    known = [a["ts"] for a in stored()]
    new = 0
    for a in remote:
        t = _timestamp(a)
        aid = str(a.get("id") or "")
        if t is None or not aid or aid in skipped or not a.get("moving_time") or new >= limit:
            continue
        if any(abs(t - k) < SAME for k in known):
            continue
        data = ic.activity_file(aid)
        parsed = _parse_safe((aid, data))[1] if data else None
        if parsed is None:  # not a FIT file: the summary from Intervals.icu is used instead
            skipped.add(aid)
        elif add(parsed, known):
            new += 1
    from .intervals import athlete_metrics

    _write(REMOTE, {
        "synced_at": datetime.now().isoformat(timespec="seconds"),
        "numbers": athlete_metrics(athlete),
        "weights": {w["id"]: round(w["weight"], 1) for w in wellness if w.get("weight")},
        "body_fat": {w["id"]: round(w["bodyFat"], 1) for w in wellness if w.get("bodyFat")},
        "steps": {w["id"]: w["steps"] for w in wellness if w.get("steps") and w["id"] < today.isoformat()},
        "activities": [{k: a[k] for k in REMOTE_FIELDS if a.get(k) is not None} for a in remote],
        "unreadable": sorted(skipped),
    })
    return {"new": new, "remote": len(remote)}


# --- putting it together for the app -----------------------------------------
def _merge(activities: list[dict], remote: list[dict]) -> list[dict]:
    """Add Intervals.icu's name, load and FTP, and keep activities it has that there's no file for."""
    left = [(t, r) for r in remote if (t := _timestamp(r)) is not None]
    out = []
    for a in activities:
        match = next((i for i, (t, _) in enumerate(left) if abs(t - a["ts"]) < SAME), None)
        if match is not None:
            r = left.pop(match)[1]
            a = {**a, "name": r.get("name") or a["name"], "load": r.get("icu_training_load"),
                 "ftp": r.get("icu_ftp"), "eftp": r.get("icu_rolling_ftp"),
                 "climb": a["climb"] or round(r.get("total_elevation_gain") or 0)}
        out.append(a)
    for t, r in left:
        if not r.get("moving_time"):
            continue
        out.append({"id": f"iv-{r['id']}", "ts": t, "start": str(r.get("start_date_local", ""))[:19],
                    "sport": SPORTS.get(r.get("type"), str(r.get("type") or "other").lower()), "name": r.get("name"),
                    "indoor": str(r.get("type", "")).startswith("Virtual"), "seconds": r["moving_time"],
                    "km": round((r.get("distance") or 0) / 1000, 2), "climb": round(r.get("total_elevation_gain") or 0),
                    "hr": r.get("average_heartrate"), "load": r.get("icu_training_load"), "ftp": r.get("icu_ftp"),
                    "eftp": r.get("icu_rolling_ftp")})
    return sorted(out, key=lambda a: a["ts"])


def _add_load_and_zones(activities: list[dict], lthr: int | None) -> None:
    """Fill in FTP, training load and time in zones. Intervals.icu's numbers win when it has them."""
    first_known = next((a["ftp"] for a in activities if a.get("ftp")), None)
    recent: list[tuple[int, int]] = []  # (ts, best 20 min) of the last 90 days
    set_ftp = None
    twenty = DURATIONS.index(1200)
    efforts = [(a["ts"], a["best"][twenty]) for a in activities if a["sport"] == "ride" and a.get("best")]
    efforts = [(t, p) for t, p in efforts if p]
    for a in activities:
        if a["sport"] == "ride" and a.get("best") and a["best"][twenty]:
            recent.append((a["ts"], a["best"][twenty]))
        recent = [(t, p) for t, p in recent if a["ts"] - t <= 90 * 86400]
        estimate = round(0.95 * max((p for _, p in recent), default=0)) or None
        a["estimate"] = estimate
        if a.get("ftp"):
            set_ftp = a["ftp"]
        ftp = a.get("ftp") or set_ftp
        a["ftp_known"] = bool(ftp)
        if not ftp:  # before the first FTP on record: estimate it from your best 20 minutes around that time
            near = [p for t, p in efforts if abs(t - a["ts"]) <= 45 * 86400]
            guess = round(0.95 * max(near)) if near else (first_known or 200)
            ftp = min(guess, first_known) if first_known else guess
            ftp = max(100, ftp)
        a["ftp"] = ftp
        hours = a["seconds"] / 3600
        if a.get("load") is None:
            if a.get("np") and a["sport"] == "ride":
                a["load"] = round(hours * (a["np"] / ftp) ** 2 * 100)
            elif a.get("file_load"):
                a["load"] = a["file_load"]
            elif a.get("hr") and lthr:
                a["load"] = round(hours * min(1.15, a["hr"] / lthr) ** 2 * 100)
            else:
                if a.get("by_hand") and a["sport"] == "ride" and a["km"]:
                    hours = min(hours, a["km"] / 18)  # a typed-in hour for a short commute isn't an hour of riding
                a["load"] = round(hours * 35)
        zones = [0] * (len(ZONES) + 1)
        for watts, secs in (a.pop("watts", None) or {}).items():
            share = (int(watts) + 5) / ftp
            zones[sum(share >= z for z in ZONES)] += secs
        a["zones"] = zones if a["sport"] == "ride" and any(zones) else None


def _daily(activities: list[dict], today: date) -> dict:
    """Load per day with fitness (42-day), fatigue (7-day) and the acute:chronic ratio."""
    if not activities:
        return {"start": today.isoformat(), "load": [], "fitness": [], "fatigue": [], "acwr": []}
    start = date.fromisoformat(activities[0]["start"][:10])
    load = [0] * ((today - start).days + 1)
    for a in activities:
        i = (date.fromisoformat(a["start"][:10]) - start).days
        if 0 <= i < len(load):
            load[i] += a["load"]
    kf, ka = 1 - math.exp(-1 / 42), 1 - math.exp(-1 / 7)
    fit = fat = 0.0
    fitness, fatigue, acwr = [], [], []
    for i, x in enumerate(load):
        fit += (x - fit) * kf
        fat += (x - fat) * ka
        fitness.append(round(fit, 1))
        fatigue.append(round(fat, 1))
        month = sum(load[max(0, i - 27):i + 1]) / 28
        acwr.append(round(sum(load[i - 6:i + 1]) / 7 / month, 2) if i >= 27 and month else None)
    return {"start": start.isoformat(), "load": load, "fitness": fitness, "fatigue": fatigue, "acwr": acwr}


def empty() -> bool:
    """True until you import a file or sync with Intervals.icu."""
    return not REMOTE.exists() and next(LIB.glob("*.json"), None) is None


def dataset(numbers: dict | None = None, today: date | None = None, demo: bool = False) -> dict:
    """Everything the visualizer shows, except the second-by-second traces. demo: the made-up year instead of yours."""
    from . import demo_library
    today = today or date.today()
    remote = demo_library.remote(today) if demo else _read(REMOTE, {})
    numbers = {**remote.get("numbers", {}), **{k: v for k, v in (numbers or {}).items() if v not in (None, "")}}
    activities = demo_library.activities(today) if demo else stored()
    for a in activities:
        a.pop("trace", None)
    activities = _merge(activities, remote.get("activities", []))
    _add_load_and_zones(activities, numbers.get("lthr_bpm"))
    return {"today": today.isoformat(), "durations": DURATIONS, "activities": activities,
            "days": _daily(activities, today), "numbers": numbers, "weights": remote.get("weights", {}),
            "body_fat": remote.get("body_fat", {}), "steps": remote.get("steps", {}),
            "synced_at": remote.get("synced_at")}


def remote_numbers() -> dict:
    """Weight, FTP, heart rates and paces as Intervals.icu has them, without your own overrides."""
    return _read(REMOTE, {}).get("numbers", {})


def activity(aid: str) -> dict:
    """One activity with its trace."""
    if not aid.isdigit() or not (LIB / f"{aid}.json").is_file():
        raise ValueError("There's no file for that activity, only its summary.")
    a = _read(LIB / f"{aid}.json", {})
    a.pop("watts", None)
    a["step"] = STEP
    return a
