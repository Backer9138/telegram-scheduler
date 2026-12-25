from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tg_paths as paths
import tg_sched


PROJECT_DIR = Path(__file__).resolve().parent.parent


class TestPaths(unittest.TestCase):
    def test_source_dirs(self) -> None:
        with patch.object(paths, "is_frozen", return_value=False):
            self.assertFalse(paths.is_frozen())
            self.assertEqual(paths.app_dir(), PROJECT_DIR)
            self.assertEqual(paths.resource_dir(), PROJECT_DIR)

    def test_frozen_cli_command_and_app_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli_dir = root / "cli"
            cli_dir.mkdir()
            exe = cli_dir / "TelegramSchedulerCLI.exe"
            exe.write_bytes(b"placeholder")
            config = root / "config.json"
            with patch.object(paths, "is_frozen", return_value=True), \
                    patch.object(paths.sys, "executable", str(exe)):
                self.assertEqual(paths.app_dir(), root)
                cmd = paths.build_cli_command("status", config, project_dir=root)
                self.assertEqual(cmd, [str(exe), "--config", str(config), "status"])

    def test_frozen_missing_cli_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(paths, "is_frozen", return_value=True):
                with self.assertRaises(FileNotFoundError):
                    paths.build_cli_command("status", Path(tmp) / "c.json", project_dir=Path(tmp))

    def test_source_cli_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            config = project / "config.json"
            with patch.object(paths, "is_frozen", return_value=False):
                cmd = paths.build_cli_command("dry-run", config, project_dir=project, executable="py")
            self.assertEqual(cmd, ["py", "-u", str(project / "tg_sched.py"), "--config", str(config), "dry-run"])

    def test_ensure_default_config_copies_example_and_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            resources = base / "resources"
            resources.mkdir()
            (resources / "config.example.json").write_text('{"jobs": []}', encoding="utf-8")
            (resources / "messages").mkdir()
            (resources / "messages" / "daily.txt").write_text("hello", encoding="utf-8")
            config = base / "app" / "config.json"
            self.assertTrue(paths.ensure_default_config(config, resources))
            self.assertTrue(config.exists())
            self.assertIn("jobs", config.read_text(encoding="utf-8"))
            self.assertTrue((config.parent / "messages" / "daily.txt").exists())
            self.assertFalse(paths.ensure_default_config(config, resources))

    def test_cli_first_run_creates_config_and_returns_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            buf = io.StringIO()
            with patch.object(tg_sched, "SCRIPT_DIR", target), \
                    patch.object(tg_sched, "RESOURCE_DIR", PROJECT_DIR), \
                    contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc = tg_sched.main(["status"])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertTrue((target / "config.json").exists())
            self.assertTrue((target / "messages").exists())


if __name__ == "__main__":
    unittest.main()
