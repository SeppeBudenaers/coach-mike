"""Athlete profile: everything personal lives in a JSON file, not in the code.

profiles/profile.schema.json is generated from these models (see write_schema), so editors
like VS Code can autocomplete and explain every field while you edit your profile.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import files
from . import goals as goal_rules

Sport = Literal["ride", "run", "swim", "strength"]
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

GoalType = Literal["race_category", "body_weight", "event_time", "finish_event", "distance", "progression", "free"]

MAX_WEIGHT_LOSS_KG_PER_WEEK = 0.5
MIN_BMI = 18.5
SCHEMA_PATH = Path(__file__).parent.parent / "profiles" / "profile.schema.json"


class Athlete(BaseModel):
    name: str = Field(description="What the coach calls you")
    language: str = Field(default="en", description="Language the coach writes in: en, nl, fr, ...")
    height_cm: float | None = Field(default=None, description="Optional; used for the weight-goal safety check")
    birth_year: int | None = Field(default=None, description="Optional")
    notes: str = Field(default="", description="Injuries, preferences, equipment: anything the coach should know")
    # Your numbers. Leave empty to use the values from Intervals.icu; fill in to override them.
    weight_kg: float | None = Field(default=None, description="Body weight; empty = latest from Intervals.icu")
    ftp_w: int | None = Field(default=None, description="Cycling FTP in watts; empty = from Intervals.icu")
    indoor_ftp_w: int | None = Field(default=None, description="Indoor (trainer) FTP if different; empty = from Intervals.icu")
    lthr_bpm: int | None = Field(default=None, description="Threshold heart rate; empty = from Intervals.icu")
    max_hr_bpm: int | None = Field(default=None, description="Maximum heart rate; empty = from Intervals.icu")
    resting_hr_bpm: int | None = Field(default=None, description="Resting heart rate; empty = from Intervals.icu")
    run_threshold_pace: str | None = Field(default=None, description="Run threshold pace per km, like 5:30")
    swim_threshold_pace: str | None = Field(default=None, description="Swim threshold pace per 100 m, like 2:05")

    zwift_score: int | None = Field(default=None, ge=0, le=1000, description="Zwift Racing Score, from zwift.com/racing/me")

    @field_validator("run_threshold_pace", "swim_threshold_pace")
    @classmethod
    def _pace(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        m, _, s = v.strip().partition(":")
        if not (m.isdigit() and s.isdigit() and len(s) == 2 and int(s) < 60):
            raise ValueError("write a pace as minutes:seconds, like 5:30")
        return f"{int(m)}:{s}"


class Day(BaseModel):
    minutes: int = Field(default=0, description="Minutes you can train this day; 0 = rest day")
    indoor_only: bool = Field(default=False, description="True if you can only train indoors (Zwift) this day")
    note: str = Field(default="", description="E.g. 'pool open 19:00-21:00'")


class Availability(BaseModel):
    weekly_hours_max: float = Field(default=6, description="Most hours you want to train in a week")
    days: dict[str, Day] = Field(default_factory=dict, description="Keys mon, tue, wed, thu, fri, sat, sun")

    @field_validator("days")
    @classmethod
    def _known_days(cls, v: dict[str, Day]) -> dict[str, Day]:
        bad = set(v) - set(DAYS)
        if bad:
            raise ValueError(f"unknown day(s) {sorted(bad)}; use {', '.join(DAYS)}")
        return {d: v.get(d, Day()) for d in DAYS}

    def minutes_on(self, weekday: int) -> int:
        return self.days.get(DAYS[weekday], Day()).minutes


class Goal(BaseModel):
    """A goal. Extra fields are allowed and passed to the coach as-is."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(description="Short unique id, e.g. '10k'")
    type: GoalType = Field(
        description="race_category (e.g. Zwift D to B), body_weight, event_time (target time or pace), "
        "finish_event, distance (e.g. swim 1900 m), progression (steps like sprint > olympic > 70.3), free (anything else)"
    )
    title: str = Field(description="The goal in your own words")
    sport: str | None = Field(default=None, description="ride, run, swim, triathlon, ...")
    priority: Literal["A", "B", "C"] = Field(default="B", description="A = most important")
    date: str | None = Field(default=None, description="Target date, month or season, free form")
    current_kg: float | None = Field(default=None, description="body_weight goals: weight now")
    target_kg: float | None = Field(default=None, description="body_weight goals: target weight")
    kind: str | None = Field(default=None, description="Goals picked from the menus: the kind, see KINDS in coach_mike/goals.py. "
                             "Its title, type and sport are then filled in for you")

    @model_validator(mode="before")
    @classmethod
    def _tidy(cls, v):
        return goal_rules.tidy(v) if isinstance(v, dict) else v


class Models(BaseModel):
    plan: str = Field(default="claude-opus-5-5", description="Claude model for the weekly plan")
    daily: str = Field(default="claude-opus-5-5", description="Claude model for the daily message")


class Intervals(BaseModel):
    athlete_id: str = Field(default="0", description="'0' = the athlete that owns the API key")
    api_key_env: str = Field(default="INTERVALS_API_KEY", description="Name of the .env variable holding the key")


class Profile(BaseModel):
    athlete: Athlete
    sports: list[Sport] = Field(default=["ride"], description="Sports the coach may plan")
    availability: Availability = Field(default_factory=Availability)
    goals: list[Goal] = Field(default_factory=list)
    intervals: Intervals = Field(default_factory=Intervals)
    models: Models = Field(default_factory=Models)

    @model_validator(mode="after")
    def _check(self) -> "Profile":
        ids = [g.id for g in self.goals]
        if len(ids) != len(set(ids)):
            raise ValueError("goal ids must be unique")
        return self

    def warnings(self) -> list[str]:
        """Things that are allowed but that the coach will not push you towards."""
        out = []
        for g in self.goals:
            if g.type != "body_weight" or g.target_kg is None or not self.athlete.height_cm:
                continue
            bmi = g.target_kg / (self.athlete.height_cm / 100) ** 2
            if bmi < MIN_BMI:
                out.append(
                    f"Goal '{g.id}': target weight gives a BMI of {bmi:.1f}, below {MIN_BMI}. "
                    "Coach Mike won't plan towards it; talk to a doctor or dietitian."
                )
        return out

    def api_key(self) -> str:
        key = os.environ.get(self.intervals.api_key_env, "").strip()
        if not key:
            raise SystemExit(
                f"No Intervals.icu API key: set {self.intervals.api_key_env} in your .env file "
                "(Intervals.icu > Settings > Developer Settings)."
            )
        return key


def schema() -> dict:
    s = Profile.model_json_schema()
    s["properties"] = {"$schema": {"type": "string"}, **s["properties"]}
    return s


def write_schema(path: Path = SCHEMA_PATH) -> None:
    path.write_text(json.dumps(schema(), indent=2) + "\n", encoding="utf-8", newline="\n")


def default_profile_path() -> Path:
    return Path(os.environ.get("COACH_MIKE_PROFILE", "profiles/me.json"))


def load_profile(path: str | Path | None = None) -> Profile:
    p = Path(path) if path else default_profile_path()
    if not p.exists():
        raise SystemExit(
            f"Profile {p} not found. Copy profiles/example.json to profiles/me.json and fill it in."
        )
    try:
        data = json.loads(files.read(p))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{p} is not valid JSON: line {e.lineno}, column {e.colno}: {e.msg}") from None
    return Profile.model_validate(data)
