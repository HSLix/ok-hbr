import os
import sys
import unittest
from subprocess import list2cmdline
from types import SimpleNamespace
from unittest.mock import patch

import win32api

from config import _ensure_gui_admin


class GuiStartupTests(unittest.TestCase):
    def setUp(self):
        self.args = ["gui", "--config", "config:config", "--mcp", "--mcp-port", "8766"]
        self.enterContext(patch.object(sys, "argv", ["__main__.py", *self.args]))
        self.enterContext(patch.object(sys.modules["__main__"], "__spec__", SimpleNamespace(name="ok.__main__")))
        self.admin = self.enterContext(patch("ctypes.windll.shell32.IsUserAnAdmin", return_value=0))
        self.launch = self.enterContext(patch("win32api.ShellExecute"))

    def test_relaunch_once_with_original_arguments(self):
        with self.assertRaises(SystemExit) as exit_status:
            _ensure_gui_admin()
        self.assertEqual(exit_status.exception.code, 0)
        self.launch.assert_called_once_with(
            0, "runas", sys.executable, list2cmdline(["-m", "ok", *self.args]), os.getcwd(), 1
        )
        self.admin.return_value = 1
        _ensure_gui_admin()
        self.launch.assert_called_once()

    def test_cancel_does_not_start_unelevated_gui(self):
        self.launch.side_effect = win32api.error(1223, "ShellExecute", "cancelled")
        with self.assertRaisesRegex(SystemExit, "1223"):
            _ensure_gui_admin()
        self.launch.assert_called_once()

    def test_other_commands_do_not_elevate(self):
        for command in ("mcp", "run_task"):
            sys.argv[1] = command
            _ensure_gui_admin()
        self.launch.assert_not_called()
