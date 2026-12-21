import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from coach_mike.coach import Coach, gather
from coach_mike.config import SCHEMA_PATH, load_profile, schema
from coach_mike.intervals import TAG, IntervalsClient
from coach_mike.rules import check_plan
from coach_mike.workouts import Block, Step, WeekPlan, Workout, fmt_duration, to_intervals_event, to_intervals_text

EXAMPLE = Path(__file__).parent.parent / "profiles" / "example.json"
MON = date(2027, 1, 4)  # a Monday


def ride(day: str, name="Endurance", intensity="endurance", blocks=None, **kw) -> Workout:
    return Workout(
        date=day, sport="ride", name=name, intensity=intensity, target="power", indoor=True,
        goal_ids=["cat-up"], purpose="Base.", blocks=blocks or [Block(steps=[Step(minutes=60, low=60, high=70)])], **kw,
    )


def intervals_ride(day: str) -> Workout:
    return ride(day, "VO2", "vo2max", [
        Block(steps=[Step(minutes=15, low=55, high=65, label="Warmup")]),
        Block(repeat=5, steps=[Step(minutes=3, low=110, high=120, cadence="95-105rpm"), Step(minutes=3, low=50)]),
        Block(steps=[Step(minutes=15, low=50)]),
    ])


@pytest.fixture
def profile():
    return load_profile(EXAMPLE)


def test_example_profile_loads(profile):
    assert profile.availability.minutes_on(0) == 0  # Monday rest
    assert profile.availability.minutes_on(1) == 75
    assert {g.id for g in profile.goals} >= {"cat-up", "weight", "10k"}


def test_workout_text_matches_intervals_format():
    text = to_intervals_text(intervals_ride("2027-01-05"))
    assert text == (
        "- 15m 55-65% Warmup\n\n"
        "5x\n- 3m 110-120% 95-105rpm\n- 3m 50%\n\n"
        "- 15m 50%"
    )
    assert fmt_duration(1.5) == "1m30s" and fmt_duration(90) == "1h30m"


def test_load_and_event_body():
    w = intervals_ride("2027-01-05")
    assert w.minutes == 60
    assert 50 < w.load < 80
    ev = to_intervals_event(w, f"{TAG}x")
    assert ev["category"] == "WORKOUT" and ev["type"] == "Ride" and ev["target"] == "POWER"
    assert ev["start_date_local"] == "2027-01-05T00:00:00" and ev["moving_time"] == 3600
    assert ev["description"].endswith("Planned by Coach Mike")


def test_good_plan_passes(profile):
    plan = WeekPlan(summary="ok", workouts=[ride("2027-01-05"), intervals_ride("2027-01-07"), ride("2027-01-09")])
    # Thursday has 60 min, the VO2 session is 60 min
    assert check_plan(plan, profile, MON, 7, recent_load=200) == []


def test_rules_catch_problems(profile):
    long_monday = ride("2027-01-04")  # Monday is a rest day
    plan = WeekPlan(summary="bad", workouts=[long_monday, intervals_ride("2027-01-05"), intervals_ride("2027-01-06")])
    errs = check_plan(plan, profile, MON, 7, recent_load=50)
    text = " | ".join(errs)
    assert "only 0 available" in text
    assert "consecutive days" in text
    # Without the easy Monday ride, 30 of 120 minutes are hard: 25% > 20%
    errs = check_plan(WeekPlan(summary="", workouts=plan.workouts[1:]), profile, MON, 7, recent_load=200)
    assert any("threshold or above" in e for e in errs)


def test_load_ramp_cap(profile):
    big = [ride(f"2027-01-{d:02d}", blocks=[Block(steps=[Step(minutes=40, low=80, high=90)])]) for d in (5, 6, 7, 9, 10)]
    errs = check_plan(WeekPlan(summary="", workouts=big), profile, MON, 7, recent_load=40)
    assert any("ramp cap" in e for e in errs)


class FakeSession:
    """Stands in for requests.Session and records calls."""

    def __init__(self, routes):
        self.routes, self.calls, self.headers = routes, [], {}

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        body = self.routes.get((method, url.split("/athlete/0")[1]), [])
        return SimpleNamespace(status_code=200, ok=True, content=b"x", json=lambda: body, headers={}, text="")


def test_delete_only_removes_our_workouts():
    s = FakeSession({("GET", "/events"): [
        {"id": 1, "external_id": f"{TAG}2027-01-05:0"},
        {"id": 2, "external_id": None, "name": "my own workout"},
        {"id": 3, "external_id": "other-app:9"},
    ]})
    ic = IntervalsClient("k", session=s)
    assert ic.delete_our_workouts(MON, date(2027, 1, 10)) == 1
    assert ("DELETE", "https://intervals.icu/api/v1/athlete/0/events/1") in [(m, u) for m, u, _ in s.calls]
    assert s.auth == ("API_KEY", "k")


def test_end_to_end_plan_with_fake_claude(profile):
    s = FakeSession({
        ("GET", "/activities"): [{"start_date_local": "2026-12-28T18:00:00", "type": "VirtualRide", "name": "Zwift race",
                                  "moving_time": 2700, "distance": 30000, "icu_training_load": 60}],
        ("GET", "/wellness"): [{"ctl": 40.2, "atl": 45.0, "rampRate": 2.1, "weight": 72.4}],
        ("GET", "/events"): [],
    })
    snap = gather(IntervalsClient("k", session=s), date(2027, 1, 1), MON, date(2027, 1, 10))
    assert snap.activities[0]["sport"] == "ride" and snap.wellness["form"] == -4.8

    bad = WeekPlan(summary="v1", workouts=[ride("2027-01-04")])  # Monday: rejected
    good = WeekPlan(summary="v2", workouts=[ride("2027-01-05")])
    calls = []

    def parse(**kw):
        calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=bad if len(calls) == 1 else good)

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    plan, errs = Coach(profile, client=fake).plan(snap, MON, 7)
    assert errs == [] and plan.summary == "v2"
    assert len(calls) == 2 and "rejected by the safety checks" in calls[1]["messages"][0]["content"]
    assert calls[0]["fallbacks"] == "default" and calls[0]["model"] == "claude-opus-5-5"


def test_web_app_demo_flow(monkeypatch, tmp_path):
    from coach_mike import service
    from coach_mike.web import App

    monkeypatch.setattr(service, "DATA", tmp_path)
    app = App(str(EXAMPLE), demo=True)
    s = app.get_status({})
    assert s["demo"] and len(s["weeks"]) == 6 and s["recent_load"] > 0
    start = service.next_monday(date.today())
    p = app.post_plan({"start": start.isoformat(), "days": 7})
    assert p["errors"] == [] and p["workouts"]
    r = app.post_push({})
    assert r["pushed"] == len(p["workouts"])
    assert any(e["by_coach_mike"] for e in service.status(app.profile, app.ic, start - timedelta(days=1))["calendar"])
    assert app.can_save_profile() is False  # never overwrite the example
    assert "message" in app.post_today({})


def test_settings_store_keys_locally_and_never_return_them(monkeypatch, tmp_path):
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(st, "ENV", tmp_path / ".env")
    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.delenv("INTERVALS_API_KEY", raising=False)
    prof = tmp_path / "me.json"
    app = App(str(prof), demo=None)  # creates a blank starter profile
    assert prof.exists() and app.demo is True  # no key yet: demo
    out = app.put_settings({"intervals_key": "abcd1234secret9xyz", "models": {"daily": "claude-sonnet-5-5"}})
    assert "abcd1234secret9xyz" not in json.dumps(out)
    assert out["intervals"]["key_hint"] == "…9xyz" and out["models"]["daily"] == "claude-sonnet-5-5"
    assert "INTERVALS_API_KEY=abcd1234secret9xyz" in (tmp_path / ".env").read_text()
    assert app.demo is False  # a key and no saved choice: real data
    app.put_settings({"demo": True})
    assert app.demo is True
    app.put_settings({"clear_intervals_key": True})
    assert "abcd1234" not in (tmp_path / ".env").read_text()
    with pytest.raises(ValueError):
        st.set_secret("X", "has space")


def test_athlete_numbers_from_intervals_and_overrides(profile):
    from coach_mike.coach import Coach, Snapshot
    from coach_mike.intervals import athlete_metrics

    raw = {"icu_weight": 80.94, "height": 6, "height_units": "FEET", "icu_resting_hr": 50, "sportSettings": [
        {"types": ["Ride", "VirtualRide"], "ftp": 240, "lthr": 170, "max_hr": 190},
        {"types": ["Run"], "threshold_pace": 1000 / 330, "lthr": 175},
        {"types": ["Swim"], "threshold_pace": 100 / 125},
        {"types": ["Run"], "threshold_pace": 0.01}]}  # nonsense pace is ignored, not guessed
    m = athlete_metrics(raw)
    assert m == {"weight_kg": 80.9, "height_cm": 183, "resting_hr_bpm": 50, "ftp_w": 240, "lthr_bpm": 170,
                 "max_hr_bpm": 190, "run_threshold_pace": "5:30", "run_lthr_bpm": 175, "swim_threshold_pace": "2:05"}
    assert athlete_metrics([]) == {}
    assert athlete_metrics({"height": 1.83, "height_units": "CM"}) == {"height_cm": 183}

    p = profile.model_copy(deep=True)
    p.athlete.ftp_w = 250
    snap = Snapshot(date(2027, 1, 1), [], {}, numbers=dict(m))
    assert Coach(p, client=object())._with_overrides(snap).numbers["ftp_w"] == 250


def test_calendar_management_backs_up_replaces_and_restores(monkeypatch, tmp_path):
    from coach_mike import service
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(service, "DATA", tmp_path)
    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    app = App(str(EXAMPLE), demo=True)
    tomorrow = date.today() + timedelta(days=1)
    yesterday = date.today() - timedelta(days=1)
    mine = {"category": "WORKOUT", "start_date_local": f"{tomorrow}T00:00:00", "type": "Ride", "name": "My own VO2",
            "moving_time": 3600, "icu_training_load": 70}
    past = {**mine, "start_date_local": f"{yesterday}T00:00:00", "name": "Yesterday's"}
    app.ic.create_events([mine, past])

    assert app.autoplan() is None  # management off: nothing happens
    m = app.post_manager({"manage": True})
    assert m["manage"] and m["last_run"]["ok"] and m["backups"] == 1
    names = [e["name"] for e in app.ic._events]
    assert "My own VO2" not in names and "Yesterday's" in names  # the past is never touched
    assert any(str(e.get("external_id", "")).startswith("coach-mike:") for e in app.ic._events)
    assert json.loads((tmp_path / "demo-removed-workouts.json").read_text())[0]["name"] == "My own VO2"
    # demo mode never touches the real calendar's state or backups
    assert not (tmp_path / "removed-workouts.json").exists() and "manager" not in st.load() and st.load()["demo_manager"]["manage"]

    assert app.autoplan() is None  # already planned a week ahead: no churn
    with pytest.raises(ValueError, match="rule-based coach can't read feedback"):
        app.post_feedback({"text": "No runs on Wednesday please"})

    r = app.post_restore({})
    assert r["restored"] == 1 and r["manage"] is False
    names = [e["name"] for e in app.ic._events]
    assert "My own VO2" in names
    assert not any(str(e.get("external_id", "")).startswith("coach-mike:") and e["start_date_local"][:10] > str(date.today())
                   for e in app.ic._events)


def test_claude_code_engine(monkeypatch, profile):
    import subprocess

    from coach_mike import coach as cm

    plan = WeekPlan(summary="cc", workouts=[ride("2027-01-05")])
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["input"] = args, kw["input"]
        out = {"type": "result", "is_error": False, "result": "", "structured_output": json.loads(plan.model_dump_json())}
        return SimpleNamespace(stdout=json.dumps(out), stderr="", returncode=0)

    monkeypatch.setattr(cm, "find_claude_code", lambda: "claude")
    monkeypatch.setattr(subprocess, "run", fake_run)
    got = cm.Coach(profile, engine="claude_code")._ask("claude-opus-5-5", "task", "data", output_format=WeekPlan)
    assert got.summary == "cc" and seen["input"] == "data"
    assert "--json-schema" in seen["args"] and seen["args"][seen["args"].index("--tools") + 1] == ""

    def not_logged_in(args, **kw):
        return SimpleNamespace(stdout=json.dumps({"is_error": True, "api_error": "no_credential", "result": "Not logged in"}), stderr="")

    monkeypatch.setattr(subprocess, "run", not_logged_in)
    with pytest.raises(cm.CoachError, match="isn't signed in"):
        cm.Coach(profile, engine="claude_code")._ask("m", "t", "u")


def test_feedback_revises_the_shown_week_only(monkeypatch, tmp_path):
    from coach_mike import service
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(service, "DATA", tmp_path)
    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(App, "engine", property(lambda self: "api"))
    app = App(str(EXAMPLE), demo=True)
    start = service.next_monday(date.today())
    d = lambda n: (start + timedelta(days=n)).isoformat()
    first = WeekPlan(summary="v1", workouts=[ride(d(1)), ride(d(3), name="Thursday hard")])
    calls = []

    class Stub:
        def plan(self, snap, s, days, feedback=None, current=None):
            calls.append((s, days, feedback, current))
            if current is None:
                return first, []
            return WeekPlan(summary="v2", workouts=[w for w in current.workouts if w.name != "Thursday hard"]), []

    app._coach = Stub()
    app.post_plan({"start": start.isoformat(), "days": 7})
    assert calls[-1][2] is None  # a new plan carries no old feedback
    r = app.post_feedback({"text": "Thursday is too hard"})
    s, days, fb, current = calls[-1]
    assert current.summary == "v1" and [w.name for w in current.workouts] == ["Endurance", "Thursday hard"]
    assert fb == ["Thursday is too hard"] and s == start
    assert r["plan"]["summary"] == "v2" and [w["name"] for w in r["plan"]["workouts"]] == ["Endurance"]
    assert [f["text"] for f in r["feedback"]] == ["Thursday is too hard"]
    app.post_feedback({"text": "and no Tuesday"})
    assert calls[-1][2] == ["Thursday is too hard", "and no Tuesday"]  # the week's feedback thread
    app.post_plan({"start": (start + timedelta(days=7)).isoformat(), "days": 7})
    assert calls[-1][2] is None  # next week starts fresh
    assert service.feedback_list(service.feedback_file(True), week=(start + timedelta(days=7)).isoformat()) == []


def test_training_block_rules_and_weekly_plans_follow_it(monkeypatch, tmp_path, profile):
    from coach_mike import service
    from coach_mike import settings as st
    from coach_mike.blocks import BlockWeek, TrainingBlock, check_block, rule_block
    from coach_mike.web import App

    mon = date(2027, 1, 4)
    b = rule_block(profile, "10k", mon, 10, recent_load=200)
    assert len(b.weeks) == 10 and check_block(b, profile, mon, 10, 200) == []
    assert [w.phase for w in b.weeks][3] == "recovery"
    assert b.weeks[-1].phase == "taper"  # the 10K goal has a date: taper into it

    bad = TrainingBlock(goal_id="10k", summary="", weeks=[
        BlockWeek(week_start=(mon + timedelta(weeks=i)).isoformat(), phase="build", target_load=200 + 40 * i, focus="", key_sessions=[])
        for i in range(5)])
    errs = " | ".join(check_block(bad, profile, mon, 5, 200))
    assert "more than 10% above" in errs and "without a recovery week" in errs

    monkeypatch.setattr(service, "DATA", tmp_path)
    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    app = App(str(EXAMPLE), demo=True)
    r = app.post_block({"goal_id": "cat-up", "weeks": 8})
    assert r["block"]["goal_id"] == "cat-up" and len(r["block"]["weeks"]) == 8
    assert (tmp_path / "demo-block.json").exists() and not (tmp_path / "block.json").exists()
    start = date.fromisoformat(r["block"]["weeks"][0]["week_start"])
    target = r["block"]["weeks"][0]["target_load"]
    p = app.post_plan({"start": start.isoformat(), "days": 7})
    assert p["errors"] == [] and p["total_load"] <= target * 1.1  # the week follows the block's target
    with pytest.raises(ValueError):
        app.post_block({"goal_id": "nope", "weeks": 8})
    assert app.post_block({"clear": True})["block"] is None


def test_unplanned_detection(profile):
    from coach_mike import sync

    planned = [ride("2027-01-05")]  # 60 easy minutes
    act = lambda **kw: {"date": "2027-01-05", "sport": "ride", "type": "VirtualRide", "name": "Zwift", "minutes": 60,
                        "load": planned[0].load, **kw}
    assert sync.is_planned_session(act(), planned)
    assert not sync.is_planned_session(act(name="Race: Zwift Racing League"), planned)
    assert not sync.is_planned_session(act(date="2027-01-06"), planned)
    assert not sync.is_planned_session(act(minutes=150, load=160), planned)
    assert not sync.matters(act(minutes=10)) and not sync.matters(act(type="Walk", load=None))


def test_rule_revision_drops_covered_session_and_eases_the_next_day(profile):
    from coach_mike import sync

    current = WeekPlan(summary="", workouts=[intervals_ride("2027-01-05"), ride("2027-01-07"), ride("2027-01-09")])
    race = {"date": "2027-01-04", "sport": "ride", "type": "VirtualRide", "name": "Zwift race", "minutes": 60, "load": 70}
    start = date(2027, 1, 5)
    done = sync.done_before([race], start, 5, date(2027, 1, 4))
    assert done.load == 70 and done.hard_days == {date(2027, 1, 4)}
    plan, errs = sync.rule_revision(current, [race], profile, start, 5, 300, done)
    assert errs == []
    assert [w.date for w in plan.workouts] == ["2027-01-07", "2027-01-09"]  # the race covered the VO2 session
    assert "covered VO2" in plan.summary

    long_window = sync.done_before([race], start, 9, date(2027, 1, 4))
    assert long_window.load == 70 and long_window.span == 10  # a window over a week still counts it

    easy = {**race, "name": "Extra spin", "load": 30}
    plan, errs = sync.rule_revision(current, [easy], profile, start, 5, 100, sync.done_before([easy], start, 5, date(2027, 1, 4)))
    assert errs == [] and sum(w.load for w in plan.workouts) <= 150 - 30  # counted as extra load


def test_sync_revises_the_calendar_after_an_unplanned_race(monkeypatch, tmp_path):
    from coach_mike import service
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(service, "DATA", tmp_path)
    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    app = App(str(EXAMPLE), demo=True)
    app.post_manager({"manage": True})
    assert app.sync() is None  # first look only notes what's already there
    before = service.load_sent(True)
    assert before

    history = app.ic.activities
    big = {"id": "r1", "start_date_local": f"{date.today()}T10:00:00", "type": "VirtualRide", "name": "Zwift race",
           "moving_time": 3 * 3600, "distance": 90000, "icu_training_load": 250}
    app.ic.activities = lambda a, b: history(a, b) + [big]

    def broken(*a, **kw):
        raise ValueError("offline")

    send = app._send
    app._send = broken
    with pytest.raises(ValueError):
        app.sync()
    app._send = send

    msg = app.sync()  # tried again after the failure
    assert "Zwift race" in msg
    after = service.load_sent(True)
    assert sum(w.load for w in after) < sum(w.load for w in before)
    ours = [e for e in app.ic._events if str(e.get("external_id", "")).startswith("coach-mike:")]
    assert sorted(e["name"] for e in ours) == sorted(w.name for w in after)
    assert app.sync() is None  # each activity is judged once


def test_coach_is_told_about_unplanned_training(profile):
    from coach_mike.coach import Snapshot
    from coach_mike.rules import Done

    seen = {}

    def parse(**kw):
        seen["user"] = kw["messages"][0]["content"]
        return SimpleNamespace(stop_reason="end_turn", parsed_output=WeekPlan(summary="", workouts=[]))

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    Coach(profile, client=fake).plan(Snapshot(MON, [], {}, recent_load=200), MON, 4,
                                     current=WeekPlan(summary="", workouts=[ride("2027-01-05")]),
                                     unplanned=[{"name": "Zwift race"}], done=Done(load=100))
    assert "wasn't planned" in seen["user"] and "Zwift race" in seen["user"]
    assert '"load_cap_for_window": 120' in seen["user"]


def test_schema_file_is_up_to_date():
    import json

    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == schema(), (
        "profiles/profile.schema.json is stale: run  python -c \"from coach_mike.config import write_schema; write_schema()\""
    )
