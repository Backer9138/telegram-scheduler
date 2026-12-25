"""Path helpers shared by the source and PyInstaller portable builds.

In a PyInstaller ``--onedir`` build:
* the executable's folder is the writable application/data directory
  (config.json, state.json, logs, ui_prefs.json and messages live next to it);
* ``sys._MEIPASS`` is the read-only bundled resource directory (tg_uia.ps1,
  config.example.json, messages templates).
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Writable application/data directory."""
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        if exe_dir.name.lower() == "cli" and exe_dir.joinpath("TelegramSchedulerCLI.exe").exists():
            return exe_dir.parent
        return exe_dir
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    """Read-only bundled resources directory."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def cli_executable(root: Path | None = None) -> Path | None:
    base = Path(root) if root is not None else app_dir()
    exe = base / "cli" / "TelegramSchedulerCLI.exe"
    return exe if exe.exists() else None


def build_cli_command(
    command: str,
    config_path: str | Path,
    *,
    project_dir: str | Path,
    executable: str = "",
) -> list[str]:
    """Return the command used by the GUI to run the CLI in a child process."""
    if is_frozen():
        exe = cli_executable(Path(project_dir) if project_dir else None)
        if exe is None:
            raise FileNotFoundError("找不到內建的 TelegramSchedulerCLI.exe")
        return [str(exe), "--config", str(config_path), command]
    python = executable or sys.executable
    return [python, "-u", str(Path(project_dir) / "tg_sched.py"), "--config", str(config_path), command]


def ensure_default_config(config_path: str | Path, resources: str | Path | None = None) -> bool:
    """Create config.json (and messages/) next to the app on first launch.

    Returns True when a default config file was created.
    """
    config_path = Path(config_path)
    if config_path.exists():
        return False
    res = Path(resources) if resources is not None else resource_dir()
    example = res / "config.example.json"
    if not example.exists():
        example = app_dir() / "config.example.json"
    if not example.exists():
        return False
    config_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(example, config_path)
    except OSError:
        return False
    src_messages = res / "messages"
    dst_messages = config_path.parent / "messages"
    if src_messages.is_dir() and not dst_messages.exists():
        try:
            shutil.copytree(src_messages, dst_messages)
        except OSError:
            pass
    return True
