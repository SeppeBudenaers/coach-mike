"""Gathers data from Intervals.icu and asks Claude for plans and daily messages."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import anthropic

from . import prompts
from .config import Profile
from .intervals import IntervalsClient, athlete_metrics, is_ours, summarize_activity
from .rules import check_plan, load_cap, recent_weekly_load
from .workouts import WeekPlan

# Models that accept the server-side refusal fallback.
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
METRIC_KEYS = ("weight_kg", "height_cm", "ftp_w", "indoor_ftp_w", "lthr_bpm", "max_hr_bpm", "resting_hr_bpm",
               "run_threshold_pace", "swim_threshold_pace")


class CoachError(RuntimeError):
    pass


@dataclass
class Snapshot:
    """Everything the coach knows about the athlete right now."""

    today: date
    activities: list[dict]
    wellness: dict
    calendar: list[dict] = field(default_factory=list)
    recent_load: float = 0
    numbers: dict = field(default_factory=dict)  # FTP, thresholds, weight... (Intervals.icu, then your overrides)

    def as_dict(self) -> dict:
        return {
            "today": f"{self.today.isoformat()} ({self.today.strftime('%A')})",
            "athlete_numbers": self.numbers,
            "fitness": self.wellness,
            "recent_weekly_load_avg_4w": round(self.recent_load),
            "activities_last_6_weeks": self.activities,
            "calendar": self.calendar,
        }


def gather(ic: IntervalsClient, today: date, cal_start: date, cal_end: date) -> Snapshot:
    acts = [summarize_activity(a) for a in ic.activities(today - timedelta(days=42), today)]
    acts.sort(key=lambda a: a["date"])
    well = {}
    try:
        rows = ic.wellness(today - timedelta(days=14), today)
        latest = next((r for r in reversed(rows) if r.get("ctl") is not None), {})
        weights = [r["weight"] for r in rows if r.get("weight")]
        well = {
            "fitness_ctl": _r(latest.get("ctl")),
            "fatigue_atl": _r(latest.get("atl")),
            "form": _r((latest.get("ctl") or 0) - (latest.get("atl") or 0)) if latest else None,
            "ramp_rate": _r(latest.get("rampRate")),
            "weight_kg_latest": weights[-1] if weights else None,
        }
    except Exception as e:  # wellness is nice to have; a failure must not stop planning
        well = {"error": f"wellness unavailable: {e}"}
    cal = [
        {
            "date": str(e.get("start_date_local", ""))[:10],
            "category": e.get("category"),
            "type": e.get("type"),
            "name": e.get("name"),
            "by_coach_mike": is_ours(e),
            "minutes": round((e.get("moving_time") or 0) / 60) or None,
        }
        for e in ic.events(cal_start, cal_end)
    ]
    try:
        numbers = athlete_metrics(ic.athlete())
    except Exception:  # nice to have; your own values in Settings still apply
        numbers = {}
    return Snapshot(today, acts, well, cal, recent_weekly_load(acts, today), numbers)


def _r(x: Any) -> Any:
    return round(x, 1) if isinstance(x, (int, float)) else x


class Coach:
    def __init__(self, profile: Profile, client: anthropic.Anthropic | None = None):
        self.p = profile
        self.client = client or anthropic.Anthropic()

    def _system(self, task: str) -> list[dict]:
        profile_json = json.dumps(self.p.model_dump(exclude={"intervals", "models"}), sort_keys=True, ensure_ascii=False)
        return [
            {"type": "text", "text": prompts.COACH},
            {"type": "text", "text": f"Athlete profile (JSON):\n{profile_json}"},
            {"type": "text", "text": task, "cache_control": {"type": "ephemeral"}},
        ]

    def _call(self, model: str, task: str, user: str, output_format: type | None = None, max_tokens: int = 16000):
        kw: dict[str, Any] = dict(
            model=model, max_tokens=max_tokens, system=self._system(task),
            messages=[{"role": "user", "content": user}],
        )
        if model in FALLBACK_MODELS:
            kw.update(betas=[FALLBACK_BETA], fallbacks="default")
        if output_format is not None:
            resp = self.client.beta.messages.parse(output_format=output_format, **kw)
        else:
            resp = self.client.beta.messages.create(**kw)
        if resp.stop_reason == "refusal":
            raise CoachError("Claude declined this request.")
        if resp.stop_reason == "max_tokens":
            raise CoachError("Claude's answer was cut off (max_tokens).")
        return resp

    def _with_overrides(self, snap: Snapshot) -> Snapshot:
        """Your own values from Settings win over the ones from Intervals.icu."""
        a = self.p.athlete
        mine = {k: getattr(a, k) for k in METRIC_KEYS if getattr(a, k, None) is not None}
        snap.numbers = {**snap.numbers, **mine}
        return snap

    # --- weekly plan -------------------------------------------------------
    def plan(self, snap: Snapshot, start: date, days: int) -> tuple[WeekPlan, list[str]]:
        snap = self._with_overrides(snap)
        end = start + timedelta(days=days - 1)
        window = {
            "plan_from": f"{start.isoformat()} ({start.strftime('%A')})",
            "plan_to": f"{end.isoformat()} ({end.strftime('%A')})",
            "load_cap_for_window": round(load_cap(snap.recent_load) * days / 7),
        }
        user = "Training data (JSON):\n" + json.dumps({**snap.as_dict(), **window}, ensure_ascii=False)
        plan = self._parse_plan(user)
        errs = check_plan(plan, self.p, start, days, snap.recent_load)
        if errs:  # one repair round with the exact problems
            fix = user + "\n\nYour previous plan was rejected by the safety checks:\n- " + "\n- ".join(errs)
            fix += "\n\nPrevious plan:\n" + plan.model_dump_json() + "\n\nReturn a corrected plan."
            plan = self._parse_plan(fix)
            errs = check_plan(plan, self.p, start, days, snap.recent_load)
        return plan, errs

    def _parse_plan(self, user: str) -> WeekPlan:
        resp = self._call(self.p.models.plan, prompts.PLAN_TASK, user, output_format=WeekPlan)
        if resp.parsed_output is None:
            raise CoachError("Claude returned no plan.")
        return resp.parsed_output

    # --- daily message ----------------------------------------------------
    def today(self, snap: Snapshot) -> str:
        snap = self._with_overrides(snap)
        user = "Training data (JSON):\n" + json.dumps(snap.as_dict(), ensure_ascii=False)
        resp = self._call(self.p.models.daily, prompts.DAILY_TASK, user, max_tokens=4000)
        return "".join(b.text for b in resp.content if b.type == "text").strip()
