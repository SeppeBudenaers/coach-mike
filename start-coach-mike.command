#!/bin/sh
# macOS / Linux: double-click (macOS) or run this file to start Coach Mike.
# The first start sets everything up (about a minute).
cd "$(dirname "$0")" || exit 1

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Coach Mike needs Python 3.10 or newer: https://www.python.org/downloads/"
  read -r _; exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First start: setting up Coach Mike. This takes about a minute..."
  "$PY" -m venv .venv || exit 1
fi
if ! cmp -s pyproject.toml .venv/installed-pyproject.toml; then
  echo "Installing Coach Mike..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -e . && cp pyproject.toml .venv/installed-pyproject.toml || exit 1
fi

exec .venv/bin/python -m coach_mike.cli serve
