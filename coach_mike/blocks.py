"""Training blocks: an 8-12 week outline (phases, target load, focus) that the weekly plans follow."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from .config import Profile

Phase = Literal["base", "build", "peak", "recovery", "taper", "race"]
EASY_PHASES = {"recovery", "taper", "race"}
MAX_WEEK_RAMP = 1.10  # a hard week may be at most 10% above the previous hard week
MAX_HARD_RUN = 3  # at most 3 hard weeks in a row before an easier one


class BlockWeek(BaseModel):
    week_start: str = Field(description="Monday of this week, YYYY-MM-DD")
    phase: Phase
    target_load: int = Field(description="Target weekly training load (TSS-like)")
    focus: str = Field(description="One sentence: what this week is about")
    key_sessions: list[str] = Field(description="2-3 key sessions, e.g. 'Sweet spot 3x12', 'Long ride 2h'")


class TrainingBlock(BaseModel):
    goal_id: str = Field(description="Id of the goal this block works towards")
    summary: str = Field(description="2-4 sentences for the athlete: the idea of the block")
    weeks: list[BlockWeek]

    def week_of(self, d: date) -> BlockWeek | None:
        key = (d - timedelta(days=d.weekday())).isoformat()
        return next((w for w in self.weeks if w.week_start == key), None)


def check_block(block: TrainingBlock, profile: Profile, start: date, n_weeks: int, recent_load: float) -> list[str]:
    """Safety rules for a block. Empty list = fine."""
    errs = []
    if block.goal_id not in {g.id for g in profile.goals}:
        errs.append(f"unknown goal id '{block.goal_id}'")
    if len(block.weeks) != n_weeks:
        errs.append(f"block has {len(block.weeks)} weeks, expected {n_weeks}")
    prev_hard = max(recent_load, 60)
    run = 0
    for i, w in enumerate(block.weeks):
        expect = (start + timedelta(weeks=i)).isoformat()
        if w.week_start != expect:
            errs.append(f"week {i + 1} should start on {expect}, not {w.week_start}")
        if w.target_load <= 0:
            errs.append(f"week {i + 1} has no target load")
        if w.phase in EASY_PHASES:
            run = 0
            if w.target_load > prev_hard * 0.85:
                errs.append(f"week {i + 1} is a {w.phase} week but its load {w.target_load} isn't clearly lower")
            continue
        run += 1
        if run > MAX_HARD_RUN:
            errs.append(f"week {i + 1}: more than {MAX_HARD_RUN} hard weeks in a row without a recovery week")
        cap = round(prev_hard * MAX_WEEK_RAMP)
        if w.target_load > cap:
            errs.append(f"week {i + 1}: load {w.target_load} is more than 10% above the previous hard week (max {cap})")
        prev_hard = w.target_load
    return errs


def rule_block(profile: Profile, goal_id: str, start: date, n_weeks: int, recent_load: float) -> TrainingBlock:
    """A safe block without AI: 3 weeks building, 1 week recovery; the last week tapers if the goal has a date."""
    hard = max(recent_load, 60)
    weeks = []
    goal = next((g for g in profile.goals if g.id == goal_id), None)
    for i in range(n_weeks):
        ws = (start + timedelta(weeks=i)).isoformat()
        last = i == n_weeks - 1
        if (i + 1) % 4 == 0 or (last and goal and goal.date):
            phase = "taper" if last and goal and goal.date else "recovery"
            weeks.append(BlockWeek(week_start=ws, phase=phase, target_load=round(hard * 0.6),
                                   focus="Easier week: absorb the training, sleep, keep a little intensity.",
                                   key_sessions=["Short openers", "One easy long session"]))
            continue
        hard = round(hard * 1.07)
        phase = "base" if i < n_weeks // 3 else "build" if i < n_weeks - 2 else "peak"
        focus = {"base": "Aerobic base: mostly easy volume, one tempo session.",
                 "build": "Build: two quality sessions, keep the rest easy.",
                 "peak": "Sharpen: race-like efforts, slightly less volume."}[phase]
        weeks.append(BlockWeek(week_start=ws, phase=phase, target_load=hard, focus=focus,
                               key_sessions={"base": ["Sweet spot 2x15", "Long endurance"],
                                             "build": ["Threshold 3x10", "VO2 5x3", "Long endurance"],
                                             "peak": ["Race or race-pace efforts", "Openers"]}[phase]))
    title = goal.title if goal else goal_id
    return TrainingBlock(goal_id=goal_id, weeks=weeks,
                         summary=f"{n_weeks}-week block towards '{title}', built with fixed rules: three weeks of gradual "
                                 "build (about 7% more load each), then an easier week.")
