"""Overview: what is happening now, project totals and the activity feed."""
from __future__ import annotations

import time
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QGridLayout, QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QWidget

from ....config import ProjectConfig
from ....events import ProgressEvent
from ...dashboard import format_capture_accounting, format_media_policy_summary, read_dashboard_counts
from ...dashboard_refresh import DashboardRefreshController
from ...eta import OperationEtaTracker
from ...progress_model import ActivityEntry, ProgressSnapshot, acquisition_rows, snapshot_from_event
from ...queries import database_path
from ..theme import current as current_theme
from ..widgets import Card, KeyValueGrid, StatTile, button, check, combo, hbox, label, set_combo_data, spin
from .base import Page

TOTALS = (
    ("captures", "Captures found", "Every capture the Wayback Machine listed for your websites and dates."),
    ("documents", "Pages preserved", "Text pages saved in this project."),
    ("matches", "Keyword matches", "Saved pages that matched a keyword set."),
    ("errors", "Open problems", "Problems that are not resolved or ignored. See Errors & Diagnostics."),
    ("pending", "Waiting to download", "Captures found but not downloaded yet."),
    ("downloaded_unscanned", "Waiting to be searched", "Saved pages not searched yet."),
)
MEDIA_TOTALS = (
    ("media_candidates", "Media found", "Image and video captures listed."),
    ("media_selected", "Media selected", "Media captures that match the selected types."),
    ("media_pending", "Media waiting", "Selected media not downloaded yet."),
    ("media_downloaded", "Media preserved", "Media files saved in this project."),
    ("media_errors", "Media problems", "Media downloads that failed."),
)
FEED_FILTERS = (("All activity", "all"), ("Progress", "progress"), ("Notices", "notice"),
                ("Problems", "problem"), ("App messages", "system"))
FEED_LIMIT = 2000


class OverviewPage(Page):
    key = "overview"
    title = "Overview"
    subtitle = "What Archive Scout is doing now, and what this project holds."

    def build(self) -> None:
        self.snapshot = ProgressSnapshot()
        self.eta = OperationEtaTracker()
        self.refresh_control = DashboardRefreshController(mode="manual")
        self._last_eta_draw = 0.0

        start = Card("Start", "Run the complete workflow, or continue where the last run stopped. "
                              "Other operations are on the Discover, Acquire, Search & Scan and Operations pages.")
        self.full_button = button("Find, preserve, search and report", lambda: self.ctx.start_operation("all"), kind="primary",
                                  tooltip="Find captures, save text pages, search them with the keyword set for the next scan, then write reports.")
        self.preserve_button = button("Find and preserve only", lambda: self.ctx.start_operation("download_only"),
                                      tooltip="Find captures and save text pages without keyword searching.")
        self.resume_button = button("Resume interrupted work", lambda: self.ctx.start_operation("resume"),
                                    tooltip="Continue the last unfinished operation from its saved checkpoints.")
        start.add(hbox(self.full_button, self.preserve_button, self.resume_button, None))
        self.add(start)

        progress = Card("Current activity")
        self.stage = label("Ready", "cardTitle")
        self.message = label("No operation is running.", "muted", selectable=True)
        self.message.setAccessibleName("Current activity message")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Operation progress")
        self.acquisition = KeyValueGrid(columns=2)
        self.acquisition.hide()
        self.eta_label = label("", "muted")
        self.eta_check = check("Show estimated time remaining",
                               "Uses the engine's own progress events; it is shown only when a stable estimate exists.")
        self.eta_check.toggled.connect(self._eta_toggled)
        progress.add(self.stage)
        progress.add(self.message)
        progress.add(self.bar)
        progress.add(self.acquisition)
        progress.add(hbox(self.eta_label, None, self.eta_check))
        self.add(progress)

        totals = Card("Project totals", "Exact counts read from the project database. Reading never changes the project.")
        self.refresh_button = button("Refresh now", self.refresh_totals, tooltip="Count the project's captures, pages and problems now (F5).")
        totals.add_header_widget(self.refresh_button)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.tiles: dict[str, StatTile] = {}
        for index, (key, caption, hint) in enumerate(TOTALS):
            tile = StatTile(caption, hint)
            self.tiles[key] = tile
            grid.addWidget(tile, index // 3, index % 3)
        totals.add(grid)
        media_grid = QGridLayout()
        media_grid.setSpacing(10)
        for index, (key, caption, hint) in enumerate(MEDIA_TOTALS):
            tile = StatTile(caption, hint)
            self.tiles[key] = tile
            media_grid.addWidget(tile, 0, index)
        self.media_row = QWidget()
        self.media_row.setLayout(media_grid)
        totals.add(self.media_row)
        self.accounting = label("", "muted", selectable=True)
        self.media_policy = label("", "muted", selectable=True)
        self.refreshed = label("Totals have not been read yet.", "muted")
        self.refresh_mode = combo([("Refresh only when I ask", "manual"), ("Refresh automatically", "auto")])
        self.refresh_mode.setAccessibleName("Totals refresh")
        self.refresh_seconds = spin(5, 3600, 10, " s")
        self.refresh_seconds.setAccessibleName("Automatic refresh interval in seconds")
        self.refresh_mode.currentIndexChanged.connect(self._refresh_settings_changed)
        self.refresh_seconds.valueChanged.connect(self._refresh_settings_changed)
        self.watch(self.refresh_mode, self.refresh_seconds, self.eta_check)
        totals.add(self.accounting)
        totals.add(self.media_policy)
        totals.add(hbox(self.refreshed, None, label("Every", wrap=False), self.refresh_seconds, self.refresh_mode))
        self.add(totals)

        feed = Card("Activity", "The newest 2,000 messages from this session. Problems are also kept in Errors & Diagnostics.")
        self.feed_filter = combo(FEED_FILTERS)
        self.feed_filter.setAccessibleName("Show activity")
        self.feed_filter.currentIndexChanged.connect(self.render_feed)
        self.feed_search = QLineEdit()
        self.feed_search.setPlaceholderText("Filter messages")
        self.feed_search.setAccessibleName("Filter activity messages")
        self.feed_search.setClearButtonEnabled(True)
        self.feed_search.textChanged.connect(self.render_feed)
        copy_button = button("Copy", self.copy_feed, tooltip="Copy the shown messages")
        self.feed_list = QListWidget()
        self.feed_list.setAccessibleName("Activity messages")
        self.feed_list.setUniformItemSizes(True)
        self.feed_list.setWordWrap(False)
        self.feed_list.setMinimumHeight(220)
        self.feed_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        feed.add(hbox(self.feed_filter, self.feed_search, copy_button))
        feed.add(self.feed_list)
        self.add(feed)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

    # ------------------------------------------------------------ settings
    def load_config(self, config: ProjectConfig) -> None:
        with self.loading():
            set_combo_data(self.refresh_mode, config.dashboard_refresh_mode)
            self.refresh_seconds.setValue(int(config.dashboard_refresh_seconds))
            self.eta_check.setChecked(bool(config.dashboard_eta_enabled))
        self._refresh_settings_changed()
        self.eta.set_enabled(bool(config.dashboard_eta_enabled))
        self.media_policy.setText(format_media_policy_summary(config.media))
        self._draw_eta(force=True)

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        return replace(config, dashboard_refresh_mode=self.refresh_mode.currentData(),
                       dashboard_refresh_seconds=int(self.refresh_seconds.value()),
                       dashboard_eta_enabled=self.eta_check.isChecked())

    def project_opened(self) -> None:
        self.refresh_control.switch_project()
        self.ctx.tasks.cancel("dashboard")
        for tile in self.tiles.values():
            tile.set_value("—")
        self.accounting.setText("")
        self.refreshed.setText("Totals have not been read yet. Choose Refresh now.")
        self._refresh_settings_changed()
        if self.ctx.has_database():
            self.refresh_totals(manual=False)

    def run_state_changed(self, running: bool) -> None:
        for widget in (self.full_button, self.preserve_button, self.resume_button):
            widget.setEnabled(not running)
        if running:
            self.snapshot = ProgressSnapshot(title="Starting", message="Starting…")
            self.eta.reset("Starting")
            self.acquisition.hide()
            self._draw_snapshot()

    def operation_finished(self, kind: str) -> None:
        titles = {"complete": "Finished", "incomplete_result": "Finished with work remaining",
                  "incomplete": "Finished with incomplete search coverage", "stopped": "Stopped — progress was saved",
                  "deferred": "Paused safely — progress was saved", "error": "Stopped by an error"}
        self.eta.finish(titles.get(kind, "Finished"))
        self.snapshot = replace(self.snapshot, title=titles.get(kind, "Finished"))
        if kind == "complete":
            self.bar.setRange(0, 1000)
            self.bar.setValue(1000)
        else:
            self.bar.setRange(0, 1000)
        self.stage.setText(self.snapshot.title)
        self._draw_eta(force=True)
        if self.ctx.has_database():
            self.refresh_totals(manual=False, force=True)

    def media_policy_changed(self, config: ProjectConfig) -> None:
        self.media_policy.setText(format_media_policy_summary(config.media))

    # ------------------------------------------------------------- progress
    def on_event(self, event: ProgressEvent, kind: str) -> None:
        self.eta.observe(event)
        if kind == "progress":
            self.snapshot = snapshot_from_event(event, self.snapshot)
            self._draw_snapshot()
        self._draw_eta()

    def _draw_snapshot(self) -> None:
        snapshot = self.snapshot
        self.stage.setText(snapshot.title)
        self.message.setText(snapshot.message)
        fraction = snapshot.fraction
        if fraction is None:
            if self.ctx.controller.is_running():
                self.bar.setRange(0, 0)  # busy indicator
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(fraction * 1000))
        rows = acquisition_rows(snapshot)
        self.acquisition.setVisible(bool(rows))
        if rows:
            self.acquisition.set_rows(rows)

    def _draw_eta(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_eta_draw >= 0.5:
            self.eta_label.setText(self.eta.label(now) if self.eta_check.isChecked() else "")
            self._last_eta_draw = now

    def _eta_toggled(self, enabled: bool) -> None:
        self.eta.set_enabled(enabled)
        self._draw_eta(force=True)

    # --------------------------------------------------------------- totals
    def _refresh_settings_changed(self) -> None:
        mode = self.refresh_mode.currentData() or "manual"
        self.refresh_seconds.setEnabled(mode == "auto")
        self.refresh_control.configure(mode, int(self.refresh_seconds.value()))

    def _tick(self) -> None:
        if self.ctx.has_database() and self.refresh_control.automatic_due(
                time.monotonic(), visible=self.isVisible(), operation_active=self.ctx.controller.is_running()):
            self.refresh_totals(manual=False)
        if self.ctx.controller.is_running():
            self._draw_eta()

    def refresh_totals(self, manual: bool = True, force: bool = False) -> None:
        root = self.ctx.session.root
        if root is None or not self.ctx.has_database():
            self.refreshed.setText("This project has no database yet. Run an operation to create it.")
            return
        token = self.refresh_control.begin(time.monotonic(), manual=manual or force)
        if token is None:
            if manual:
                self.refreshed.setText("A refresh is already running.")
            return
        self.refreshed.setText("Counting…")
        path = database_path(root)
        deadline = 20.0 if manual else 2.0
        self.ctx.tasks.run("dashboard", lambda: read_dashboard_counts(path, max_query_seconds=deadline),
                           lambda counts: self._apply_counts(token, str(root), counts),
                           lambda error: self._counts_failed(token, error))

    def _counts_failed(self, token: int, error: str) -> None:
        if self.refresh_control.finish(int(token)):
            self.refreshed.setText(f"Totals could not be read: {error}")

    def _apply_counts(self, token: int, root: str, counts: dict) -> None:
        if not self.refresh_control.finish(int(token)) or self.ctx.session.root is None or root != str(self.ctx.session.root):
            return
        if not counts.get("_exact", True):
            self.refreshed.setText("Counting took too long; the previous totals were kept. Choose Refresh now to try again.")
            return

        def show(key: str) -> str:
            value = counts.get(key)
            return "—" if value is None else f"{int(value):,}"

        for key in self.tiles:
            self.tiles[key].set_value(show(key))
        if counts.get("media_pending") is not None and counts.get("media_downloading") is not None:
            self.tiles["media_pending"].set_value(f"{int(counts['media_pending']) + int(counts['media_downloading']):,}")
        self.accounting.setText(format_capture_accounting(counts))
        self.refreshed.setText("Exact totals read at " + datetime.now().strftime("%H:%M:%S"))

    # ----------------------------------------------------------------- feed
    def append_entry(self, entry: ActivityEntry) -> None:
        level = self.feed_filter.currentData() or "all"
        needle = self.feed_search.text().casefold().strip()
        if (level != "all" and entry.level != level) or (needle and needle not in entry.message.casefold()):
            return
        at_bottom = self.feed_list.verticalScrollBar().value() >= self.feed_list.verticalScrollBar().maximum() - 2
        self.feed_list.addItem(self._item(entry))
        while self.feed_list.count() > FEED_LIMIT:
            self.feed_list.takeItem(0)
        if at_bottom:
            self.feed_list.scrollToBottom()

    def render_feed(self) -> None:
        entries = self.ctx.feed.filtered(self.feed_filter.currentData() or "all", self.feed_search.text())
        self.feed_list.setUpdatesEnabled(False)
        self.feed_list.clear()
        for entry in entries[-FEED_LIMIT:]:
            self.feed_list.addItem(self._item(entry))
        self.feed_list.setUpdatesEnabled(True)
        self.feed_list.scrollToBottom()

    def _item(self, entry: ActivityEntry) -> QListWidgetItem:
        item = QListWidgetItem(f"{entry.time_text()}  {entry.message}")
        tokens = current_theme()
        if entry.level == "problem":
            item.setForeground(QColor(tokens.danger))
        elif entry.level == "notice":
            item.setForeground(QColor(tokens.warning))
        item.setToolTip(entry.message)
        return item

    def copy_feed(self) -> None:
        selected = self.feed_list.selectedItems()
        items = selected or [self.feed_list.item(index) for index in range(self.feed_list.count())]
        QApplication.clipboard().setText("\n".join(item.text() for item in items))
        self.ctx.status("Activity copied.")
