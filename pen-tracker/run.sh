#!/usr/bin/env bash
# PenTrace - macOS / Linux launcher. First run installs packages (needs internet once).
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python -m pentrace "$@"
