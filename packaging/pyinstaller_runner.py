#!/usr/bin/env python3
"""Run PyInstaller with more patient retries for files locked by antivirus."""
from __future__ import annotations

import sys
import time

from PyInstaller.building.api import EXE
from PyInstaller.__main__ import run as pyinstaller_run


def _patient_retry(func, *args, max_attempts: int = 120):
    last_exc = None
    for attempt in range(max_attempts):
        try:
            return func(*args)
        except Exception as exc:  # noqa: BLE001 - mirror PyInstaller's built-in retry
            last_exc = exc
            if attempt >= max_attempts - 1:
                break
            time.sleep(min(1.0, 0.1 + attempt * 0.05))
    raise RuntimeError(f"Execution of {func.__name__!r} failed after {max_attempts} attempts") from last_exc


def main() -> int:
    EXE._retry_operation = staticmethod(_patient_retry)
    try:
        pyinstaller_run(sys.argv[1:])
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
