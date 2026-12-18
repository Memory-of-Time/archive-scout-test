from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from archive_scout.constants import VERSION
from archive_scout.ui import worker
from archive_scout.ui.event_queue import CoalescingEventQueue


class StartupRegressionTests(unittest.TestCase):
    def test_engine_events_use_bounded_event_queue(self):
        self.assertIs(worker.CoalescingEventQueue, CoalescingEventQueue)

    def test_public_version_is_official_release(self):
        self.assertEqual(VERSION, "1.4.0")

    def test_importing_interface_helpers_loads_no_gui_toolkit(self):
        code = ("import sys, archive_scout.ui, archive_scout.ui.worker, archive_scout.ui.dashboard, "
                "archive_scout.ui.preferences, archive_scout.ui.queries; "
                "print(sorted(name for name in ('PySide6', 'tkinter') if name in sys.modules))")
        result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
