"""Small Intervals.icu API client (API-key auth).

Auth: HTTP basic with username "API_KEY" and the key as password; athlete id "0"
means the athlete that owns the key. Docs: https://intervals.icu/api/v1/docs
"""

from __future__ import annotations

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
        self.athlete = athlete_id
        self.s = session or requests.Session()
        self.s.auth = ("API_KEY", api_key)
        # Intervals.icu sits behind Cloudflare, which can challenge default library user agents.
        self.s.headers["User-Agent"] = f"coach-mike/{__version__}"

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        url = f"{BASE}/athlete/{self.athlete}{path}"
        r = self.s.request(method, url, timeout=30, **kw)
        if r.status_code == 401 or r.status_code == 403:
            raise IntervalsError("Intervals.icu refused the API key (check INTERVALS_API_KEY).")
        if r.status_code == 429:
            raise IntervalsError(f"Intervals.icu rate limit hit; retry after {r.headers.get('Retry-After', '?')}s.")
        if not r.ok:
            raise IntervalsError(f"{method} {path} failed: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    # --- reading ---------------------------------------------------------
    def activities(self, oldest: date, newest: date) -> list[dict]:
        return self._req("GET", "/activities", params={"oldest": oldest.isoformat(), "newest": newest.isoformat()}) or []

    def wellness(self, oldest: date, newest: date) -> list[dict]:
        return self._req("GET", "/wellness", params={"oldest": oldest.isoformat(), "newest": newest.isoformat()}) or []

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


def is_ours(event: dict) -> bool:
    return str(event.get("external_id") or "").startswith(TAG)
