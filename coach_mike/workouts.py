"""Workout model, training-load estimate and the Intervals.icu workout text format."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Intensity = Literal["recovery", "endurance", "tempo", "threshold", "vo2max", "race", "strength", "technique"]
HARD = {"threshold", "vo2max", "race"}
Target = Literal["power", "hr", "pace"]

# Sport names as Intervals.icu expects them in the event "type" field.
INTERVALS_TYPE = {"ride": "Ride", "run": "Run", "swim": "Swim", "strength": "WeightTraining"}
# Event "target" field and the suffix used in the workout text.
TARGET_FIELD = {"power": "POWER", "hr": "HR", "pace": "PACE"}
TARGET_SUFFIX = {"power": "%", "hr": "% LTHR", "pace": "% Pace"}


class Step(BaseModel):
    minutes: float = Field(description="Duration of this step in minutes, e.g. 10 or 0.5")
    low: int = Field(description="Lower target as % of threshold (FTP, LTHR or threshold pace)")
    high: int | None = Field(default=None, description="Upper target %, or null for a single value")
    cadence: str | None = Field(default=None, description="Optional cadence range like '90-100rpm'")
    label: str | None = Field(default=None, description="Short cue, e.g. 'Warm-up' or 'Seated'")


class Block(BaseModel):
    repeat: int = Field(default=1, description="How many times to repeat the steps (1 = once)")
    steps: list[Step]


class Workout(BaseModel):
    date: str = Field(description="ISO date YYYY-MM-DD")
    sport: Literal["ride", "run", "swim", "strength"]
    name: str = Field(description="Short title, e.g. 'Sweet spot 2x20'")
    intensity: Intensity
    target: Target = Field(description="power for rides, hr or pace for runs, pace for swims")
    indoor: bool = Field(description="True when it should be done on the trainer (Zwift)")
    goal_ids: list[str] = Field(description="Ids of the goals this session works towards")
    purpose: str = Field(description="One or two sentences: why this session, today")
    blocks: list[Block] = Field(description="Workout structure. Strength sessions: one block, one step per exercise group.")

    @property
    def day(self) -> date:
        return date.fromisoformat(self.date)

    @property
    def minutes(self) -> float:
        return sum(b.repeat * s.minutes for b in self.blocks for s in b.steps)

    @property
    def hard_minutes(self) -> float:
        """Minutes at or above 88% of threshold."""
        return sum(b.repeat * s.minutes for b in self.blocks for s in b.steps if _mid(s) >= 88)

    @property
    def load(self) -> int:
        """Training load estimate (TSS-like): hours x IF^2 x 100, IF from each step's target."""
        if self.sport == "strength":
            return round(self.minutes * 0.5)
        tss = sum(b.repeat * s.minutes / 60 * (_mid(s) / 100) ** 2 * 100 for b in self.blocks for s in b.steps)
        return round(tss)


class WeekPlan(BaseModel):
    summary: str = Field(description="2-4 sentences for the athlete: the focus of this week and why")
    workouts: list[Workout]


def _mid(s: Step) -> float:
    return (s.low + (s.high if s.high is not None else s.low)) / 2


def fmt_duration(minutes: float) -> str:
    secs = round(minutes * 60)
    m, s = divmod(secs, 60)
    h, m = divmod(m, 60)
    out = (f"{h}h" if h else "") + (f"{m}m" if m else "") + (f"{s}s" if s else "")
    return out or "0s"


def to_intervals_text(w: Workout) -> str:
    """Render the structure in the text format Intervals.icu parses into steps.

    Verified for power ("- 10m 60%" and "3x" repeat blocks). The HR and pace suffixes
    follow the same pattern; check them with `coach-mike plan` (dry run) before pushing.
    """
    suffix = TARGET_SUFFIX[w.target]
    parts = []
    for b in w.blocks:
        lines = []
        for s in b.steps:
            pct = f"{s.low}-{s.high}" if s.high is not None and s.high != s.low else f"{s.low}"
            line = f"- {fmt_duration(s.minutes)} {pct}{suffix}"
            if s.cadence:
                line += f" {s.cadence}"
            if s.label:
                line += f" {s.label}"
            lines.append(line)
        if b.repeat > 1:
            lines.insert(0, f"{b.repeat}x")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def to_intervals_event(w: Workout, external_id: str) -> dict:
    body = to_intervals_text(w) if w.sport != "strength" else _strength_text(w)
    event = {
        "category": "WORKOUT",
        "start_date_local": f"{w.date}T00:00:00",
        "type": INTERVALS_TYPE[w.sport],
        "name": w.name,
        "description": f"{w.purpose}\n\n{body}\n\nPlanned by Coach Mike",
        "moving_time": round(w.minutes * 60),
        "icu_training_load": w.load,
        "external_id": external_id,
    }
    if w.sport != "strength":
        event["target"] = TARGET_FIELD[w.target]
    return event


def _strength_text(w: Workout) -> str:
    return "\n".join(f"- {s.label or 'Exercise'}: {fmt_duration(s.minutes)}" for b in w.blocks for s in b.steps)
