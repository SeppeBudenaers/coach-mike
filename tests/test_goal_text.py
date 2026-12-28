from datetime import date

import pytest

from coach_mike import goal_text as t
from coach_mike.goals import KINDS

TODAY = date(2026, 12, 28)


@pytest.mark.parametrize("text, title, when", [
    ("I want to run a sub 50 10k by June", "Run 10K under 50:00", "2027-06"),
    ("alpe du zwift under an hour", "Alpe du Zwift under 1:00:00", None),
    ("Alpe sub 60", "Alpe du Zwift under 1:00:00", None),
    ("ftp of 280", "FTP of 280 W", None),
    ("ftp 4 w/kg by next summer", "FTP of 4 W/kg", "2027 summer"),
    ("get to 79kg", "Reach 79 kg", None),
    ("lose 5 kg", "Reach 79 kg", None),
    ("marathon in 3:30", "Run a marathon under 3:30:00", None),
    ("half marathon under 1:45 on 12 May 2027", "Run a half marathon under 1:45:00", "2027-05-12"),
    ("swim 1500m in 30 min", "Swim 1500 m under 30:00", None),
    ("swim 2km a week", "Swim 2,000 m a week", None),
    ("finish a 70.3 in 2028", "Finish a 70.3", "2028"),
    ("olympic triathlon sub 2:30", "Olympic triathlon under 2:30:00", None),
    ("ironman under 12 hours", "Full-distance triathlon under 12:00:00", None),
    ("ride 100 km a week", "Ride 100 km a week", None),
    ("from cat C to cat B", "Reach Zwift category B", None),
    ("sportive of 120 km with 1800m climbing in july", "Finish a 120 km sportive", "2027-07"),
    ("10k steps a day", "10,000 steps a day", None),
    ("climb 10.000 m a month", "Climb 10,000 m a month", None),
    ("run 5k at 5:30/km", "Run 5K at 5:30 per km", None),
    ("train 5 times a week", "Train 5 times a week", None),
    ("15% body fat", "Reach 15% body fat", None),
])
def test_goals_in_your_own_words(text, title, when):
    g = t.read(text, 84.0, TODAY)
    assert g["title"] == title and g.get("date") == when


def test_an_unfinished_goal_leaves_the_gap_open():
    assert "time_s" not in t.read("I want a faster 10k", 80, TODAY)
    assert t.read("lose weight", 80, TODAY)["kind"] == "weight"
    assert t.read("my ride was tough", 80, TODAY) is None


@pytest.mark.parametrize("text, yes", [("I want to get faster", True), ("sub 20 5k", True), ("marathon in 3:30", True), ("I ran 10k today", False),
                                       ("was 10k in 50 min good?", False), ("thanks coach", False)])
def test_setting_a_goal_or_just_talking(text, yes):
    assert t.wants_goal(text) is yes


@pytest.mark.parametrize("text, when", [("12 May 2027", "2027-05-12"), ("june", "2027-06"), ("2027-02-30", None), ("in 12 weeks", "2027-03-22"),
                                        ("spring", "2027 spring"), ("may I ask", None), ("31 june", "2027-06"), ("Summer 2028", "2028 summer"), ("2028", "2028")])
def test_dates(text, when):
    assert t.read_when(text, TODAY) == when


def test_times_and_numbers():
    marathon = {"kind": "run_time", "distance": "marathon"}
    field = KINDS["run_time"]["fields"][1]
    assert [t.read_time(x, marathon, field) for x in ("3:30", "3h30", "210 min", "3:30:00", "210", "soon")] == [12600] * 5 + [None]
    assert t.read_time("50:00", {"kind": "run_time", "distance": "10k"}, field) == 3000
    assert [t.read_number(x) for x in ("10,000", "10.000", "7,5", "2.5")] == [10000, 10000, 7.5, 2.5] and t.read_number("2.625", 30) == 2.625
    assert t.when_label("2027-06") == "June 2027" and t.when_label("2027 summer") == "Summer 2027" and t.when_label(None) == ""


def test_claude_sees_every_kind_and_choice():
    text = t.catalogue_text()
    assert all(f"- {k} (" in text for k in KINDS) and "alpe (Alpe du Zwift, 12.2 km, 1036 m up)" in text
