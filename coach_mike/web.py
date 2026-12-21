"""The local web app: a small JSON API plus one page, served on this computer only (127.0.0.1)."""

from __future__ import annotations

import json
import threading
import traceback
import webbrowser
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import ValidationError

from . import service
from .config import Profile, default_profile_path, load_profile
from .workouts import WeekPlan

STATIC = Path(__file__).parent / "static"
EXAMPLE = Path("profiles/example.json")


class App:
    def __init__(self, profile_path: str | None, demo: bool):
        self.demo = demo
        path = Path(profile_path) if profile_path else default_profile_path()
        if not path.exists() and demo:
            path = EXAMPLE
        self.path = path
        self.profile = load_profile(path)
        self.plan: WeekPlan | None = None
        self.lock = threading.Lock()
        self._ic = None
        self._coach = None

    @property
    def ic(self):
        if self._ic is None:
            if self.demo:
                from .demo import FakeIntervals

                self._ic = FakeIntervals(self.profile)
            else:
                from .intervals import IntervalsClient

                self._ic = IntervalsClient(self.profile.api_key(), self.profile.intervals.athlete_id)
        return self._ic

    @property
    def coach(self):
        if self._coach is None:
            if self.demo:
                from .demo import DemoCoach

                self._coach = DemoCoach(self.profile)
            else:
                from .coach import Coach

                self._coach = Coach(self.profile)
        return self._coach

    def can_save_profile(self) -> bool:
        return self.path.resolve() != EXAMPLE.resolve()

    # --- API ----------------------------------------------------------------
    def get_status(self, _body) -> dict:
        s = service.status(self.profile, self.ic)
        s.update(demo=self.demo, profile_file=str(self.path), plan_model=self.profile.models.plan)
        return s

    def get_profile(self, _body) -> dict:
        return {"profile": self.profile.model_dump(), "can_save": self.can_save_profile()}

    def put_profile(self, body) -> dict:
        new = Profile.model_validate(body)
        if self.can_save_profile():
            data = {"$schema": "./profile.schema.json", **new.model_dump(exclude_none=True)}
            self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.profile = new
        self._coach = None
        if self.demo and self._ic is not None:
            self._ic.profile = new
        return {"saved": self.can_save_profile(), "warnings": new.warnings()}

    def post_plan(self, body) -> dict:
        start = date.fromisoformat(body.get("start") or service.next_monday(date.today()).isoformat())
        days = int(body.get("days") or 7)
        if start < date.today():
            raise ValueError("Can't plan in the past.")
        if not 1 <= days <= 14:
            raise ValueError("Plan between 1 and 14 days.")
        plan, errs, _ = service.make_plan(self.profile, self.ic, start, days, coach=self.coach)
        self.plan, self.window = plan, (start, days)
        return service.plan_view(plan, errs)

    def post_push(self, _body) -> dict:
        if not self.plan:
            raise ValueError("Make a plan first.")
        from .rules import check_plan

        # Check again right before sending: the profile may have changed since planning.
        start, days = self.window
        recent = service.gather(self.ic, date.today(), start, start + timedelta(days=days - 1)).recent_load
        if check_plan(self.plan, self.profile, start, days, recent):
            raise ValueError("This plan breaks the safety rules, so it wasn't sent.")
        pushed, replaced = service.push(self.ic, self.plan)
        return {"pushed": pushed, "replaced": replaced, "demo": self.demo}

    def post_today(self, _body) -> dict:
        today = date.today()
        snap = service.gather(self.ic, today, today - timedelta(days=1), today + timedelta(days=1))
        return {"message": self.coach.today(snap)}


ROUTES = {
    ("GET", "/api/status"): App.get_status,
    ("GET", "/api/profile"): App.get_profile,
    ("PUT", "/api/profile"): App.put_profile,
    ("POST", "/api/plan"): App.post_plan,
    ("POST", "/api/push"): App.post_push,
    ("POST", "/api/today"): App.post_today,
}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _handle(self, method: str) -> None:
            path = self.path.split("?")[0]
            fn = ROUTES.get((method, path))
            if fn:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                    with app.lock:
                        self._json(200, fn(app, body))
                except ValidationError as e:
                    msgs = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]
                    self._json(400, {"error": "; ".join(msgs)})
                except (ValueError, SystemExit) as e:
                    self._json(400, {"error": str(e)})
                except Exception as e:
                    traceback.print_exc()
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})
                return
            if method != "GET":
                return self._json(404, {"error": "not found"})
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / name).resolve()
            if STATIC.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

    return Handler


def serve(profile_path: str | None, port: int = 8765, demo: bool = False, open_browser: bool = True) -> None:
    app = App(profile_path, demo)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{port}/"
    print(f"Coach Mike is running at {url}" + ("  (demo mode: made-up data)" if demo else ""))
    print("Only this computer can open it. Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
