from datetime import date, timedelta

import pytest

from coach_mike import goals as g
from coach_mike import library
from coach_mike.config import Goal, Profile, load_profile

TODAY = date(2027, 1, 31)


def act(sport, days_ago, km, seconds, **more):
    d = TODAY - timedelta(days=days_ago)
    return {"sport": sport, "start": d.isoformat() + "T10:00:00", "ts": d.toordinal() * 86400, "km": km,
            "seconds": seconds, "climb": 0, "indoor": False, **more}


def data(acts=(), ftp=225, kg=80.0, **more):
    return {"today": TODAY.isoformat(), "activities": list(acts), "durations": library.DURATIONS,
            "numbers": {"ftp_w": ftp, "weight_kg": kg}, "weights": {}, **more}


def goal(**k):
    return g.tidy({"id": "x", **k})


def check(k, d=None, others=()):
    x = goal(**k)
    return g.evaluate(x, d or data(), [x, *others])


# Published climb times (zwiftinsider.com/alpe-estimates): W/kg and minutes up Alpe du Zwift
@pytest.mark.parametrize("wkg, minutes", [(2, 90), (2.5, 75), (3, 62), (3.5, 55), (4, 49), (4.5, 44), (5, 40)])
def test_alpe_matches_published_times(wkg, minutes):
    assert g.climb_watts(12.2, 1036, minutes * 60, 75, zwift=True) / 75 == pytest.approx(wkg, rel=0.06)


def test_sub_60_alpe_becomes_an_hour_of_power_at_both_weights():
    out = check({"kind": "zwift_climb", "climb": "alpe", "time_s": 3600}, others=[{"type": "body_weight", "target_kg": 75}])
    now, then = out["needs"]
    assert "80 kg" in now[0] and "75 kg" in then[0]
    watts = [int(r[1].split(" W")[0]) for r in (now, then)]
    assert 245 <= watts[0] <= 265 and watts[1] < watts[0]
    assert 0.8 < out["progress"] < 1
    # and the estimated time today agrees with it: slower than an hour, faster when lighter
    assert g.climb_time(12.2, 1036, 225, 80, True) > g.climb_time(12.2, 1036, 225, 75, True) > 3600
    assert g.climb_time(12.2, 1036, watts[0], 80, True) == pytest.approx(3600, rel=0.01)


def test_changing_the_target_weight_changes_the_goal():
    def watts(kg):
        return check({"kind": "zwift_category", "category": "B", "system": "wkg"}, others=[{"type": "body_weight", "target_kg": kg}])["needs"][1][1]
    assert watts(75) == "252 W, 3.36 W/kg" and watts(70) == "235 W, 3.36 W/kg"


def test_light_riders_still_need_the_minimum_watts():
    assert check({"kind": "zwift_category", "category": "B", "system": "wkg"}, data(kg=50))["needs"][0][1].startswith("200 W")


def test_running_goals():
    out = check({"kind": "run_pace", "distance": "10k", "pace_s": 360}, data([act("run", 10, 5, 1800, run_best={"5000": 1800})]))
    assert out["title"] == "Run 10K at 6:00 per km" and out["needs"][0][2] == "1:00:00 over 10 km"
    assert out["progress"] == pytest.approx(3600 / (1800 * 2 ** 1.06), abs=0.001)
    assert check({"kind": "run_time", "distance": "10k", "time_s": 3600})["progress"] is None  # no runs yet


def test_one_fast_kilometre_does_not_predict_a_10k():
    runs = [act("run", 10, 5, 1950, run_best={"1000": 260, "5000": 1950})]
    now = check({"kind": "run_pace", "distance": "10k", "pace_s": 360}, data(runs))["now"][0]
    assert "From 5 km" in now[2]


def test_totals_and_single_sessions():
    rides = [act("ride", 3, 50, 7200, indoor=True), act("ride", 20, 60, 7200)]
    assert check({"kind": "ride_distance", "km": 100, "period": "week"}, data(rides))["progress"] == 0.5
    assert check({"kind": "ride_distance", "km": 220, "period": "month"}, data(rides))["progress"] == 0.5
    assert check({"kind": "zwift_distance", "km": 100, "period": "once"}, data(rides))["progress"] == 0.5
    swim = check({"kind": "swim_distance", "metres": 2000, "period": "once"}, data([act("swim", 5, 1.0, 1500)]))
    assert swim["progress"] == 0.5
    assert check({"kind": "swim_distance", "metres": 200, "stroke": "fly"}, data([act("swim", 5, 1.0, 1500)]))["progress"] is None


def test_zwift_racing_goals():
    names = ["Zwift - Race: Club Ladder 1", "Zwift - TTT: WTRL", "Zwift - The Pre-Race Warm-up", "More Z2 for the TTT"]
    rides = [act("ride", 40, 30, 3000, name="Zwift - TT: Loop")] + [act("ride", 5, 30, 3000, name=n) for n in names]
    out = check({"kind": "zwift_races", "count": 4, "period": "month"}, data(rides))
    assert out["title"] == "4 Zwift races a month" and out["progress"] == 0.5
    none = check({"kind": "zwift_podiums", "count": 5, "podiums_now": 0})
    assert none["progress"] == 0 and none["needs"][0][1] == "5 podiums"


def test_racing_score_sets_the_category():
    d = data()
    d["numbers"]["zwift_score"] = 390
    b = check({"kind": "zwift_category", "category": "B"}, d)  # Racing Score is the default
    assert b["progress"] == 0.75 and b["needs"][0] == ["Racing Score", "520", "130 points to go"]
    assert b["needs"][1][1] == "269 W, 3.36 W/kg"
    s = check({"kind": "zwift_score", "score": 520}, d)
    assert s["progress"] == 0.75 and "category C now, and B at 520" in s["note"]
    d["numbers"]["zwift_score"] = 90
    low = check({"kind": "zwift_category", "category": "D"}, d)
    assert low["progress"] == 0.5 and len(low["needs"]) == 1
    assert "category E now, and D at 180" in check({"kind": "zwift_score", "score": 180}, d)["note"]
    assert "lowest category" in check({"kind": "zwift_category", "category": "D", "system": "wkg"}, d)["note"]
    unknown = check({"kind": "zwift_category", "category": "B"})
    assert unknown["progress"] is None and "Fill in your Racing Score" in unknown["note"]


def test_triathlon_goals():
    acts = [act("swim", 5, 0.75, 1000), act("ride", 4, 20, 2400), act("run", 4, 5, 1800)]
    acts[2]["ts"] = acts[1]["ts"] + 2400 + 300
    assert check({"kind": "tri_finish", "distance": "sprint"}, data(acts))["progress"] == 1
    steps = check({"kind": "tri_steps", "distance": "half", "done": "sprint"}, data(acts))
    assert "Olympic" in steps["note"] and 1 / 3 < steps["progress"] < 2 / 3
    assert check({"kind": "tri_bricks", "count": 4}, data(acts))["progress"] == 0.25
    timed = check({"kind": "tri_time", "distance": "sprint", "time_s": 5400}, data(acts))
    total = sum(g._seconds(r[1]) for r in timed["needs"])
    assert total == pytest.approx(5400, abs=3)


def test_health_goals():
    d = data(weights={TODAY.isoformat(): 78.0}, body_fat={TODAY.isoformat(): 20.0}, steps={TODAY.isoformat(): 5000})
    w = check({"kind": "weight", "target_kg": 75, "current_kg": 81}, d)
    assert w["progress"] == 0.5 and "6 weeks" in w["needs"][0][2]
    assert check({"kind": "body_fat", "percent": 15}, d)["progress"] == 0.75
    assert check({"kind": "steps", "count": 10000}, d)["progress"] == 0.5
    assert check({"kind": "resting_hr", "bpm": 50}, d)["progress"] is None


SAMPLES = {"number": lambda f: (f["min"] + f["max"]) / 2, "time": lambda f: 3000 if f["min"] < 3000 < f["max"] else 300}


@pytest.mark.parametrize("kind", g.KINDS)
@pytest.mark.parametrize("empty", [False, True])
def test_every_kind_works_with_and_without_data(kind, empty):
    fields = {f["key"]: SAMPLES[f["type"]](f) for f in g.KINDS[kind]["fields"] if f["type"] != "select"}
    d = data(ftp=None, kg=None) if empty else data([act("ride", 1, 40, 5000, best=[300] * len(library.DURATIONS)), act("run", 1, 5, 1800), act("swim", 1, 1, 1500)])
    out = check({"kind": kind, **fields}, d)
    assert out["title"] and not out["missing"] and (out["progress"] is None or 0 <= out["progress"] <= 1)
    blank = check({"kind": kind})
    assert blank["title"] and (blank["missing"] == [] or blank["progress"] is None)
    Goal.model_validate({"id": "x", "kind": kind, **fields})


def test_bad_values_are_refused():
    for bad in ({"kind": "nope"}, {"kind": "zwift_climb", "climb": "everest"}, {"kind": "weight", "target_kg": "abc"},
                {"kind": "weight", "target_kg": 5}, {"kind": "weight", "target_kg": float("nan")}):
        with pytest.raises(ValueError):
            goal(**bad)


def test_older_goals_are_carried_over():
    p = load_profile("profiles/example.json")
    kinds = {x.id: x.kind for x in p.goals}
    assert kinds["cat-up"] == "zwift_category" and kinds["weight"] == "weight" and kinds["swim"] == "swim_distance"
    assert kinds["10k"] == "run_time" and kinds["tri"] == "tri_steps" and kinds["holiday"] is None
    again = Profile.model_validate(p.model_dump())
    assert again == p
