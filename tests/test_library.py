from datetime import date, datetime, timedelta

import pytest

from coach_mike import library


@pytest.fixture(autouse=True)
def folder(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "LIB", tmp_path / "library")
    monkeypatch.setattr(library, "REMOTE", tmp_path / "intervals.json")
    return tmp_path


def fake_fit(monkeypatch, records, session):
    monkeypatch.setattr(library, "read_fit", lambda data: (records, session))
    return library.parse_activity(b"")


T0 = int(datetime(2027, 1, 4, 18).timestamp())


def make_ride(monkeypatch, watts=200, minutes=60, hr=150, t0=T0):
    rec = [(t0 + i, watts, hr, 90, i * 8.0, 10.0, False) for i in range(minutes * 60)]
    return fake_fit(monkeypatch, rec, {"sport": "cycling", "total_timer_time": minutes * 60, "total_ascent": 100})


def test_ride_summary_and_best_efforts(monkeypatch):
    a = make_ride(monkeypatch)
    assert a["sport"] == "ride" and a["indoor"] and a["power"] == a["np"] == 200
    assert a["best"][library.DURATIONS.index(1200)] == 200 and a["best"][library.DURATIONS.index(5400)] == 0
    assert a["drift"] == 0 and a["hr_at"]["200"][0] == 150
    assert len(a["trace"]["power"]) == 720


def test_short_gaps_are_bridged_and_long_ones_are_stops(monkeypatch):
    rec = [(T0 + i, 200, None, None, None, None, False) for i in range(600) if not 100 <= i < 102 and not 300 <= i < 400]
    a = fake_fit(monkeypatch, rec, {"sport": "cycling"})
    p = a["trace"]["power"]
    assert p[20] == 200 and p[70] == 0


def test_fastest_kilometre_and_gps_jumps(monkeypatch):
    rec = [(T0 + i, None, 160, None, i * 3.0, None, True) for i in range(1200)]
    a = fake_fit(monkeypatch, rec, {"sport": "running", "total_timer_time": 1200, "total_distance": 3597})
    assert a["run_best"]["1000"] == 334 and "5000" not in a["run_best"]
    jump = [(T0, None, None, None, 0.0, None, True), (T0 + 10, None, None, None, 1000.0, None, True)]
    assert fake_fit(monkeypatch, jump, {"sport": "running"})["run_best"] == {}


def test_duplicates_and_intervals_details(monkeypatch):
    known = []
    assert library.add(make_ride(monkeypatch), known)
    assert not library.add(make_ride(monkeypatch, t0=T0 + 30), known)  # same ride from another app
    library._write(library.REMOTE, {"activities": [
        {"id": "i1", "start_date_local": "2027-01-04T18:00:20", "type": "VirtualRide", "name": "Zwift race",
         "moving_time": 3600, "icu_training_load": 77, "icu_ftp": 210},
        {"id": "i2", "start_date_local": "2027-01-05T07:00:00", "type": "Swim", "name": "Pool", "moving_time": 1800, "distance": 1000}]})
    d = library.dataset(today=date(2027, 1, 6))
    ride, swim = d["activities"]
    assert (ride["name"], ride["load"], ride["ftp"]) == ("Zwift race", 77, 210)
    assert ride["zones"][4 - 1] == 3600 and "watts" not in ride and "trace" not in ride  # 205 W of 210 W: threshold
    assert swim["id"] == "iv-i2" and swim["sport"] == "swim" and swim["km"] == 1.0
    assert d["days"]["load"] == [77, swim["load"], 0]


def test_ftp_is_estimated_until_one_is_known(monkeypatch):
    library.add(make_ride(monkeypatch), [])
    a = library.dataset(today=date(2027, 1, 4))["activities"][0]
    assert a["ftp"] == 190 and a["load"] == round((200 / 190) ** 2 * 100)


def test_acwr_needs_four_weeks():
    acts = [{"start": (date(2027, 1, 1) + timedelta(days=i)).isoformat(), "load": 50} for i in range(28)]
    d = library._daily(acts, date(2027, 1, 28))
    assert d["acwr"][26] is None and d["acwr"][27] == 1.0


def test_sync_only_reads_and_downloads_new_files(monkeypatch):
    a = make_ride(monkeypatch)
    monkeypatch.setattr(library, "parse_activity", lambda data, name="": dict(a) if data == b"fit" else None)

    class Fake:
        calls = []

        def activities(self, *_):
            return [{"id": "i1", "start_date_local": "2027-01-04T18:00:00", "type": "Ride", "moving_time": 3600},
                    {"id": "i2", "start_date_local": "2027-01-05T18:00:00", "type": "Run", "moving_time": 1800}]

        def athlete(self):
            return {"icu_weight": 70}

        def wellness(self, *_):
            return [{"id": "2027-01-04", "weight": 70.04}]

        def activity_file(self, aid):
            self.calls.append(aid)
            return b"fit" if aid == "i1" else None

    ic = Fake()
    assert library.sync(ic, date(2027, 1, 6))["new"] == 1
    assert library.sync(ic, date(2027, 1, 6))["new"] == 0
    assert ic.calls == ["i1", "i2"]  # not asked for again
    assert library.dataset(today=date(2027, 1, 6))["weights"] == {"2027-01-04": 70.0}


def test_activity_id_cannot_leave_the_folder():
    with pytest.raises(ValueError):
        library.activity("../settings")


def test_hand_logged_swim_uses_the_session_summary(monkeypatch):
    monkeypatch.setattr(library, "read_fit", lambda data: ([], {
        "sport": "swimming", "start_time": datetime.fromtimestamp(T0), "total_elapsed_time": 3600.0,
        "enhanced_avg_speed": 0.35, "training_stress_score": 7.0}))
    a = library.parse_activity(b"", "export/123_Morning_Swim.fit")
    assert (a["name"], a["seconds"], a["km"], a["file_load"]) == ("Morning Swim", 3600, 1.26, 7)
    assert library._title("2027-01-04-18-00-00.fit") is None


def test_settings_show_overrides_next_to_intervals_numbers(monkeypatch, tmp_path):
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    library._write(library.REMOTE, {"numbers": {"ftp_w": 210, "height_cm": 180}})
    app = App(str(tmp_path / "me.json"), demo=None)
    p = app.get_profile({})["profile"]
    p["athlete"].update(name="Sam", ftp_w=220)
    app.put_profile(p)
    out = app.get_library({})
    assert out["athlete"] == "Sam" and out["numbers"]["ftp_w"] == 220 and out["numbers"]["height_cm"] == 180
    assert out["intervals_numbers"]["ftp_w"] == 210


def test_page_layouts_are_saved_checked_and_reset(monkeypatch, tmp_path):
    from coach_mike import settings
    from coach_mike.web import App

    saved = {"markers": [{"date": "2027-01-01", "label": "New trainer"}]}
    monkeypatch.setattr(settings, "load", lambda: dict(saved))
    monkeypatch.setattr(settings, "save", saved.update)
    app = App(str(tmp_path / "me.json"), demo=None)
    items = [["bike.curve", "full"], ["overview.form", "quarter"], ["overview.form", "half"]]
    assert app.put_layout({"page": "bike", "items": items})["layout"]["bike"] == [["bike.curve", "full"], ["overview.form", "half"]]
    assert app.get_library({})["layout"]["bike"][0][0] == "bike.curve"
    for bad in ({"page": "goals", "items": []}, {"page": "bike", "items": [["<b>", "full"]]}, {"page": "bike", "items": [["bike.curve", "huge"]]}, {"page": "bike", "items": "x"}):
        with pytest.raises(ValueError):
            app.put_layout(bad)
    assert app.put_layout({"page": "swim", "items": []})["layout"]["swim"] == []  # an empty page is allowed
    assert "bike" not in app.put_layout({"page": "bike", "items": None})["layout"]
    assert saved["markers"]


def test_dashboard_shows_demo_data_until_you_add_your_own(monkeypatch, tmp_path):
    from coach_mike import settings as st
    from coach_mike.web import App

    monkeypatch.setattr(st, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.delenv("INTERVALS_API_KEY", raising=False)
    app = App(str(tmp_path / "me.json"), demo=None)
    d = app.get_library({})
    assert d["demo"] and {"swim", "ride", "run"} <= {a["sport"] for a in d["activities"]}
    assert all(a["start"][:10] < d["today"] for a in d["activities"])
    ride = next(a for a in d["activities"] if a["sport"] == "ride")
    assert app.get_activity({"id": ride["id"]})["trace"]["power"]
    assert library.empty()  # nothing made up ends up in your library

    library.add(make_ride(monkeypatch), [])
    d = app.get_library({})
    assert not d["demo"] and len(d["activities"]) == 1
