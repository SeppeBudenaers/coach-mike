"""The dashboard and the Discord bot use the same files at the same time."""
import json
import threading

import pytest

from coach_mike import files
from coach_mike import settings as st


def together(*jobs):
    wrong = []

    def run(job):
        try:
            job()
        except Exception as e:
            wrong.append(e)
    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not wrong, wrong[0]


def test_reading_while_someone_else_writes(tmp_path):
    f = tmp_path / "chat.json"
    files.write(f, "{}")
    together(lambda: [files.write(f, json.dumps({"n": "x" * 20000}), safe=False) for _ in range(150)],
             *[lambda: [json.loads(files.read(f)) for _ in range(300)]] * 3)
    assert [x.name for x in tmp_path.iterdir()] == ["chat.json"]


def test_two_changes_at_once_both_count(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    st.save({"engine": "rules"})

    def change(who):
        for i in range(40):
            with st.changing() as s:
                s[f"{who}{i}"] = i
    together(lambda: change("bot"), lambda: change("web"))
    assert len(st.load()) == 81 and st.load()["engine"] == "rules"


def test_a_failed_change_saves_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    st.save({"engine": "rules"})
    with pytest.raises(ValueError):
        with st.changing() as s:
            s["engine"] = "broken"
            raise ValueError
    assert st.load() == {"engine": "rules"}


def test_a_virus_scanner_that_holds_the_file_for_a_moment(tmp_path, monkeypatch):
    f, real, tries = tmp_path / "a.json", type(tmp_path).replace, []

    def busy(self, target):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        return real(self, target)
    monkeypatch.setattr(type(tmp_path), "replace", busy)
    files.write(f, "ok")
    assert files.read(f) == "ok" and len(tries) == 3
