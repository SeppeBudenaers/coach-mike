"""Athlete profile: everything personal lives in a YAML file, not in the code."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Sport = Literal["ride", "run", "swim", "strength"]
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

GoalType = Literal[
    "race_category",  # e.g. Zwift category D -> B
    "body_weight",  # current_kg -> target_kg
    "event_time",  # an event with a target time or pace
    "finish_event",  # just finish an event (sportive, triathlon...)
    "distance",  # e.g. swim 1900 m non-stop
    "progression",  # a ladder of steps, e.g. sprint -> olympic -> 70.3
    "free",  # anything else, described in text
]

MAX_WEIGHT_LOSS_KG_PER_WEEK = 0.5
MIN_BMI = 18.5


class Athlete(BaseModel):
    name: str
    language: str = "en"
    height_cm: float | None = None
    birth_year: int | None = None
    notes: str = ""  # injuries, preferences, anything the coach should know


class Day(BaseModel):
    minutes: int = 0  # 0 = rest day
    indoor_only: bool = False
    note: str = ""


class Availability(BaseModel):
    weekly_hours_max: float = 6
    days: dict[str, Day] = Field(default_factory=dict)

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
    """A goal. Fields beyond the common ones are allowed and passed to the coach as-is."""

    model_config = ConfigDict(extra="allow")

    id: str
    type: GoalType
    title: str
    sport: str | None = None
    priority: Literal["A", "B", "C"] = "B"
    date: str | None = None  # target date or year, free form
    # body_weight
    current_kg: float | None = None
    target_kg: float | None = None


class Models(BaseModel):
    plan: str = "claude-opus-5-5"
    daily: str = "claude-opus-5-5"


class Intervals(BaseModel):
    athlete_id: str = "0"  # "0" = the athlete that owns the API key
    api_key_env: str = "INTERVALS_API_KEY"


class Profile(BaseModel):
    athlete: Athlete
    sports: list[Sport] = ["ride"]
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
            if g.type != "body_weight" or g.target_kg is None:
                continue
            if self.athlete.height_cm:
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


def default_profile_path() -> Path:
    return Path(os.environ.get("COACH_MIKE_PROFILE", "profiles/me.yaml"))


def load_profile(path: str | Path | None = None) -> Profile:
    p = Path(path) if path else default_profile_path()
    if not p.exists():
        raise SystemExit(
            f"Profile {p} not found. Copy profiles/example.yaml to profiles/me.yaml and fill it in."
        )
    with p.open(encoding="utf-8") as f:
        return Profile.model_validate(yaml.safe_load(f))
