"""Small Intervals.icu API client (API-key auth).

Auth: HTTP basic with username "API_KEY" and the key as password; athlete id "0"
means the athlete that owns the key. Docs: https://intervals.icu/api/v1/docs
"""

from __future__ import annotations

import gzip
from datetime import date
from typing import Any

import requests

from . import __version__

BASE = "https://intervals.icu/api/v1"
TAG = "coach-mike:"  # prefix of external_id on every event Coach Mike creates


class IntervalsError(RuntimeError):
    pass


SPORT_OF_TYPE = {
    "Ride": "ride", "VirtualRide": "ride", "GravelRide": "ride", "MountainBikeRide": "ride", "EBikeRide": "ride",
    "Run": "run", "VirtualRun": "run", "TrailRun": "run",
    "Swim": "swim", "OpenWaterSwim": "swim",
    "WeightTraining": "strength",
}


class IntervalsClient:
    def __init__(self, api_key: str, athlete_id: str = "0", session: requests.Session | None = None):
        self.athlete_id = athlete_id
        self.s = session or requests.Session()
        self.s.auth = ("API_KEY", api_key)
        # Intervals.icu sits behind Cloudflare, which can challenge default library user agents.
        self.s.headers["User-Agent"] = f"coach-mike/{__version__}"

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        url = f"{BASE}/athlete/{self.athlete_id}{path}"
        r = self.s.request(method, url, timeout=30, **kw)
        if r.status_code == 401 or r.status_code == 403:
            raise IntervalsError("Intervals.icu refused the API key. Check that you copied the whole key.")
        if r.status_code == 429:
            raise IntervalsError(f"Intervals.icu rate limit hit; retry after {r.headers.get('Retry-After', '?')}s.")
        if not r.ok:
            raise IntervalsError(f"{method} {path} failed: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    # --- reading ---------------------------------------------------------
    def athlete(self) -> dict:
        """The athlete's profile with sportSettings (FTP, LTHR, max HR, threshold pace per sport)."""
        return self._req("GET", "") or {}

    def activities(self, oldest: date, newest: date) -> list[dict]:
        return self._req("GET", "/activities", params={"oldest": oldest.isoformat(), "newest": newest.isoformat()}) or []

    def wellness(self, oldest: date, newest: date) -> list[dict]:
        return self._req("GET", "/wellness", params={"oldest": oldest.isoformat(), "newest": newest.isoformat()}) or []

    def activity_file(self, activity_id: str) -> bytes | None:
        """The file an activity was uploaded as (unzipped), or None if Intervals.icu won't share it."""
        r = self.s.request("GET", f"{BASE}/activity/{activity_id}/file", timeout=60)
        if r.status_code == 429:
            raise IntervalsError(f"Intervals.icu rate limit hit; retry after {r.headers.get('Retry-After', '?')}s.")
        if not r.ok or not r.content:
            return None
        return gzip.decompress(r.content) if r.content[:2] == b"\x1f\x8b" else r.content

    def events(self, oldest: date, newest: date, category: str | None = None) -> list[dict]:
        params = {"oldest": oldest.isoformat(), "newest": newest.isoformat()}
        if category:
            params["category"] = category
        return self._req("GET", "/events", params=params) or []

    # --- writing ---------------------------------------------------------
    def create_events(self, events: list[dict]) -> list[dict]:
        return self._req(
            "POST", "/events/bulk",
            params={"upsert": "false", "upsertOnUid": "false", "updatePlanApplied": "false"},
            json=events,
        ) or []

    def delete_event(self, event_id: int | str) -> None:
        self._req("DELETE", f"/events/{event_id}")

    def delete_our_workouts(self, oldest: date, newest: date) -> int:
        """Delete only workouts Coach Mike created in the range; leave everything else alone."""
        n = 0
        for e in self.events(oldest, newest, category="WORKOUT"):
            if str(e.get("external_id") or "").startswith(TAG):
                self.delete_event(e["id"])
                n += 1
        return n


def summarize_activity(a: dict) -> dict:
    """The fields the coach needs, in a compact form."""
    return {
        "date": str(a.get("start_date_local", ""))[:10],
        "sport": SPORT_OF_TYPE.get(a.get("type", ""), (a.get("type") or "other").lower()),
        "type": a.get("type"),
        "name": a.get("name"),
        "minutes": round((a.get("moving_time") or 0) / 60),
        "km": round((a.get("distance") or 0) / 1000, 1),
        "load": a.get("icu_training_load"),
        "avg_hr": a.get("average_heartrate"),
    }


def _pace(seconds: float) -> str:
    m, s = divmod(round(seconds), 60)
    return f"{m}:{s:02d}"


def athlete_metrics(a: dict) -> dict:
    """Pull the numbers the coach needs out of GET /athlete/{id}. Missing values are left out.

    threshold_pace is treated as metres per second (Intervals.icu's internal unit for pace);
    values outside a sane range are ignored rather than guessed.
    """
    if not isinstance(a, dict):
        return {}
    out: dict = {}
    w = a.get("icu_weight") or a.get("weight")
    if w:
        out["weight_kg"] = round(float(w), 1)
    h = a.get("height")
    if h:
        h = float(h)
        # Intervals.icu stores metres (e.g. 1.83) even when height_units says CM; FEET means feet.
        cm = h * 30.48 if a.get("height_units") == "FEET" else h * 100 if h < 3 else h
        if 100 <= cm <= 250:
            out["height_cm"] = round(cm)
    if a.get("icu_resting_hr"):
        out["resting_hr_bpm"] = int(a["icu_resting_hr"])
    for ss in a.get("sportSettings") or []:
        types = set(ss.get("types") or [])
        if types & {"Ride", "VirtualRide"}:
            if ss.get("ftp"):
                out["ftp_w"] = int(ss["ftp"])
            if ss.get("indoor_ftp"):
                out["indoor_ftp_w"] = int(ss["indoor_ftp"])
            if ss.get("lthr"):
                out["lthr_bpm"] = int(ss["lthr"])
            if ss.get("max_hr"):
                out["max_hr_bpm"] = int(ss["max_hr"])
        elif types & {"Run", "VirtualRun"}:
            v = ss.get("threshold_pace")
            if v and 1.5 <= v <= 7:  # m/s: about 11:00 to 2:20 per km
                out["run_threshold_pace"] = _pace(1000 / v)
            if ss.get("lthr"):
                out["run_lthr_bpm"] = int(ss["lthr"])
        elif types & {"Swim", "OpenWaterSwim"}:
            v = ss.get("threshold_pace")
            if v and 0.4 <= v <= 2.5:  # m/s: about 4:10 to 0:40 per 100 m
                out["swim_threshold_pace"] = _pace(100 / v)
    return out


def is_ours(event: dict) -> bool:
    return str(event.get("external_id") or "").startswith(TAG)
