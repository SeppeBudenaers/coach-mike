"""Reading and writing the files in data/ and profiles/, safely while the dashboard and the Discord bot run at the same time."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

LOCK = threading.RLock()  # hold it to read, change and save a file without anyone in between


def _patiently(do):
    """Windows refuses while another program, like a virus scanner or a backup, has the file open: try again for a moment."""
    for wait in (0.01, 0.03, 0.1, 0.3, 1):
        try:
            return do()
        except PermissionError:
            time.sleep(wait)
    return do()


def read(path: Path) -> str:
    with LOCK:
        return _patiently(lambda: path.read_text(encoding="utf-8"))


def write(path: Path, text: str, safe: bool = True) -> None:
    """All of it or nothing: whoever reads the file never sees half of it, and with safe also not after a power cut."""
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            if safe:
                f.flush()
                os.fsync(f.fileno())
        _patiently(lambda: tmp.replace(path))
