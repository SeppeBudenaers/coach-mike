"""The whole Discord workflow, the way a new user goes through it: start everything, connect, chat, set a goal, restart, disconnect.

The shared bot and the dashboard run as real programs. Only Discord is a fake one, so this needs no account or keys.

    python tests/whole_workflow.py                 # with the code in this folder
    python tests/whole_workflow.py coach-mike      # inside a Docker image (on Linux)
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fake_discord import FakeDiscord  # noqa: E402

BOT, APP = 18766, 18765


class Program:
    """coach-mike with some options, in Docker or straight from this folder."""

    def __init__(self, name: str, image: str | None, args: list[str], env: dict):
        self.name, self.image, self.folder = f"coach-mike-test-{name}", image, Path(tempfile.mkdtemp())
        self.log = self.folder / "output.log"
        if image:
            options = [x for k, v in env.items() for x in ("-e", f"{k}={v}")]
            subprocess.run(["docker", "rm", "-fv", self.name], capture_output=True)
            subprocess.run(["docker", "run", "-d", "--init", "--network", "host", "--name", self.name, *options, image, "coach-mike", *args], check=True)
        else:
            clean = {k: v for k, v in os.environ.items() if k not in ("DISCORD_BOT_TOKEN", "DISCORD_LINK_KEY", "INTERVALS_API_KEY", "ANTHROPIC_API_KEY")}
            self.env = {**clean, "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", **env}
            self.command = [sys.executable, "-m", "coach_mike.cli", *args]
            self.start()

    def start(self) -> None:
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(self.command, cwd=self.folder, env=self.env, stdout=log, stderr=log)

    def restart(self) -> None:
        if self.image:
            subprocess.run(["docker", "restart", self.name], check=True, capture_output=True)
        else:
            self.process.kill()
            self.process.wait()
            self.start()

    def output(self) -> str:
        if self.image:
            r = subprocess.run(["docker", "logs", self.name], capture_output=True, text=True)
            return r.stdout + r.stderr
        return self.log.read_text(encoding="utf-8", errors="replace")

    def end(self) -> None:
        if self.image:
            subprocess.run(["docker", "rm", "-fv", self.name], capture_output=True)
        else:
            self.process.kill()
            self.process.wait()


def ask(path: str, body: dict | None = None, port: int = APP) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, {"Content-Type": "application/json"}, method="PUT" if data else "GET")
    with urllib.request.urlopen(r, timeout=10) as answer:
        return json.loads(answer.read())


async def until(what: str, test, seconds: float = 40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            found = await asyncio.to_thread(test)
        except OSError:
            found = None  # still starting
        if found:
            print(f"ok   {what}", flush=True)
            return found
        await asyncio.sleep(0.25)
    raise AssertionError(f"didn't happen: {what}")


async def main(image: str | None) -> None:
    programs = []
    async with FakeDiscord() as d:
        try:
            bot = Program("bot", image, ["relay", "--port", str(BOT)], {"DISCORD_BOT_TOKEN": "good-token", "RELAY_TEST_DISCORD": f"http://127.0.0.1:{d.port}"})
            programs.append(bot)
            await until("the shared bot starts", lambda: ask("/health", port=BOT)["discord"])
            app = Program("app", image, ["serve", "--no-browser", "--port", str(APP)], {"COACH_MIKE_SHARED_BOT": f"http://127.0.0.1:{BOT}"})
            programs.append(app)
            await until("the dashboard starts", lambda: ask("/api/library")["activities"])

            def discord() -> dict:
                return ask("/api/discord")

            async def says(text: str, expect: str) -> None:
                n = len(d.messages)
                await d.text(text)
                await until(f"'{text}' gets an answer", lambda: any(expect in m["content"] for m in list(d.messages.values())[n:]))

            await says("hello", "Connect Discord")
            await asyncio.to_thread(ask, "/api/settings", {"discord_connect": True})
            code = await until("Connect Discord shows a code", lambda: discord()["code"])
            await says(code, "this is our private chat")
            await until("the dashboard shows who's connected", lambda: discord()["linked"] == "Sam")
            await says("what are my goals", "goals")
            await d.text("10k under 50 minutes by June")
            await until("a goal by text becomes a card with a Save button",
                        lambda: any(c.get("label") == "Save goal" for m in list(d.messages.values()) for c in d.items(m)))
            for p in (bot, app):
                await asyncio.to_thread(p.restart)
            await until("still connected after a restart", lambda: discord()["state"] == "online" and discord()["linked"] == "Sam")
            await says("what are my goals", "goals")
            await asyncio.to_thread(ask, "/api/settings", {"discord_disconnect": True})
            assert not discord()["linked"] and not discord()["shared"]
            await says("hello again", "Connect Discord")
            print("ok   disconnecting forgets who you are")
            assert "what are my goals" not in bot.output(), "the shared bot logged a message"
            print("The whole workflow works.")
        except BaseException:
            for p in programs:
                print(f"--- {p.name}\n{p.output()[-3000:]}")
            raise
        finally:
            for p in programs:
                p.end()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
