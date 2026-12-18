"""Qt interface regression tests (run offscreen; no network, no real projects).

They are skipped when PySide6 is not installed, unless ARCHIVE_SCOUT_REQUIRE_QT=1
(set in CI) turns a missing toolkit into a failure.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError as exc:  # pragma: no cover - depends on the environment
    if os.environ.get("ARCHIVE_SCOUT_REQUIRE_QT") == "1":
        raise
    raise unittest.SkipTest(f"PySide6 is not available: {exc}")

from archive_scout.config import NetworkConfig, ProjectConfig, load_project_config, save_project_config
from archive_scout.database.connection import open_database
from archive_scout.database.schema import BASE_SCHEMA_SQL
from archive_scout.events import Stopped
from archive_scout.ui import queries
from archive_scout.ui.preferences import Preferences, load_preferences

_APP = None


def application():
    global _APP
    from archive_scout.ui.qt.app import create_application
    if _APP is None:
        _APP = create_application(["archive-scout-tests"])
    return _APP


def pump(until=lambda: False, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        application().processEvents()
        if until():
            return True
        time.sleep(0.01)
    return until()


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        application()
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.messages = []
        silent = patch.object(QMessageBox, "exec", lambda box: self.messages.append(box.text()) or 0)
        silent.start()
        self.addCleanup(silent.stop)
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.controller.stop()
            window.controller.shutdown()
            window.tasks.wait(5000)
            window._close_pending = True
            window.session.dirty = False
            window.close()
            window.deleteLater()
        pump(seconds=0.05)
        self.temp.cleanup()

    def window(self, preferences=None):
        from archive_scout.ui.qt.shell import MainWindow
        window = MainWindow(preferences or Preferences(), None, preferences_dir=self.base / "prefs", restore_last=False)
        window.resize(1280, 720)
        window.show()
        self.windows.append(window)
        pump(seconds=0.05)
        return window

    def project(self, **changes):
        root = self.base / "project"
        root.mkdir(exist_ok=True)
        config = replace(ProjectConfig(root, ["example.org/*"], ["needle"]), **changes).normalized()
        save_project_config(config)
        return root, config

    def wait_idle(self, window):
        self.assertTrue(pump(lambda: not any(window.tasks.busy(key) for key in ("history", "errors", "dashboard",
                                                                                 "scans", "results")), 10))


class ThemeTests(WindowTestCase):
    def test_light_dark_and_system_themes_apply_without_native_scaling_changes(self):
        from archive_scout.ui.qt import theme
        app = application()
        font = app.font().pointSizeF()
        theme.apply(app, "dark", 1.0)
        dark = app.palette().window().color().lightness()
        self.assertEqual(theme.current().name, "dark")
        theme.apply(app, "light", 1.0)
        light = app.palette().window().color().lightness()
        self.assertGreater(light, dark)
        self.assertEqual(theme.current().name, "light")
        theme.apply(app, "system", 1.0)
        self.assertIn(theme.current().name, {"light", "dark"})
        self.assertIn("QPushButton", app.styleSheet())
        theme.apply(app, "light", 1.3)
        self.assertGreater(app.font().pointSizeF(), font)
        theme.apply(app, "light", 1.0)

    def test_switching_theme_with_a_dialog_open_does_not_crash(self):
        # Replacing the QStyle under an open wizard crashed Qt (access violation).
        # Run in a child process so a regression fails this test, not the suite.
        import subprocess
        import sys
        script = """
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from archive_scout.ui.qt.app import create_application
from archive_scout.ui.qt.shell import MainWindow
from archive_scout.ui.qt.dialogs.new_project import NewProjectWizard
from archive_scout.ui.preferences import Preferences
app = create_application(["t"])
folder = Path(tempfile.mkdtemp())
window = MainWindow(Preferences(theme="light"), None, preferences_dir=folder, restore_last=False)
window.show()
wizard = NewProjectWizard(window)
wizard.show()
app.processEvents()
for theme in ("dark", "light", "system", "dark"):
    window.update_preferences(theme=theme)
    app.processEvents()
wizard.close()
window._close_pending = True
window.close()
second = MainWindow(Preferences(theme="dark"), None, preferences_dir=folder, restore_last=False)
second.show()
app.processEvents()
print("ok")
"""
        result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
                                capture_output=True, text=True, timeout=120,
                                env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertEqual(result.stdout.strip().splitlines()[-1], "ok")

    def test_text_contrast_meets_wcag_aa_in_both_themes(self):
        from archive_scout.ui.qt.theme import DARK, LIGHT

        def luminance(hex_colour):
            channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        def contrast(a, b):
            high, low = sorted((luminance(a), luminance(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        for tokens in (LIGHT, DARK):
            with self.subTest(theme=tokens.name):
                self.assertGreaterEqual(contrast(tokens.text, tokens.window), 4.5)
                self.assertGreaterEqual(contrast(tokens.muted, tokens.surface), 4.5)
                self.assertGreaterEqual(contrast(tokens.accent_text, tokens.accent), 4.5)


class ShellTests(WindowTestCase):
    def test_welcome_navigation_and_keyboard_shortcuts(self):
        window = self.window()
        self.assertIs(window.stack.currentWidget(), window.welcome)
        self.assertEqual([window.nav.item(i).text() for i in range(window.nav.count())],
                         ["Overview", "Discover", "Acquire", "Search & Scan", "Reports", "Operations",
                          "Errors & Diagnostics", "Settings"])
        window.show_page("settings")
        self.assertIs(window.current_page(), window.settings_page)
        window.show_page("discover")  # needs a project: stays on welcome
        self.assertIs(window.stack.currentWidget(), window.welcome)
        from PySide6.QtGui import QShortcut
        keys = {shortcut.key().toString() for shortcut in window.findChildren(QShortcut)}
        for key in ("Ctrl+1", "Ctrl+8", "Ctrl+N", "Ctrl+O", "Ctrl+S", "F5", "Ctrl+."):
            self.assertIn(key, keys)

    def test_every_page_keeps_settings_it_does_not_show(self):
        root, config = self.project(hitlist_keywords=["needle", "other"], dashboard_eta_enabled=True,
                                    text_collapse_scope="year", download_external_redirects=True, read_timeout=91,
                                    user_agent="saved-project-agent")
        config.network.connection_retry_seconds = 7
        config.network.diagnostics = False
        payload = config.to_payload()
        payload["ai"] = {"provider": "openai", "request_timeout": 73}
        payload["research"] = {"candidate_limit": 321}
        (root / "project.json").write_text(json.dumps(payload), encoding="utf-8")
        window = self.window()
        self.assertTrue(window.open_project(root))
        for page in window.pages:
            window.show_page(page.key)
            pump(seconds=0.02)
        saved = window.collect_config()
        self.assertEqual(saved.hitlist_keywords, ["needle", "other"])
        self.assertTrue(saved.dashboard_eta_enabled)
        self.assertEqual(saved.text_collapse_scope, "year")
        self.assertTrue(saved.download_external_redirects)
        self.assertEqual((saved.read_timeout, saved.user_agent), (91, "saved-project-agent"))
        self.assertEqual(saved.network.connection_retry_seconds, 7)
        self.assertFalse(saved.network.diagnostics)
        window.mark_dirty()
        self.assertTrue(window.save_project())
        written = json.loads((root / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(written["ai"]["request_timeout"], 73)
        self.assertEqual(written["research"]["candidate_limit"], 321)
        self.assertEqual(load_project_config(root / "project.json").hitlist_keywords, ["needle", "other"])

    def test_resume_starts_without_keywords_and_full_workflow_explains_what_is_missing(self):
        root, _ = self.project(keywords=[], keyword_sets=[])
        window = self.window()
        window.open_project(root)
        with patch.object(window.controller, "start") as start:
            window.start_operation("all")
            start.assert_not_called()
            self.assertIn("keyword", self.messages[-1].casefold())
            self.assertIs(window.current_page(), window.page_by_key["search"])
            window.start_operation("resume")
            config, mode = start.call_args.args
        self.assertEqual(mode, "resume")
        self.assertEqual(config.selected_keyword_sets(), [])

    def test_retired_operations_are_not_offered_anywhere(self):
        window = self.window()
        texts = " ".join(widget.text() for widget in window.findChildren(type(window.save_button)))
        for word in ("Analysis", "Research", "AI review", "Merge"):
            self.assertNotIn(word, texts)
        combo = window.page_by_key["operations"].operation
        modes = {combo.itemData(i) for i in range(combo.count())}
        self.assertFalse(modes & {"analysis", "forum_rebuild", "research_index", "merge_project"})


class LayoutTests(WindowTestCase):
    def test_pages_fit_common_window_sizes_and_media_warning_is_visible(self):
        root, _ = self.project()
        window = self.window(Preferences(interface_mode="advanced"))
        window.open_project(root)
        for width, height in ((940, 680), (1280, 720), (1366, 768), (1920, 1080)):
            window.resize(width, height)
            for page in window.pages:
                window.show_page(page.key)
                pump(seconds=0.02)
                with self.subTest(size=(width, height), page=page.key):
                    self.assertLessEqual(window.findChild(type(window.nav.parent()), "Sidebar").width(), 244)
                    self.assertLessEqual(page.width(), window.stack.width())
        acquire = window.page_by_key["acquire"]
        warning = acquire.findChildren(type(window.project_path))
        text = " ".join(label.text() for label in warning)
        for phrase in ("info@archive.org", "Site abuse", "well-known"):
            self.assertIn(phrase, text)


class DataPagesTests(WindowTestCase):
    def test_history_and_errors_page_filter_and_show_read_only_detail(self):
        root, _ = self.project()
        database = open_database(root)
        database.execute("INSERT INTO keyword_sets(name,fingerprint,keywords_json,created_at,updated_at) "
                         "VALUES('fixture','fixture','[]','fixture','fixture')")
        database.executemany("INSERT INTO scan_runs(keyword_set_id,name,status,started_at,source_operation) "
                             "VALUES(1,?,'completed','fixture','fixture')", [(f"scan {n}",) for n in range(105)])
        database.executemany("INSERT INTO errors(operation,category,message,first_seen,last_seen,resolved,ignored) "
                             "VALUES('download','fixture',?,'fixture','fixture',0,0)", [(f"cause {n}",) for n in range(105)])
        database.execute("INSERT INTO errors(operation,category,message,first_seen,last_seen,resolved) "
                         "VALUES('download','fixture','resolved cause','fixture','fixture',1)")
        database.commit()
        database.close()
        window = self.window()
        window.open_project(root)
        reports = window.page_by_key["reports"]
        self.assertTrue(pump(lambda: len(reports.history.rows()) == 100))
        reports.history_pager.changed.emit(1)
        self.assertTrue(pump(lambda: len(reports.history.rows()) == 5))
        diagnostics = window.page_by_key["diagnostics"]
        self.assertTrue(pump(lambda: len(diagnostics.errors.rows()) == 100))
        diagnostics.error_pager.changed.emit(1)
        self.assertTrue(pump(lambda: len(diagnostics.errors.rows()) == 5))
        diagnostics.status_filter.setCurrentIndex(1)  # Resolved
        diagnostics.refresh(reset=True)
        self.assertTrue(pump(lambda: len(diagnostics.errors.rows()) == 1))
        diagnostics.errors.select_index(0)
        pump(seconds=0.05)
        self.assertIn("resolved cause", diagnostics.error_detail.toPlainText())
        self.assertTrue(diagnostics.error_detail.isReadOnly())

    def test_manual_dashboard_refresh_has_a_generous_deadline(self):
        root, _ = self.project()
        open_database(root).close()
        window = self.window()
        window.open_project(root)
        with patch("archive_scout.ui.qt.pages.overview.read_dashboard_counts", return_value={"captures": 10}) as reader:
            window.overview_page.refresh_totals(manual=True)
            self.assertTrue(pump(lambda: reader.called))
        self.assertEqual(reader.call_args.kwargs["max_query_seconds"], 20.0)


class LegacyProjectTests(WindowTestCase):
    def test_older_database_is_not_changed_until_the_owner_upgrades(self):
        root, _ = self.project()
        database = sqlite3.connect(root / "archive_scout.sqlite3")
        database.executescript(BASE_SCHEMA_SQL)
        database.execute("DROP TABLE IF EXISTS site_issues")
        database.execute("DELETE FROM schema_info")
        database.execute("INSERT INTO schema_info(version) VALUES(5)")
        database.commit()
        database.close()
        before = (root / "archive_scout.sqlite3").read_bytes()
        window = self.window()
        window.open_project(root)
        pump(seconds=0.2)
        self.assertEqual(window.session.schema, queries.SchemaState.UPGRADE)
        self.assertFalse(window.banner.isHidden())
        self.assertIn("earlier version", window.banner.text.text())
        self.assertEqual((root / "archive_scout.sqlite3").read_bytes(), before)
        window.upgrade_project()
        self.assertTrue(pump(lambda: window.session.schema == queries.SchemaState.CURRENT, 15))
        self.assertTrue(any((root / "backups").glob("*")))

    def test_legacy_settings_draft_opens_without_writing_until_saved(self):
        prefs = self.base / "prefs"
        prefs.mkdir()
        folder = self.base / "draft-project"
        payload = ProjectConfig(folder, ["example.net/*"], ["needle"]).normalized().to_payload()
        payload["appearance"] = {"theme": "Dark"}
        (prefs / "settings.json").write_text(json.dumps(payload), encoding="utf-8")
        preferences, legacy = load_preferences(prefs)
        from archive_scout.ui.qt.shell import MainWindow
        window = MainWindow(preferences, legacy, preferences_dir=prefs)
        self.windows.append(window)
        self.assertTrue(window.session.draft)
        self.assertFalse((folder / "project.json").exists())
        self.assertIn("1.3", window.banner.text.text())
        self.assertTrue(window.save_project())
        self.assertTrue((folder / "project.json").exists())


class SettingsTests(WindowTestCase):
    def test_error_activity_and_power_settings_apply_live_and_persist(self):
        root, _ = self.project(workers=10, download_delay=.125, network=NetworkConfig(keep_system_awake=True))
        window = self.window(Preferences(interface_mode="advanced"))
        window.open_project(root)
        settings = window.settings_page
        self.assertTrue(settings.show_errors.isChecked())
        settings.show_errors.setChecked(False)
        self.assertFalse(window.controller.events.show_error_updates)
        self.assertFalse(load_preferences(self.base / "prefs")[0].show_error_activity)
        self.assertTrue(settings.awake.isChecked())
        settings.awake.setChecked(False)
        saved = window.collect_config()
        self.assertFalse(saved.network.keep_system_awake)
        self.assertEqual((saved.workers, saved.download_delay), (10, .125))
        settings.theme.setCurrentIndex(settings.theme.findData("dark"))
        from archive_scout.ui.qt import theme
        self.assertEqual(theme.current().name, "dark")
        self.assertEqual(load_preferences(self.base / "prefs")[0].theme, "dark")
        settings.theme.setCurrentIndex(settings.theme.findData("light"))


class DialogTests(WindowTestCase):
    def test_media_list_dialog_validates_and_returns_the_selection(self):
        from archive_scout.ui.qt.dialogs.simple import MediaListDialog
        domains = self.base / "domains.txt"
        domains.write_text("*.example.org/*\n", encoding="utf-8")
        dialog = MediaListDialog(("", "", "1996", "2026"))
        dialog.source.setText(str(self.base / "missing.txt"))
        dialog._accept()
        self.assertIsNone(dialog.selection)
        dialog.source.setText(str(domains))
        dialog.kinds["videos"].setChecked(True)
        dialog._accept()
        self.assertEqual(dialog.selection, (domains, "videos", "1996", "2026"))

    def test_saved_page_viewer_shows_markup_as_inert_text(self):
        from archive_scout.ui.qt.dialogs.simple import TextViewer
        viewer = TextViewer("page.html", "<b>bold</b><script>alert(1)</script><img src='http://x/'>")
        self.assertTrue(viewer.text.isReadOnly())
        self.assertIn("<script>alert(1)</script>", viewer.text.toPlainText())

    def test_new_project_wizard_builds_a_valid_project(self):
        from archive_scout.ui.qt.dialogs.new_project import NewProjectWizard
        wizard = NewProjectWizard(folder=self.base / "wizard")
        self.assertTrue(wizard.folder_page.isComplete())
        wizard.sites_page.sites.set_lines(["example.com/*"])
        wizard.dates_page.start.setText("2004")
        wizard.dates_page.end.setText("2001")
        self.assertFalse(wizard.dates_page.isComplete())
        wizard.dates_page.end.setText("2006-06")
        self.assertTrue(wizard.dates_page.isComplete())
        wizard.preserve_page.images.setChecked(True)
        config = wizard.build_config()
        self.assertEqual(config.targets, ["example.com/*"])
        self.assertTrue(config.media.enabled and config.media.include_images and not config.media.include_videos)
        self.assertEqual(config.selected_keyword_sets(), [])
        self.assertEqual(config.rate_limit_max_wait, 900)


class OperationLifecycleTests(WindowTestCase):
    def test_close_during_operation_waits_for_the_worker_instead_of_killing_it(self):
        root, _ = self.project()
        window = self.window()
        window.open_project(root)
        release = threading.Event()
        seen_stop = []

        def slow_engine(config, mode, stop_event=None, callback=None):
            while not stop_event.is_set():
                time.sleep(0.01)
            seen_stop.append(True)
            release.wait(5)
            raise Stopped("stopped")

        with patch("archive_scout.ui.worker.run_project", slow_engine), patch.object(window, "confirm", return_value=True):
            window.start_operation("download_only")
            self.assertTrue(pump(lambda: window.controller.is_running()))
            window.close()
            self.assertTrue(pump(lambda: bool(seen_stop)))
            pump(seconds=0.2)
            self.assertTrue(window.isVisible(), "window must stay open while the worker saves progress")
            self.assertTrue(window.controller.busy())
            release.set()
            self.assertTrue(pump(lambda: not window.isVisible(), 10))
        self.assertFalse(window.controller.busy())

    def test_terminal_outcomes_keep_engine_reasons(self):
        from archive_scout.operations import OperationPaths
        root, _ = self.project()
        window = self.window()
        window.open_project(root)
        window._on_finished("complete", OperationPaths({}, message="Pass complete; 22 unavailable captures"))
        self.assertIn("22 unavailable", self.messages[-1])
        window._on_finished("incomplete_result", {"paths": {}, "message": "34 unfinished targets; HTTP 504"})
        self.assertIn("34 unfinished targets; HTTP 504", self.messages[-1])
        window._on_finished("error", "Traceback (most recent call last):\nValueError: disk is full")
        self.assertIn("disk is full", self.messages[-1])
        entries = [entry.message for entry in window.feed.filtered()]
        self.assertIn("ValueError: disk is full", entries)


if __name__ == "__main__":
    unittest.main()
