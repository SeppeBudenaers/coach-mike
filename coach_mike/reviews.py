"""What there is to say about one session or one week, worked out in code.

The numbers in a review always come from here. Claude only writes the words around them, and without Claude
plain() and plain_week() write simpler ones.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import goals as goal_rules
from .goals import clock
from .library import DURATIONS

NAMES = {"ride": "ride", "run": "run", "swim": "swim", "strength": "strength session"}
RECORD_POWER = {60: "1 minute", 300: "5 minutes", 1200: "20 minutes", 3600: "1 hour"}
RECORD_RUNS = {"1000": "1 km", "5000": "5 km", "10000": "10 km", "21097": "half marathon", "42195": "marathon"}
PARTS = 10  # a session is described to Claude in this many equal parts


def hm(seconds: float) -> str:
    m = round(seconds / 60)
    return f"{m // 60}h{m % 60:02d}" if m >= 60 else f"{m} min"


def _before(data: dict, a: dict, days: int) -> list[dict]:
    """Sessions of the same sport in the days before this one."""
    return [b for b in data["activities"] if b["sport"] == a["sport"] and a["ts"] - days * 86400 <= b["ts"] < a["ts"]]


def intensity(a: dict, numbers: dict) -> float | None:
    """Effort as a share of threshold: from power on the bike, otherwise from heart rate."""
    if a["sport"] == "ride" and a.get("np") and a.get("ftp"):
        return round(a["np"] / a["ftp"], 2)
    lthr = numbers.get("run_lthr_bpm") if a["sport"] == "run" else None
    lthr = lthr or numbers.get("lthr_bpm")
    return round(a["hr"] / lthr, 2) if a.get("hr") and lthr and a["sport"] in ("ride", "run") else None


def effort(a: dict, numbers: dict) -> str | None:
    x = intensity(a, numbers)
    if x is None:
        return None
    by_power = a["sport"] == "ride" and a.get("np")
    easy, steady, hard = (0.76, 0.88, 1.0) if by_power else (0.85, 0.93, 1.0)
    return "easy" if x < easy else "steady" if x < steady else "hard" if x < hard else "very hard"


def records(data: dict, a: dict) -> list[str]:
    """Bests in this session. There must be enough earlier sessions for a best to mean something."""
    out = []
    old = [b for b in _before(data, a, 90) if b.get("best")]
    if a.get("best") and a["sport"] == "ride" and len(old) >= 3:
        for secs, label in RECORD_POWER.items():
            i = DURATIONS.index(secs)
            prev = max(b["best"][i] for b in old)
            if a["best"][i] > prev > 0:
                out.append(f"{label}: {a['best'][i]} W, was {prev} W (best in 90 days)")
    old = [b for b in _before(data, a, 180) if b.get("run_best")]
    if a.get("run_best") and len(old) >= 3:
        for metres, label in RECORD_RUNS.items():
            prev = min((b["run_best"][metres] for b in old if metres in b["run_best"]), default=None)
            now = a["run_best"].get(metres)
            if now and prev and now < prev:
                out.append(f"{label}: {clock(now)}, was {clock(prev)} (best in 6 months)")
    if a["km"]:
        prev = max((b["km"] or 0 for b in _before(data, a, 90)), default=0)
        if prev and a["km"] > prev * 1.02:
            out.append(f"Longest {NAMES.get(a['sport'], a['sport'])} in 90 days")
    return out


def parts(trace: dict, step: int) -> list[dict]:
    """The session in equal parts, so it's clear how it went from start to end."""
    n = max((len(v) for v in trace.values()), default=0)
    if n * step < 600:
        return []
    size, out = n / PARTS, []
    for i in range(PARTS):
        lo, hi = round(i * size), round((i + 1) * size)
        row = {"minutes": f"{round(lo * step / 60)}-{round(hi * step / 60)}"}
        for key in ("power", "hr", "cadence"):
            v = [x for x in (trace.get(key) or [])[lo:hi] if x is not None]
            if v:
                row[key] = round(sum(v) / len(v))
        d = [x for x in (trace.get("distance") or [])[lo:hi] if x is not None]
        if len(d) > 1 and d[-1] > d[0]:
            row["km_h"] = round((d[-1] - d[0]) / ((len(d) - 1) * step) * 3.6, 1)
        out.append(row)
    return out


def _form(data: dict, on: str | None = None) -> dict:
    days = data["days"]
    if not days["load"]:
        return {}
    i = len(days["load"]) - 1
    if on:
        i = max(0, min(i, (date.fromisoformat(on) - date.fromisoformat(days["start"])).days))
    fit, fat, ratio = days["fitness"][i], days["fatigue"][i], days["acwr"][i]
    out = {"fitness": round(fit), "fatigue": round(fat), "form": round(fit - fat), "acute_to_chronic": ratio}
    if ratio:  # said in words, because Claude can read the ratio the wrong way round
        out["last_7_days_compared_with_last_4_weeks"] = (
            "less training than usual" if ratio < 0.8 else "about as much as usual" if ratio <= 1.3 else
            "more than usual" if ratio <= 1.5 else "far more than usual, be careful")
    return out


def _totals(acts: list[dict]) -> dict:
    by_sport: dict[str, float] = {}
    for a in acts:
        by_sport[a["sport"]] = by_sport.get(a["sport"], 0) + a["seconds"]
    return {"sessions": len(acts), "time": hm(sum(a["seconds"] for a in acts)), "load": round(sum(a["load"] or 0 for a in acts)),
            "by_sport": {k: hm(v) for k, v in by_sport.items()}}


def _moved(data: dict, goals: list[dict], without: list[dict], sport: str | None = None) -> list[dict]:
    """Goals with their progress now, and before the given sessions."""
    gone = {a["ts"] for a in without}
    earlier = {**data, "activities": [a for a in data["activities"] if a["ts"] not in gone]}
    out = []
    for g in goals:
        if not g.get("kind") or sport and g.get("sport") not in (sport, "triathlon"):
            continue
        now, was = goal_rules.evaluate(g, data, goals), goal_rules.evaluate(g, earlier, goals)
        if now["progress"] is not None:
            out.append({"goal": now["title"], "progress": now["progress"], "before": was["progress"],
                        "estimate": now["estimate"], "note": now["note"]})
    return out


def facts(data: dict, a: dict, goals: list[dict], trace: dict | None = None, felt: str | None = None) -> dict:
    """Everything worth saying about one session."""
    numbers = data["numbers"]
    s = {"name": a.get("name") or NAMES.get(a["sport"], a["sport"]).capitalize(), "sport": a["sport"],
         "start": a["start"][:16].replace("T", " "), "indoor": bool(a.get("indoor")), "time": hm(a["seconds"]), "km": a["km"], "load": a.get("load"),
         "effort": effort(a, numbers), "share_of_threshold": intensity(a, numbers)}
    for key, label in (("climb", "climb_m"), ("hr", "avg_hr"), ("max_hr", "max_hr"), ("cadence", "cadence"), ("power", "avg_power"),
                       ("np", "normalized_power"), ("ftp", "ftp"), ("drift", "power_per_heartbeat_drop_percent")):
        if a.get(key):
            s[label] = round(a[key], 1)
    if a["km"] and a["seconds"]:
        if a["sport"] == "run":
            s["pace_per_km"] = clock(a["seconds"] / a["km"])
        elif a["sport"] == "swim":
            s["pace_per_100m"] = clock(a["seconds"] / a["km"] / 10)
        elif a["sport"] == "ride":
            s["km_h"] = round(a["km"] / a["seconds"] * 3600, 1)
    if a.get("zones"):
        s["minutes_in_power_zones_1_to_7"] = [round(z / 60) for z in a["zones"]]

    day = date.fromisoformat(a["start"][:10])
    monday = (day - timedelta(days=day.weekday())).isoformat()
    usual = _before(data, a, 28)
    out = {"session": s, "records": records(data, a),
           "week_so_far": _totals([b for b in data["activities"] if monday <= b["start"][:10] and b["ts"] <= a["ts"]]),
           "form": _form(data, a["start"][:10]), "goals": _moved(data, goals, [a], a["sport"])}
    if usual:
        out["usual_last_4_weeks"] = {"sessions": len(usual), "time": hm(sum(b["seconds"] for b in usual) / len(usual)),
                                     "km": round(sum(b["km"] or 0 for b in usual) / len(usual), 1),
                                     "load": round(sum(b["load"] or 0 for b in usual) / len(usual))}
    if trace:
        out["start_to_end"] = parts(trace.get("trace") or {}, trace.get("step", 5))
    if felt:
        out["athlete_says_it_felt"] = felt
    return out


def rows(f: dict) -> list[tuple[str, str]]:
    """The numbers to show above a review."""
    s, out = f["session"], []
    out.append(("Time", s["time"]))
    if s["km"]:
        out.append(("Distance", f"{s['km'] * 1000:,.0f} m" if s["sport"] == "swim" else f"{s['km']:.1f} km"))
    if s.get("pace_per_km"):
        out.append(("Pace", s["pace_per_km"] + " /km"))
    if s.get("pace_per_100m"):
        out.append(("Pace", s["pace_per_100m"] + " /100 m"))
    if s.get("normalized_power"):
        out.append(("Power", f"{s['normalized_power']} W normalized, {s['normalized_power'] / s['ftp']:.0%} of FTP"))
    if s.get("avg_hr"):
        out.append(("Heart rate", f"{s['avg_hr']:.0f} bpm"))
    if s["load"] is not None:
        out.append(("Load", f"{s['load']:.0f}"))
    return out


def advice(form: dict, hard: str | None = None) -> str:
    """One careful line about what comes next."""
    if (form.get("acute_to_chronic") or 0) > 1.5 or form.get("form", 0) < -30:
        return "You've piled up a lot lately, so keep the next day or two easy or take a rest day."
    if hard in ("hard", "very hard"):
        return "That was a hard one: make the next session an easy one."
    if form.get("form", 0) > 10:
        return "You're fresh, so there's room for a harder session soon."
    return "Your load looks balanced, so carry on as you are."


def _goal_line(g: dict) -> str:
    now, was = int(g["progress"] * 100), int((g["before"] or 0) * 100)
    if now >= 100:
        return f"{g['goal']}: {'you look ready' if g['estimate'] else 'reached'}! 🎉"
    return f"{g['goal']}: {now}%" + (f", up from {was}%" if g["before"] is not None and now > was else "")


def plain(f: dict) -> str:
    """A review without AI."""
    s, usual, out = f["session"], f.get("usual_last_4_weeks"), []
    kind = NAMES.get(s["sport"], s["sport"])
    first = f"{s['effort'].capitalize()} {kind} done" if s["effort"] else f"{kind.capitalize()} done"
    if usual and usual["load"] and s["load"]:
        ratio = s["load"] / usual["load"]
        first += (", a bigger one than you usually do" if ratio > 1.3 else ", lighter than usual" if ratio < 0.7 else ", about your usual size")
    out.append(first + ".")
    if f["records"]:
        out.append("**New bests** 💪\n" + "\n".join("- " + r for r in f["records"]))
    if (s.get("power_per_heartbeat_drop_percent") or 0) > 8:
        out.append(f"Your power per heartbeat dropped {s['power_per_heartbeat_drop_percent']}% in the second half: you tired, or got hot or thirsty.")
    w = f["week_so_far"]
    out.append(f"This week so far: {w['sessions']} session{'' if w['sessions'] == 1 else 's'}, {w['time']}, load {w['load']}.")
    moved = [g for g in f["goals"] if g["progress"] >= 1 > (g["before"] or 0) or g["before"] is not None and int(g["progress"] * 100) > int(g["before"] * 100)]
    if moved:
        out.append("**Goals**\n" + "\n".join("- " + _goal_line(g) for g in moved))
    out.append(advice(f["form"], s["effort"]))
    return "\n\n".join(out)


# --- the week ------------------------------------------------------------------
def week_facts(data: dict, goals: list[dict], monday: date) -> dict:
    def between(a: date, b: date) -> list[dict]:
        return [x for x in data["activities"] if a.isoformat() <= x["start"][:10] < b.isoformat()]

    acts = between(monday, monday + timedelta(days=7))
    return {"week": f"{monday.isoformat()} to {(monday + timedelta(days=6)).isoformat()}", "totals": _totals(acts),
            "average_of_4_weeks_before": {"load": round(sum(a["load"] or 0 for a in between(monday - timedelta(days=28), monday)) / 4),
                                          "sessions": round(len(between(monday - timedelta(days=28), monday)) / 4, 1)},
            "sessions": [{"day": a["start"][:10], "sport": a["sport"], "name": a.get("name"), "time": hm(a["seconds"]),
                          "km": a["km"], "load": a["load"], "effort": effort(a, data["numbers"])} for a in acts],
            "records": [f"{a.get('name') or a['sport']}: {r}" for a in acts for r in records(data, a)][:8],
            "form": _form(data, (monday + timedelta(days=6)).isoformat()), "goals": _moved(data, goals, acts)}


def plain_week(f: dict) -> str:
    t, before = f["totals"], f["average_of_4_weeks_before"]
    if not t["sessions"]:
        return "No training this week. It happens to everyone: pick one short session and start there."
    sports = ", ".join(f"{NAMES.get(k, k)} {v}" for k, v in t["by_sport"].items())
    out = [f"{t['sessions']} session{'' if t['sessions'] == 1 else 's'}, {t['time']} ({sports}), load {t['load']}."]
    if before["load"]:
        change = t["load"] / before["load"] - 1
        out[0] += (" About the same as your last 4 weeks." if abs(change) < 0.1 else
                   f" That's {abs(change):.0%} {'more' if change > 0 else 'less'} than your average of the 4 weeks before.")
    if f["records"]:
        out.append("**New bests** 💪\n" + "\n".join("- " + r for r in f["records"]))
    if f["goals"]:
        out.append("**Goals**\n" + "\n".join("- " + _goal_line(g) for g in f["goals"]))
    out.append(advice(f["form"]))
    return "\n\n".join(out)
