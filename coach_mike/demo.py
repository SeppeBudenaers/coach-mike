"""Demo mode: made-up training data and a rule-based coach, so the app works without keys.

Nothing here talks to Intervals.icu or Claude.
"""

from __future__ import annotations

from datetime import date, timedelta

from .config import DAYS, Profile
from .intervals import TAG
from .rules import check_plan
from .workouts import Block, Step, WeekPlan, Workout

# A typical week for the made-up history: weekday -> (type, name, minutes, km, load)
PATTERN = {
    1: ("VirtualRide", "Zwift - Sweet spot 2x15", 60, 30, 68),
    2: ("Run", "Easy run", 35, 6, 32),
    3: ("Swim", "Pool - technique", 40, 1.6, 30),
    5: ("VirtualRide", "Zwift - Group ride", 110, 55, 105),
    6: ("Run", "Long easy run", 55, 9, 50),
}


class FakeIntervals:
    def __init__(self, profile: Profile, today: date | None = None):
        self.today = today or date.today()
        self.profile = profile
        self._events: list[dict] = []
        self._next_id = 1

    def athlete(self) -> dict:
        start_kg = next((g.current_kg for g in self.profile.goals if g.type == "body_weight" and g.current_kg), 78.0)
        return {"icu_weight": start_kg - 0.6, "height": 180, "height_units": "CM", "icu_resting_hr": 52,
                "sportSettings": [
                    {"types": ["Ride", "VirtualRide"], "ftp": 235, "indoor_ftp": 228, "lthr": 168, "max_hr": 189},
                    {"types": ["Run", "VirtualRun"], "lthr": 172, "max_hr": 192, "threshold_pace": 1000 / 330},
                    {"types": ["Swim"], "threshold_pace": 100 / 125}]}

    def activities(self, oldest: date, newest: date) -> list[dict]:
        out = []
        d = oldest
        while d <= newest:
            weeks_ago = (self.today - d).days // 7
            p = PATTERN.get(d.weekday())
            # skip a session now and then, and make one week in four easier
            if p and not (d.toordinal() % 9 == 0) and d < self.today:
                kind, name, mins, km, load = p
                scale = 0.6 if weeks_ago % 4 == 3 else 1.0
                out.append(self._act(d, kind, name, mins * scale, km * scale, load * scale))
            d += timedelta(days=1)
        # an unplanned race two days ago
        race = self.today - timedelta(days=2)
        if oldest <= race <= newest:
            out.append(self._act(race, "VirtualRide", "Zwift Racing League - Cat D", 42, 31, 64))
        return sorted(out, key=lambda a: a["start_date_local"], reverse=True)

    @staticmethod
    def _act(d, kind, name, mins, km, load):
        return {"start_date_local": f"{d.isoformat()}T18:30:00", "type": kind, "name": name,
                "moving_time": round(mins * 60), "distance": km * 1000, "icu_training_load": round(load)}

    def wellness(self, oldest: date, newest: date) -> list[dict]:
        """Fitness (42-day) and fatigue (7-day) averages of daily load, the way Intervals.icu works them out."""
        start_kg = next((g.current_kg for g in self.profile.goals if g.type == "body_weight" and g.current_kg), None)
        warm = oldest - timedelta(days=120)
        load: dict[str, float] = {}
        for a in self.activities(warm, newest):
            k = a["start_date_local"][:10]
            load[k] = load.get(k, 0) + a["icu_training_load"]
        ctl = atl = 20.0
        rows, week_ago = [], {}
        d = warm
        while d <= newest:
            x = load.get(d.isoformat(), 0)
            ctl += (x - ctl) / 42
            atl += (x - atl) / 7
            week_ago[d] = ctl
            if d >= oldest:
                n = (newest - d).days
                row = {"id": d.isoformat(), "ctl": round(ctl, 1), "atl": round(atl, 1),
                       "rampRate": round(ctl - week_ago.get(d - timedelta(days=7), ctl), 1)}
                if start_kg and n % 2 == 0:
                    row["weight"] = round(start_kg - 0.6 + n * 0.012, 1)
                rows.append(row)
            d += timedelta(days=1)
        return rows

    def events(self, oldest: date, newest: date, category: str | None = None) -> list[dict]:
        return [e for e in self._events if oldest.isoformat() <= e["start_date_local"][:10] <= newest.isoformat()
                and (not category or e["category"] in category.split(","))]

    def create_events(self, events: list[dict]) -> list[dict]:
        for e in events:
            self._events.append({**e, "id": self._next_id})
            self._next_id += 1
        return events

    def delete_event(self, event_id) -> None:
        self._events = [e for e in self._events if e["id"] != event_id]

    def delete_our_workouts(self, oldest: date, newest: date) -> int:
        mine = [e for e in self.events(oldest, newest, "WORKOUT") if str(e.get("external_id", "")).startswith(TAG)]
        self._events = [e for e in self._events if e not in mine]
        return len(mine)


def _s(m, lo, hi=None, label=None, cadence=None):
    return Step(minutes=m, low=lo, high=hi, label=label, cadence=cadence)


def _ride_quality(d: str, mins: int) -> Workout:
    rest = max(mins - 15 - 2 * 20 - 10, 0)
    blocks = [Block(steps=[_s(15, 55, 70, "Warmup")]),
              Block(repeat=2, steps=[_s(12, 88, 93, cadence="85-95rpm"), _s(8, 55)])]
    if rest:
        blocks.append(Block(steps=[_s(rest, 65, 75)]))
    blocks.append(Block(steps=[_s(10, 50, label="Cooldown")]))
    return Workout(date=d, sport="ride", name="Sweet spot 2x12", intensity="tempo", target="power", indoor=True,
                   goal_ids=_goals("ride"), purpose="Raises your FTP, the engine behind every category upgrade.",
                   blocks=blocks)


def _ride_long(d: str, mins: int, indoor: bool) -> Workout:
    return Workout(date=d, sport="ride", name=f"Endurance ride {mins // 60}h{mins % 60:02d}" if mins >= 60 else "Endurance ride",
                   intensity="endurance", target="power", indoor=indoor, goal_ids=_goals("ride"),
                   purpose="Long and steady: builds the base for sportives and burns fat without wrecking you.",
                   blocks=[Block(steps=[_s(10, 50, 60, "Warmup"), _s(mins - 20, 62, 72), _s(10, 50, label="Cooldown")])])


def _run(d: str, mins: int) -> Workout:
    return Workout(date=d, sport="run", name=f"Easy run {mins} min", intensity="endurance", target="hr", indoor=False,
                   goal_ids=_goals("run"), purpose="Easy aerobic running: the base under a faster 10K. Chatting pace.",
                   blocks=[Block(steps=[_s(5, 70, 78, "Walk-jog warmup"), _s(mins - 5, 78, 85)])])


def _swim(d: str, mins: int) -> Workout:
    main = max(mins - 15, 10)
    reps = max(main // 7, 1)
    return Workout(date=d, sport="swim", name="Technique and steady sets", intensity="technique", target="pace", indoor=True,
                   goal_ids=_goals("swim"), purpose="Smooth technique first; the distance comes back faster than you think.",
                   blocks=[Block(steps=[_s(10, 70, 80, "Easy, mix strokes")]),
                           Block(repeat=reps, steps=[_s(5, 82, 87), _s(2, 60, label="Rest")]),
                           Block(steps=[_s(5, 65, label="Easy")])])


_GOAL_IDS: dict[str, list[str]] = {}


def _goals(sport: str) -> list[str]:
    return _GOAL_IDS.get(sport, [])


class DemoCoach:
    """Builds a sensible week from your availability with fixed rules, no AI."""

    def __init__(self, profile: Profile):
        self.p = profile
        _GOAL_IDS.clear()
        for g in profile.goals:
            for sport in ("ride", "run", "swim"):
                if g.sport == sport or (g.sport == "triathlon") or (g.type == "body_weight"):
                    _GOAL_IDS.setdefault(sport, []).append(g.id)

    def plan(self, snap, start: date, days: int, feedback: list[str] | None = None, current=None) -> tuple[WeekPlan, list[str]]:
        # Shorten sessions step by step until the plan fits the safe load ramp (and the block week's target).
        target = (snap.block_week or {}).get("target_load")
        for factor in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4):
            plan = self._build(start, days, factor)
            errs = check_plan(plan, self.p, start, days, snap.recent_load)
            over = target and sum(w.load for w in plan.workouts) * 7 / days > target * 1.1
            if not errs and not over:
                break
        return plan, errs

    def block(self, snap, goal_id: str, start: date, n_weeks: int):
        from .blocks import check_block, rule_block

        b = rule_block(self.p, goal_id, start, n_weeks, snap.recent_load)
        return b, check_block(b, self.p, start, n_weeks, snap.recent_load)

    def _build(self, start: date, days: int, factor: float) -> WeekPlan:
        av = self.p.availability
        slots = [(start + timedelta(days=i)) for i in range(days)]
        slots = [(d, av.days[DAYS[d.weekday()]]) for d in slots if av.minutes_on(d.weekday()) >= 20]
        workouts: list[Workout] = []
        if slots:
            longest = max(slots, key=lambda s: s[1].minutes)
            rotation = [k for k in ("quality", "run", "swim", "ride", "run") if k in ("quality", "ride") and "ride" in self.p.sports or k in self.p.sports]
            i = 0
            for d, day in slots:
                iso, m = d.isoformat(), max(20, round(day.minutes * factor / 5) * 5)
                if (d, day) == longest and "ride" in self.p.sports:
                    workouts.append(_ride_long(iso, m, day.indoor_only))
                    continue
                kind = rotation[i % len(rotation)] if rotation else "ride"
                i += 1
                if day.indoor_only and kind in ("run", "swim") and "ride" in self.p.sports:
                    kind = "ride"
                if kind == "quality" and m >= 60:
                    workouts.append(_ride_quality(iso, min(m, 75)))
                elif kind in ("quality", "ride"):
                    workouts.append(_ride_long(iso, min(m, 75), day.indoor_only))
                elif kind == "run":
                    workouts.append(_run(iso, min(m, 50)))
                elif kind == "swim":
                    workouts.append(_swim(iso, min(m, 50)))
        return WeekPlan(summary="Plan built with fixed rules (no AI): a long ride, shorter rides, easy runs "
                                "and swims, fitted to your available days and a safe load increase.",
                        workouts=workouts)

    def today(self, snap) -> str:
        t = snap.today.isoformat()
        todays = [e for e in snap.calendar if e["date"] == t and e["category"] == "WORKOUT"]
        race = next((a for a in reversed(snap.activities) if "Rac" in (a["name"] or "")), None)
        msg = [f"Morning {self.p.athlete.name}! (Written by rules, not by Claude.)"]
        if race:
            msg.append(f"Saw your race {race['name']} on {race['date']}: {race['minutes']} min, load {race['load']}. Nice side quest.")
        if todays:
            msg.append(f"Today: {todays[0]['name']}. Keep the easy parts truly easy.")
        else:
            msg.append("Nothing on the calendar today. Plan your week and push it to see it here.")
        return " ".join(msg)
