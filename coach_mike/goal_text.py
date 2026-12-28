"""Turns what someone types into a goal from the menus: "sub 50 10k by June" becomes a kind, a time and a date.

Two ways in: read() finds the common goals with plain rules (free, no AI), and draft() checks what Claude picked.
Both give a draft with only values that fit the menus. Whatever is missing or out of range is left empty,
so the athlete fills it in. Nothing here saves anything.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from . import goals as rules
from .goals import KINDS, RUNS, SWIMS, TRIS, ZWIFT_CLIMBS

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
SEASONS = ("spring", "summer", "autumn", "winter")
_MONTH = r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"


# --- one value -------------------------------------------------------------------
def _expected(goal: dict) -> tuple[float, float] | None:
    """The range a target time could sensibly fall in, to tell 3:30 (hours) from 3:30 (minutes)."""
    k = goal.get("kind")
    if k == "run_time":
        km = RUNS[goal.get("distance") or "5k"][1]
        return km * 150, km * 720
    if k == "swim_time":
        m = SWIMS[goal.get("distance") or "400"][1]
        return m * 0.45, m * 3.6
    if k in ("zwift_climb", "ride_climb"):
        metres = ZWIFT_CLIMBS[goal.get("climb") or "alpe"][2] if k == "zwift_climb" else goal.get("metres")
        return (metres * 1.6, metres * 14) if metres else None  # 2,250 to 260 metres up an hour
    if k == "tri_time":
        _, swim, ride, run, *_ = TRIS[goal.get("distance") or "sprint"]
        fast = swim * 1000 + ride * 80 + run * 170
        return fast, fast * 3.5
    return None


def read_time(text: str, goal: dict, field: dict) -> int | None:
    """A time as people write it: 59:30, 3:30:00, 3h30, 50 min or just 50."""
    t = str(text).strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d+):(\d\d):(\d\d)", t)
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    m = re.fullmatch(r"(\d+):(\d\d)", t)
    if m:
        options = [int(m[1]) * 60 + int(m[2]), int(m[1]) * 3600 + int(m[2]) * 60]
    else:
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:and\s*)?(?:(\d+(?:\.\d+)?)\s*(?:m|min|mins|minutes?|')?)?\s*(?:(\d+)\s*(?:s|sec|secs|seconds?|\"))?", t)
        if not m or not any(m.groups()):
            return None
        if m[1] or m[3] or not re.fullmatch(r"[\d.]+", t):
            return round(float(m[1] or 0) * 3600 + float(m[2] or 0) * 60 + int(m[3] or 0))
        n = float(t)
        options = [round(n * 60), round(n * 3600), round(n)]
    if not field.get("hours"):  # a pace is always minutes and seconds
        return options[0]
    lo, hi = _expected(goal) or (field["min"], field["max"])
    return next((x for x in options if lo <= x <= hi), next((x for x in options if field["min"] <= x <= field["max"]), options[0]))


def read_number(text: str, hi: float = float("inf")) -> float | None:
    """10,000 and 10.000 are ten thousand, unless that's more than hi: then the point is a decimal one."""
    t = str(text).strip()
    m = re.search(r"[1-9]\d{0,2}(?:[ ,.]\d{3})+(?!\d)", t)
    if m and float(re.sub(r"\D", "", m[0])) <= hi:
        return float(re.sub(r"\D", "", m[0]))
    m = re.search(r"\d+(?:[.,]\d+)?", t)
    return float(m[0].replace(",", ".")) if m else None


def set_value(goal: dict, field: dict, text) -> str | None:
    """Put one answer in the draft. Returns what's wrong with it, or None when it fits."""
    key = field["key"]
    if text in (None, ""):
        goal.pop(key, None)
        return None
    if field["type"] == "select":
        want = str(text).strip().lower()
        found = next((k for k, label in field["options"].items() if want in (k.lower(), str(label).lower())), None)
        if found is None:
            return f"{field['label']}: '{text}' isn't one of the choices"
        goal[key] = found
        return None
    v = read_time(text, goal, field) if field["type"] == "time" else read_number(text, 30 if goal.get("unit") == "wkg" else field["max"])
    if v is None:
        return f"{field['label']}: I can't read '{str(text)[:40]}'"
    if not field["min"] <= v <= field["max"]:
        show = rules.clock if field["type"] == "time" else rules._n
        return f"{field['label']}: pick something between {show(field['min'])} and {show(field['max'])}"
    goal[key] = int(v) if v == int(v) else v
    return None


# --- when --------------------------------------------------------------------------
def clean_when(value) -> str | None:
    """A date the dashboard understands: a day, a month, a season or a year."""
    v = str(value or "").strip().lower()
    if re.fullmatch(r"\d{4}-\d\d-\d\d", v):
        try:
            return date.fromisoformat(v).isoformat()
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{4})-(\d\d)", v)
    if m:
        return v if 1 <= int(m[2]) <= 12 else None
    m = re.fullmatch(r"(\d{4}) (spring|summer|autumn|winter)", v)
    return v if m or re.fullmatch(r"20\d\d", v) else None


def when_label(value: str | None) -> str:
    v = clean_when(value)
    if not v:
        return value or ""
    if len(v) == 10:
        d = date.fromisoformat(v)
        return f"{d.day} {d:%b} {d.year}"
    if re.fullmatch(r"\d{4}-\d\d", v):
        return f"{MONTHS[int(v[5:]) - 1].capitalize()} {v[:4]}"
    return " ".join(reversed(v.split())).capitalize()


def read_when(text: str, today: date | None = None) -> str | None:
    """'by June', 'on 12 May 2027', 'next summer', 'in 12 weeks'."""
    today, t = today or date.today(), text.lower()
    m = re.search(r"\b20\d\d-\d\d-\d\d\b", t)
    if m:
        return clean_when(m[0])
    if clean_when(t):
        return clean_when(t)
    m = re.search(r"\bin (\d+|a|one|two|three|four|six) (week|month)s?\b", t)
    if m:
        n = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "six": 6}.get(m[1]) or int(m[1])
        if n > 500:
            return None
        return (today + timedelta(days=n * (7 if m[2] == "week" else 30))).isoformat()
    year = re.search(r"\b(20\d\d)\b", t)
    m = re.search(_MONTH, t)
    if m and (m[1] != "may" or re.search(r"\b(by|in|before|on|until|end of|\d+(?:st|nd|rd|th)?)( of)? may\b|\bmay \d", t)):
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(m[1][:3]))
        d = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: of)? " + m[1], t) or re.search(m[1] + r" (\d{1,2})(?:st|nd|rd|th)?\b(?! ?(?:k|km|min))", t)
        y = int(year[1]) if year else today.year + (month < today.month)
        if d:
            try:
                out = date(y, month, int(d[1]))
            except ValueError:
                return f"{y}-{month:02d}"
            return (out if year or out >= today else date(y + 1, month, min(int(d[1]), 28))).isoformat()
        return f"{y}-{month:02d}"
    m = re.search(r"\b(spring|summer|autumn|fall|winter)\b", t)
    if m:
        season = m[1].replace("fall", "autumn")
        over = today.month > {"spring": 5, "summer": 8, "autumn": 11, "winter": 12}[season]
        return f"{int(year[1]) if year else today.year + over} {season}"
    if "this year" in t:
        return f"{today.year}-12-31"
    if "next year" in t:
        return str(today.year + 1)
    return year[1] if year else None


# --- a whole goal ----------------------------------------------------------------------
def draft(kind: str, answers: dict, when: str | None = None, priority: str = "B") -> tuple[dict, list[str]]:
    """A goal from raw answers, and what couldn't be used. The choices go first: they decide how a time is read."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind of goal '{kind}'")
    g, problems = {"kind": kind, "priority": priority if priority in ("A", "B", "C") else "B"}, []
    for f in sorted(KINDS[kind]["fields"], key=lambda f: {"select": 0, "number": 1, "time": 2}[f["type"]]):
        if answers.get(f["key"]) not in (None, ""):
            wrong = set_value(g, f, answers[f["key"]])
            if wrong:
                problems.append(wrong)
    if when:
        g["date"] = when
    return rules.tidy(g), problems


def catalogue_text() -> str:
    """The menus in a compact form for Claude."""
    out = []
    for kind, spec in KINDS.items():
        fields = []
        for f in spec["fields"]:
            if f["key"] == "climb":  # with the real figures, so Claude doesn't quote them from memory
                fields.append("climb = one of " + ", ".join(f"{k} ({name}, {km} km, {up} m up)" for k, (name, km, up) in ZWIFT_CLIMBS.items()))
            elif f["type"] == "select":
                fields.append(f"{f['key']} = one of " + ", ".join(k if str(v).lower() == k.lower() else f"{k} ({v})" for k, v in f["options"].items()))
            elif f["type"] == "time":
                fields.append(f"{f['key']} = {f['label'].lower()} as {'h:mm:ss' if f['hours'] else 'm:ss'}")
            else:
                fields.append(f"{f['key']} = {f['label'].lower()}" + (f" in {f['unit']}" if f["unit"] else " (number)") + f", {f['min']} to {f['max']}")
        out.append(f"- {kind} ({rules.GROUPS[spec['group']]}: {spec['label']}): " + "; ".join(fields))
    return "\n".join(out)


# --- plain rules -------------------------------------------------------------------------
_NUM = r"(\d+(?:[.,]\d+)?)"
_CLOCK = r"(\d+:\d\d(?::\d\d)?|\d+\s*h(?:ours?|rs?)?\s*\d+(?:\s*m(?:in(?:utes?)?)?)?|\d+(?:[.,]\d+)?\s*(?:hours?|hrs?|h|minutes?|mins?|min)\b(?:\s*(?:and\s*)?\d+\s*(?:minutes?|mins?|min|seconds?|secs?|sec)\b)?)"
_CLIMB_WORDS = {"alpe": r"alpe|alp du zwift", "ventop": r"ven-?\s?top", "epic": r"epic kom", "innsbruck": r"innsbruck", "keith": r"keith hill",
                "box": r"box hill", "leith": r"leith hill", "fox": r"fox hill", "volcano": r"volcano", "petit": r"petit kom", "hilly": r"hilly kom"}


def _took(t: str) -> str | None:
    """The target time in a sentence, still as text."""
    m = re.search(_CLOCK, t)
    if m:
        return m[1]
    m = re.search(r"(?:sub|under|below|less than|within|faster than)[\s-]*" + _NUM + r"\b(?!\s*(?:km|k\b|kg|w\b|%|m\b))", t)
    return m[1] if m else None


def _pace(t: str) -> str | None:
    m = re.search(r"(\d+:\d\d)\s*(?:min(?:utes)?)?\s*(?:/|per|a)\s*(?:km|kilomet|100)", t) or re.search(r"pace of (\d+:\d\d)", t)
    return m[1] if m else None


def _period(t: str) -> str | None:
    m = re.search(r"(?:\ba|\bper|\beach|\bevery|/)\s*(week|month|year)|(week|month|year)ly", t)
    return m and (m[1] or m[2])


def _run_distance(t: str) -> str | None:
    if re.search(r"\bhalf[\s-]?marathon|\bhalf\b|\b21(?:[.,]1)?\s?km?\b", t):
        return "half"
    if re.search(r"\bmarathon|\b42(?:[.,]2)?\s?km?\b", t):
        return "marathon"
    if re.search(r"\b10[\s-]?miles?\b", t):
        return "10mi"
    m = re.search(r"\b(5|10|15)\s?km?\b", t)
    return f"{m[1]}k" if m else None


def _metres(t: str) -> float | None:
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s?(km|k|metres?|meters?|m)\b(?!in)", t)
    if not m:
        return None
    n = read_number(m[1])
    return n * 1000 if m[2].startswith("k") else n


def read(text: str, weight_now: float | None = None, today: date | None = None) -> dict | None:
    """The goal in a message, or None when these rules don't recognise one."""
    t = " " + re.sub(r"\s+", " ", text.lower().replace("’", "'")) + " "
    t = t.replace("half an hour", "30 minutes").replace("an hour and a half", "90 minutes").replace("an hour", "1 hour")
    found = _find(t, weight_now)
    if not found:
        return None
    kind, answers = found
    return draft(kind, answers, read_when(text, today))[0]


def _find(t: str, weight_now: float | None) -> tuple[str, dict] | None:
    took, period = _took(t), _period(t)
    zwift = "zwift" in t
    swim = bool(re.search(r"\bsw[iua]m", t))
    ride = zwift or bool(re.search(r"\b(ride|riding|bike|biking|cycl|cycle|cycling)", t))
    run = bool(re.search(r"\b(run|running|jog|marathon|parkrun)", t))

    # health
    m = re.search(_NUM + r"\s*% ?(?:body ?)?fat|(?:body ?)?fat[^\d]{0,20}" + _NUM + r"\s*%", t)
    if m:
        return "body_fat", {"percent": m[1] or m[2]}
    if re.search(r"resting (?:heart|hr)", t):
        m = re.search(r"\b(\d\d)\b", t)
        return "resting_hr", {"bpm": m and m[1]}
    m = re.search(r"(\d[\d., ]*)\s?(k)? steps", t)
    if m:
        return "steps", {"count": str((read_number(m[1]) or 0) * (1000 if m[2] else 1))}

    # power
    if "ftp" in t or "w/kg" in t or "watts per kilo" in t:
        m = re.search(_NUM + r"\s*(?:w/kg|watts per kilo)", t)
        if m:
            return "ride_ftp", {"unit": "wkg", "value": m[1]}
        values = [m for m in re.findall(r"\b(\d{2,3})\b", t) if 80 <= int(m) <= 600]
        return "ride_ftp", {"unit": "w" if values else "wkg", "value": values[-1] if values else None}
    if re.search(r"racing score|zwift score|zrs", t):
        m = re.search(r"\b(\d{1,4})\b", t)
        return "zwift_score", {"score": m and m[1]}
    m = re.search(r"\bcat(?:egory)?[\s.]*([abcd])\b", t)
    if m:
        last = re.findall(r"(?:\bto |-> ?|cat(?:egory)?[\s.]*)([abcd])\b", t)[-1]  # "from cat C to B" is about B
        return "zwift_category", {"category": last.upper()}
    for climb, words in _CLIMB_WORDS.items():
        if re.search(rf"\b(?:{words})\b", t):
            return "zwift_climb", {"climb": climb, "time_s": took}
    m = re.search(r"\b(\d+) (?:zwift )?(race|podium)s?\b", t)
    if m:
        return ("zwift_podiums", {"count": m[1]}) if m[2] == "podium" else ("zwift_races", {"count": m[1], "period": period})

    # weight, after everything with W/kg
    m = re.search(r"\blose " + _NUM + r"\s*(?:kg|kilos?)", t)
    if m:
        return "weight", {"target_kg": str(round(weight_now - float(m[1].replace(",", ".")), 1)) if weight_now else None}
    m = re.findall(_NUM + r"\s*(?:kg|kilos?)\b", t)
    if m or re.search(r"\blose weight\b|\bweight loss\b", t):
        return "weight", {"target_kg": m[-1] if m else None}

    # triathlon
    tri = re.search(r"triathlon|\btri\b|iron ?man", t)
    if tri or re.search(r"\b70[.,]3\b", t):
        size = ("half" if re.search(r"70[.,]3|half", t) else "full" if re.search(r"iron ?man|\bfull\b", t) else
                "olympic" if "olympic" in t else "sprint" if "sprint" in t else None)
        rest = re.sub(r"70[.,]3", "", t)
        return ("tri_time", {"distance": size, "time_s": _took(rest)}) if _took(rest) else ("tri_finish", {"distance": size})

    km = re.search(r"\b(\d[\d.,]*)\s?(?:km|k|kilomet\w+)\b(?!\s*/?\s*h)", t)
    if re.search(r"sportive|gran ?fondo|cyclo", t):
        up = re.search(r"\b(\d[\d.,]*)\s?(?:m|metres|meters|hm)\b", t)
        return "ride_event", {"km": km and km[1], "metres": up and up[1]}

    # how much
    m = re.search(_NUM + r"\s*(?:hours?|h)\s*(?:of training\s*|training\s*)?(?:a|per|each|every|/)\s*week", t)
    if m:
        return "hours", {"count": m[1]}
    m = re.search(r"\b(\d+)\s*(?:x|times|sessions|workouts)\s*(?:a|per|each|every)\s*week", t)
    if m:
        return "sessions", {"count": m[1]}
    if re.search(r"climb|elevation|\bup\b", t) and (m := re.search(r"\b(\d[\d., ]*)\s?(?:m|metres?|meters?|hm)\b(?!in)", t)):
        return ("zwift_elevation" if zwift else "ride_elevation"), {"metres": m[1], "period": period or "once"}
    pace = _pace(t)
    if swim:
        metres = _metres(t)
        exact = str(int(metres)) if metres and str(int(metres)) in SWIMS else None
        if pace and exact:
            return "swim_pace", {"distance": exact, "pace_s": pace}
        if took and exact:
            return "swim_time", {"distance": exact, "time_s": took}
        return "swim_distance", {"metres": metres and str(int(metres)), "period": period or "once"}
    if period and km and (ride or run):
        return ("run_distance" if run and not zwift else "zwift_distance" if zwift else "ride_distance"), {"km": km[1], "period": period}
    speed = re.search(_NUM + r"\s*(?:km/h|kmh|kph)", t)
    if speed:
        return "ride_speed", {"kmh": speed[1], "km": km and km[1]}
    distance = _run_distance(t)
    if distance and not ride:
        if pace:
            return "run_pace", {"distance": distance, "pace_s": pace}
        if took or re.search(r"faster|\bpr\b|\bpb\b|personal best", t):
            return "run_time", {"distance": distance, "time_s": took}
        return "run_event", {"distance": distance}
    if ride and km:
        return ("zwift_distance" if zwift else "ride_distance"), {"km": km[1], "period": "once"}
    return None


_WANT = re.compile(r"\b(goals?|target|aim|i want to|i'd like to|i would like to|sub[\s-]?\d|my dream|train(?:ing)? for|signed up)\b", re.I)
_PAST = re.compile(r"\b(today|yesterday|just|was|did|done|ran|rode|swam|went|felt|this morning|last)\b|\?", re.I)


def wants_goal(text: str) -> bool:
    """Only for answers without AI: does this message set a goal, or just talk about training?"""
    if _WANT.search(text):
        return True
    return len(text) <= 80 and not _PAST.search(text) and read(text, 1) is not None


def new_id(goal: dict, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(goal.get("kind") or goal.get("title", "")).lower()).strip("-")[:30] or "goal"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out
