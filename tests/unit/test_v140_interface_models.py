"""v1.4.0 interface models: preferences, readiness, retry plans, safe links and progress.

These modules hold the interface's decisions without a GUI toolkit, so they run
on every platform without a display.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from archive_scout.config import ProjectConfig
from archive_scout.events import ProgressEvent
from archive_scout.ui import queries
from archive_scout.ui.operations_catalog import BY_MODE, OPERATIONS, operations_for
from archive_scout.ui.preferences import Preferences, load_preferences, save_preferences
from archive_scout.ui.progress_model import ActivityFeed, acquisition_rows, snapshot_from_event
from archive_scout.ui.project_state import (
    GUI_NETWORK_RETRY_MAX_SECONDS, GUI_RATE_LIMIT_MAX_WAIT_SECONDS, check_ready, new_project_config, parse_dates,
)


class PreferenceTests(unittest.TestCase):
    def test_legacy_settings_are_migrated_without_changing_the_old_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            legacy = folder / "settings.json"
            payload = {"output_dir": str(folder / "Old project"), "targets": ["example.org/*"],
                       "appearance": {"theme": "Dark", "interface_mode": "Advanced", "font_scale": "1.2",
                                      "acquisition_update_seconds": "Every available update", "show_error_activity": False}}
            legacy.write_text(json.dumps(payload), encoding="utf-8")
            before = legacy.read_bytes()
            preferences, state = load_preferences(folder)
            self.assertEqual((preferences.theme, preferences.interface_mode), ("dark", "advanced"))
            self.assertAlmostEqual(preferences.font_scale, 1.2)
            self.assertEqual(preferences.acquisition_update, "every")
            self.assertFalse(preferences.show_error_activity)
            self.assertEqual(state.output_dir, str(folder / "Old project"))
            self.assertEqual(legacy.read_bytes(), before)
            save_preferences(preferences, folder)
            again, state = load_preferences(folder)
            self.assertIsNone(state)  # migration happens once
            self.assertEqual(again.theme, "dark")
            self.assertEqual(legacy.read_bytes(), before)

    def test_invalid_values_are_normalized_and_recent_list_is_bounded(self):
        preferences = Preferences(theme="neon", interface_mode="expert", font_scale=9, acquisition_update="7").normalized()
        self.assertEqual((preferences.theme, preferences.interface_mode, preferences.acquisition_update),
                         ("system", "simple", "5"))
        self.assertLessEqual(preferences.font_scale, 1.6)
        for number in range(20):
            preferences.remember_project(f"/projects/{number}")
        self.assertEqual(len(preferences.recent_projects), 8)
        self.assertTrue(preferences.recent_projects[0].endswith("19"))

    def test_unreadable_preferences_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "preferences.json").write_text("{not json", encoding="utf-8")
            preferences, state = load_preferences(Path(temp))
            self.assertEqual(preferences.theme, "system")
            self.assertIsNone(state)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_resume_and_download_only_do_not_need_keywords(self):
        config = ProjectConfig(self.root, ["example.org/*"], []).normalized()
        self.assertTrue(check_ready(config, "resume").ok)
        self.assertTrue(check_ready(config, "download_only").ok)
        blocked = check_ready(config, "all")
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.page, "search")
        self.assertIn("keyword", blocked.message.casefold())

    def test_websites_are_required_where_the_engine_needs_them(self):
        config = ProjectConfig(self.root, [], ["needle"]).normalized()
        for mode in ("index", "all", "download_only"):
            result = check_ready(config, mode)
            self.assertFalse(result.ok, mode)
            self.assertEqual(result.page, "discover")
        self.assertTrue(check_ready(config, "rescan").ok)

    def test_hitlist_falls_back_to_keywords_and_import_needs_a_folder(self):
        config = ProjectConfig(self.root, ["example.org/*"], ["needle"]).normalized()
        self.assertTrue(check_ready(config, "hitlist").ok)
        self.assertFalse(check_ready(config, "import_folder").ok)

    def test_new_projects_keep_the_1_3_gui_waits_and_explicit_empty_lists(self):
        config = new_project_config(self.root, targets=[], keywords=[])
        self.assertEqual(config.targets, [])
        self.assertEqual(config.rate_limit_max_wait, GUI_RATE_LIMIT_MAX_WAIT_SECONDS)
        self.assertEqual(config.network.retry_max_seconds, GUI_NETWORK_RETRY_MAX_SECONDS)
        self.assertEqual(parse_dates("2004", "2004-06"), ("20040101000000", "20040630235959"))
        with self.assertRaises(ValueError):
            parse_dates("2010", "2004")


class OperationCatalogTests(unittest.TestCase):
    def test_every_active_operation_is_reachable_and_retired_ones_are_absent(self):
        from archive_scout.constants import OPERATION_MODES
        from archive_scout.operations import RETIRED_MODES
        catalog = {item.mode for item in OPERATIONS}
        active = set(OPERATION_MODES.values())
        self.assertTrue(active <= catalog, active - catalog)
        self.assertFalse(catalog & set(RETIRED_MODES))
        self.assertIn("rescan", {item.mode for item in operations_for("search")})
        self.assertNotIn("repair", {item.mode for item in operations_for("operations", advanced=False)})
        self.assertTrue(all(BY_MODE[item.mode].summary for item in OPERATIONS))


class RetryAndLinkTests(unittest.TestCase):
    def test_retry_plan_separates_text_media_and_unavailable_items(self):
        plan = queries.plan_retry([
            {"capture_id": 4, "retryable": 1}, {"capture_id": 2, "retryable": 0}, {"capture_id": 4, "retryable": 1},
            {"media_capture_id": 9, "retryable": 1}, {"id": 5},
        ])
        self.assertEqual((plan.capture_ids, plan.media_ids, plan.unavailable_count), ([2, 4], [9], 1))
        reduced = plan.without_unavailable()
        self.assertEqual((reduced.capture_ids, reduced.media_ids), ([4], [9]))
        self.assertTrue(queries.plan_retry([{"id": 1}]).empty)

    def test_only_archive_links_open_and_saved_files_stay_inside_the_project(self):
        self.assertEqual(queries.wayback_link({"timestamp": "20060102030405", "original_url": "http://example.com/a"}),
                         "https://web.archive.org/web/20060102030405id_/http://example.com/a")
        self.assertFalse(queries.is_safe_web_link("javascript:alert(1)"))
        self.assertFalse(queries.is_safe_web_link("file:///etc/passwd"))
        self.assertFalse(queries.is_safe_web_link("https://example.com/", wayback_only=True))
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root = Path(temp)
            (root / "captures").mkdir()
            inside = root / "captures" / "page.html"
            inside.write_bytes(b"<script>alert(1)</script>\x00body")
            elsewhere = Path(outside) / "secret.txt"
            elsewhere.write_text("x", encoding="utf-8")
            self.assertEqual(queries.project_file(root, "captures/page.html"), inside.resolve())
            self.assertIsNone(queries.project_file(root, str(elsewhere)))
            self.assertIsNone(queries.project_file(root, "../" + elsewhere.name))
            self.assertIsNone(queries.project_file(root, "captures"))
            text, truncated = queries.read_saved_text(inside, limit=10)
            self.assertTrue(truncated)
            self.assertEqual(text, "<script>al")


class ProgressModelTests(unittest.TestCase):
    def test_rates_come_from_engine_counters_only(self):
        event = ProgressEvent("download", "Preserving pages", 40, 100, detail={
            "attempt_outcomes": {}, "rolling_processed_rate_30s": 3.25, "rolling_save_rate_30s": 2.5,
            "captures_satisfied": 40, "capture_total": 100, "remaining_captures": 60,
            "validated_saves_this_operation": 12, "eta_seconds": 90})
        snapshot = snapshot_from_event(event)
        self.assertEqual(snapshot.acquisition["processed_rate"], 3.25)
        self.assertEqual(snapshot.acquisition["saved_rate"], 2.5)
        self.assertAlmostEqual(snapshot.fraction, 0.4)
        rows = dict(acquisition_rows(snapshot))
        self.assertTrue(any("3.2" in value for value in rows.values()))
        bare = snapshot_from_event(ProgressEvent("download", "count", 1, 2, detail={"attempt_outcomes": {}}))
        self.assertIsNone(bare.acquisition.get("processed_rate"))

    def test_activity_feed_is_bounded_and_filterable(self):
        feed = ActivityFeed(limit=50)
        for number in range(500):
            feed.add_event(ProgressEvent("download", f"routine {number}"), "progress")
        feed.add_event(ProgressEvent("site_issue", "HTTP 429 from example.org"), "notice")
        self.assertEqual(len(feed.filtered()), 50)
        problems = feed.filtered("problem")
        self.assertEqual([entry.message for entry in problems], ["HTTP 429 from example.org"])
        self.assertEqual(len(feed.filtered(text="routine 499")), 1)


class DisplayFormatTests(unittest.TestCase):
    def test_times_are_shortened_and_other_text_is_kept(self):
        self.assertEqual(queries.display_time("2026-12-18T00:57:32+00:00"), "2026-12-18 00:57 UTC")
        self.assertEqual(queries.display_time("2026-12-18 00:57:32"), "2026-12-18 00:57")
        self.assertEqual(queries.display_time("unknown"), "unknown")
        self.assertEqual(queries.display_time(None), "")

    def test_home_folder_is_shortened(self):
        inside = Path.home() / "Archive Scout" / "Project"
        self.assertEqual(queries.display_path(inside), str(Path("~") / "Archive Scout" / "Project"))
        outside = Path(Path.home().anchor) / "elsewhere-not-home"
        if Path.home().resolve() != Path(Path.home().anchor):
            self.assertEqual(queries.display_path(outside), str(outside))


if __name__ == "__main__":
    unittest.main()
