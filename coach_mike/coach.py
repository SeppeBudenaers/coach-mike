"""Gathers data from Intervals.icu and asks Claude for plans and daily messages."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import anthropic

from pydantic import BaseModel, Field

from . import goal_text, prompts
from .config import Profile
from .intervals import IntervalsClient, athlete_metrics, is_ours, summarize_activity
from .rules import Done, check_plan, load_cap, recent_weekly_load
from .workouts import WeekPlan

# Models that accept the server-side refusal fallback.
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
METRIC_KEYS = ("weight_kg", "height_cm", "ftp_w", "indoor_ftp_w", "lthr_bpm", "max_hr_bpm", "resting_hr_bpm",
               "run_threshold_pace", "swim_threshold_pace")


class CoachError(RuntimeError):
    pass


class GoalAnswer(BaseModel):
    key: str = Field(description="The field's key, from the list of kinds")
    value: str


class GoalChange(BaseModel):
    action: Literal["add", "change", "remove"]
    goal_id: str | None = Field(description="Which existing goal, for change and remove")
    kind: str | None = Field(description="A kind from the list, or 'free'")
    title: str | None = Field(description="Only for kind 'free': the goal in a few words")
    answers: list[GoalAnswer]
    when: str | None
    priority: Literal["A", "B", "C"] = Field(description="A = most important, B unless they say so")


class ChatReply(BaseModel):
    reply: str = Field(description="Your message to the athlete")
    goal_change: GoalChange | None


@dataclass
class Snapshot:
    """Everything the coach knows about the athlete right now."""

    today: date
    activities: list[dict]
    wellness: dict
    calendar: list[dict] = field(default_factory=list)
    recent_load: float = 0
    numbers: dict = field(default_factory=dict)  # FTP, thresholds, weight... (Intervals.icu, then your overrides)
    block_week: dict | None = None  # this week in the training block, if there is one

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


def find_claude_code() -> str | None:
    """Path of the Claude Code command if it's installed (it uses the person's Claude subscription)."""
    found = shutil.which("claude")
    if found:
        return found
    for p in (Path.home() / ".local" / "bin" / "claude.exe", Path.home() / ".local" / "bin" / "claude",
              Path.home() / ".claude" / "local" / "claude"):
        if p.is_file():
            return str(p)
    return None


def ask_claude_code(system: list[dict], user: str, model: str, output_format: type | None = None):
    """Ask Claude through the Claude Code command (no tools, nothing saved), using its own sign-in."""
    exe = find_claude_code()
    if not exe:
        raise CoachError("Claude Code isn't installed. See Settings > Coach for how to install it.")
    args = [exe, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence", "--strict-mcp-config",
            "--model", model, "--system-prompt", "\n\n".join(b["text"] for b in system)]
    if output_format is not None:
        args += ["--json-schema", json.dumps(output_format.model_json_schema())]
    # Use the subscription sign-in: never pass an API key (that would bill the API instead), and don't
    # inherit session variables from a Claude app that may have started Coach Mike.
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE")
           and (k == "CLAUDE_CODE_OAUTH_TOKEN" or not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK")))}
    with tempfile.TemporaryDirectory() as tmp:  # an empty folder: Claude Code sees no project files
        try:
            proc = subprocess.run(args, input=user, capture_output=True, text=True, encoding="utf-8",
                                  timeout=900, cwd=tmp, env=env)
        except subprocess.TimeoutExpired:
            raise CoachError("Claude Code took too long to answer.") from None
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise CoachError(f"Claude Code failed: {(proc.stderr or proc.stdout).strip()[:300]}") from None
    if out.get("is_error"):
        msg = str(out.get("result") or out.get("api_error") or "unknown error")
        if "login" in msg.lower() or out.get("api_error") == "no_credential":
            msg = "Claude Code isn't signed in. Open a terminal, run  claude  and sign in once."
        raise CoachError(f"Claude Code: {msg}")
    if output_format is None:
        return str(out.get("result", "")).strip()
    data = out.get("structured_output")
    if data is None:  # fall back to JSON in the text answer
        text = str(out.get("result", "")).strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise CoachError("Claude Code didn't return a readable answer.") from None
    return output_format.model_validate(data)


class Coach:
    def __init__(self, profile: Profile, client: anthropic.Anthropic | None = None, engine: str = "api"):
        self.p = profile
        self.engine = engine
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    def _system(self, task: str) -> list[dict]:
        profile_json = json.dumps(self.p.model_dump(exclude={"intervals", "models"}), sort_keys=True, ensure_ascii=False)
        return [
            {"type": "text", "text": prompts.COACH},
            {"type": "text", "text": f"Athlete profile (JSON):\n{profile_json}"},
            {"type": "text", "text": task, "cache_control": {"type": "ephemeral"}},
        ]

    def _ask(self, model: str, task: str, user: str, output_format: type | None = None, max_tokens: int = 16000):
        """Ask Claude through the chosen engine. Returns a parsed model (with output_format) or text."""
        if self.engine == "claude_code":
            return ask_claude_code(self._system(task), user, model, output_format)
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
        if output_format is not None:
            if resp.parsed_output is None:
                raise CoachError("Claude returned no readable answer.")
            return resp.parsed_output
        return "".join(b.text for b in resp.content if b.type == "text").strip()

    def _with_overrides(self, snap: Snapshot) -> Snapshot:
        """Your own values from Settings win over the ones from Intervals.icu."""
        a = self.p.athlete
        mine = {k: getattr(a, k) for k in METRIC_KEYS if getattr(a, k, None) is not None}
        snap.numbers = {**snap.numbers, **mine}
        return snap

    # --- weekly plan -------------------------------------------------------
    def plan(self, snap: Snapshot, start: date, days: int, feedback: list[str] | None = None,
             current: WeekPlan | None = None, unplanned: list[dict] | None = None,
             done: Done | None = None) -> tuple[WeekPlan, list[str]]:
        snap = self._with_overrides(snap)
        end = start + timedelta(days=days - 1)
        window = {
            "plan_from": f"{start.isoformat()} ({start.strftime('%A')})",
            "plan_to": f"{end.isoformat()} ({end.strftime('%A')})",
            "load_cap_for_window": round(load_cap(snap.recent_load) * days / 7),
        }
        if done:
            window["load_cap_for_window"] = round(max(load_cap(snap.recent_load) * done.span / 7 - done.load, 0))
            window["already_done_recently"] = {"load": round(done.load), "minutes": round(done.minutes),
                                                "hard_days": sorted(d.isoformat() for d in done.hard_days)}
        if snap.block_week:
            window["block_week"] = snap.block_week
        user = "Training data (JSON):\n" + json.dumps({**snap.as_dict(), **window}, ensure_ascii=False)
        if current is not None and unplanned:
            user += ("\n\nThis is what is still planned for these days:\n" + current.model_dump_json()
                     + "\n\nThe athlete did this training that wasn't planned:\n"
                     + json.dumps(unplanned, ensure_ascii=False)
                     + "\n\nJudge how each activity affects the training. Find the planned session closest to it: "
                     "if the activity covered that session, drop it; otherwise count the activity as extra load. "
                     "Ease what follows only as far as fatigue requires, and keep the other sessions as they are. "
                     "In the summary, tell the athlete briefly what you saw and what you changed.")
        elif current is not None:
            user += ("\n\nThis is the plan the athlete is looking at for these days:\n" + current.model_dump_json()
                     + "\n\nRevise this plan according to the athlete's feedback below. Change only what the feedback "
                     "is about (and whatever must change with it to stay safe and balanced); keep the other sessions "
                     "as they are. In the summary, say briefly what you changed.")
        if feedback:
            user += "\n\nThe athlete's feedback on this plan (oldest first, the last one is new):\n- " + "\n- ".join(feedback)
        plan = self._parse_plan(user)
        errs = check_plan(plan, self.p, start, days, snap.recent_load, done)
        if errs:  # one repair round with the exact problems
            fix = user + "\n\nYour previous plan was rejected by the safety checks:\n- " + "\n- ".join(errs)
            fix += "\n\nPrevious plan:\n" + plan.model_dump_json() + "\n\nReturn a corrected plan."
            plan = self._parse_plan(fix)
            errs = check_plan(plan, self.p, start, days, snap.recent_load, done)
        return plan, errs

    def _parse_plan(self, user: str) -> WeekPlan:
        return self._ask(self.p.models.plan, prompts.PLAN_TASK, user, output_format=WeekPlan)

    # --- training block ---------------------------------------------------
    def block(self, snap: Snapshot, goal_id: str, start: date, n_weeks: int):
        from .blocks import TrainingBlock, check_block

        snap = self._with_overrides(snap)
        info = {**snap.as_dict(), "block_goal_id": goal_id, "weeks": n_weeks,
                "week_starts": [(start + timedelta(weeks=i)).isoformat() for i in range(n_weeks)]}
        user = "Training data (JSON):\n" + json.dumps(info, ensure_ascii=False)
        block = self._ask(self.p.models.plan, prompts.BLOCK_TASK, user, output_format=TrainingBlock)
        errs = check_block(block, self.p, start, n_weeks, snap.recent_load)
        if errs:
            fix = user + "\n\nYour previous block was rejected by the safety checks:\n- " + "\n- ".join(errs)
            fix += "\n\nPrevious block:\n" + block.model_dump_json() + "\n\nReturn a corrected block."
            block = self._ask(self.p.models.plan, prompts.BLOCK_TASK, fix, output_format=TrainingBlock)
            errs = check_block(block, self.p, start, n_weeks, snap.recent_load)
        return block, errs

    # --- daily message ----------------------------------------------------
    def today(self, snap: Snapshot) -> str:
        snap = self._with_overrides(snap)
        user = "Training data (JSON):\n" + json.dumps(snap.as_dict(), ensure_ascii=False)
        return self._ask(self.p.models.daily, prompts.DAILY_TASK, user, max_tokens=4000)

    # --- chat -------------------------------------------------------------
    def review(self, facts: dict) -> str:
        return self._ask(self.p.models.daily, prompts.REVIEW_TASK, "The session (JSON):\n" + json.dumps(facts, ensure_ascii=False),
                         max_tokens=4000)

    def week(self, facts: dict) -> str:
        return self._ask(self.p.models.daily, prompts.WEEK_TASK, "The week (JSON):\n" + json.dumps(facts, ensure_ascii=False),
                         max_tokens=4000)

    def chat(self, context: dict, history: list[dict], text: str) -> ChatReply:
        """One turn of the conversation. history: {"who": "athlete" | "coach", "text": ...}, oldest first."""
        user = "Training data (JSON):\n" + json.dumps(context, ensure_ascii=False)
        if history:
            user += "\n\nThe conversation so far (JSON, oldest first):\n" + json.dumps(history, ensure_ascii=False)
        user += "\n\nThe athlete's new message:\n" + text
        return self._ask(self.p.models.daily, prompts.CHAT_TASK + goal_text.catalogue_text(), user, output_format=ChatReply, max_tokens=6000)
