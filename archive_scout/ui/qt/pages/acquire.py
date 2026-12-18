"""Acquire: how pages and media are preserved, and the runs that do it."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QWidget

from ....config import MediaConfig, ProjectConfig
from ...operations_catalog import operations_for
from ..widgets import Card, Collapsible, LineListEdit, ReflowGrid, add_row, button, check, combo, dspin, form, hbox, label, set_combo_data, spin
from .base import Page

MEDIA_SAFETY = (
    "Archived websites can contain illegal material. Preserve media only from large, well-known websites to reduce "
    "your risk. If you find suspected illegal content, email info@archive.org with the subject “Site abuse”, naming "
    "the subdomain or directory where it appears (or the domain, if most of the site is affected). Leave files and "
    "direct file links out of the report."
)


class AcquirePage(Page):
    key = "acquire"
    title = "Acquire"
    subtitle = "Decide what to preserve and how fast, then save pages and media to this project."

    def build(self) -> None:
        runs = Card("Preserve", "Each run keeps checkpoints, so it can be stopped and resumed without losing work.")
        self.buttons = []
        self.button_grid = grid = ReflowGrid(3)
        for item in operations_for("acquire"):
            widget = button(item.title, lambda mode=item.mode: self.ctx.start_operation(mode),
                            kind="primary" if item.mode == "all" else None, tooltip=item.summary)
            widget.setProperty("advanced", item.advanced)
            self.buttons.append(widget)
            grid.add(widget)
        runs.add(grid)
        self.add(runs)

        pages = Card("Text pages")
        layout = form()
        self.workers = spin(1, 64, 10)
        add_row(layout, "Parallel downloads", self.workers, "10 is a fast default. The shared request spacing below still applies.")
        self.max_file = dspin(0.1, 4096, 25, decimals=1, step=5, suffix=" MB")
        add_row(layout, "Largest page to save", self.max_file)
        self.redirects = check("Follow archived redirects, including to other websites",
                               "Off: a page that redirects is skipped at its first redirect. On: archived destinations "
                               "are followed. Live-web destinations are always blocked.")
        add_row(layout, "Redirects", self.redirects)
        pages.add(layout)
        pacing = QWidget()
        pacing_layout = form()
        pacing_layout.setContentsMargins(0, 0, 0, 0)
        pacing.setLayout(pacing_layout)
        self.cdx_delay = dspin(0, 120, 1.5, step=0.25, suffix=" s")
        add_row(pacing_layout, "Spacing between index requests", self.cdx_delay, "2.5 s is about 24 requests a minute, shared by all workers.")
        self.download_delay = dspin(0, 60, 0.125, step=0.125, suffix=" s")
        add_row(pacing_layout, "Spacing between page downloads", self.download_delay, "0.125 s is about 8 downloads a second, shared by all workers.")
        self.rate_base = dspin(0, 3600, 5, step=1, suffix=" s")
        add_row(pacing_layout, "Wait after a slow-down request (429/503)", self.rate_base)
        self.rate_max = dspin(0, 3600, 5, step=1, suffix=" s")
        add_row(pacing_layout, "Longest single slow-down wait", self.rate_max)
        self.rate_total = dspin(0, 1440, 15, decimals=1, step=1, suffix=" min")
        add_row(pacing_layout, "Pause safely after waiting", self.rate_total,
                "If the Wayback Machine keeps asking to slow down for this long, the run pauses with its queue saved. 0 means never.")
        self.pacing = Collapsible("Request pacing", pacing)
        pages.add(self.pacing)
        self.add(pages)

        media = Card("Images and videos", "Media is optional. Text pages are always preserved first.")
        self.media_enabled = check("Also preserve images and videos during full runs")
        self.images = check("Images")
        self.videos = check("Videos")
        self.embedded = check("Find media linked inside saved pages")
        self.external = check("Include linked media hosted on other websites")
        media.add(self.media_enabled)
        media.add(hbox(self.images, self.videos, None))
        media.add(self.embedded)
        media.add(self.external)
        layout = form()
        self.strategy = combo([("Earliest capture of each file", "earliest"), ("Latest capture of each file", "latest"),
                               ("Every capture", "all")])
        add_row(layout, "Which capture", self.strategy)
        self.media_max = dspin(1, 100000, 500, decimals=0, step=50, suffix=" MB")
        add_row(layout, "Largest media file", self.media_max)
        media.add(layout)
        extra = QWidget()
        extra_layout = form()
        extra_layout.setContentsMargins(0, 0, 0, 0)
        extra.setLayout(extra_layout)
        self.media_targets = LineListEdit("Leave empty to use the websites on the Discover page", rows=3, accessible="Media websites")
        add_row(extra_layout, "Media websites", self.media_targets)
        self.extensions = LineListEdit("jpg\npng\nmp4", rows=4, accessible="File types to include")
        add_row(extra_layout, "File types", self.extensions, "One file extension per line.")
        self.media_more = Collapsible("Media websites and file types", extra)
        media.add(self.media_more)
        safety = label(MEDIA_SAFETY, "muted", selectable=True)
        safety.setAccessibleName("Media safety")
        media.add(safety)
        self.add(media)

        self.media_enabled.toggled.connect(self._media_toggled)
        self.embedded.toggled.connect(self._media_toggled)
        for widget in (self.media_enabled, self.images, self.videos, self.strategy, self.extensions):
            signal = getattr(widget, "toggled", None) or getattr(widget, "currentIndexChanged", None) or widget.textChanged
            signal.connect(self._media_policy_changed)
        self.watch(self.workers, self.max_file, self.redirects, self.cdx_delay, self.download_delay, self.rate_base,
                   self.rate_max, self.rate_total, self.media_enabled, self.images, self.videos, self.embedded,
                   self.external, self.strategy, self.media_max, self.media_targets, self.extensions)
        self._exclude: list[str] = []
        self._preserve_paths = False

    def _media_toggled(self) -> None:
        self.external.setEnabled(self.embedded.isChecked())

    def _media_policy_changed(self, *_args) -> None:
        if not self._loading:
            self.ctx.media_policy_changed()

    def load_config(self, config: ProjectConfig) -> None:
        media = config.media.normalized()
        with self.loading():
            self.workers.setValue(int(config.workers))
            self.max_file.setValue(float(config.max_file_mb))
            self.redirects.setChecked(bool(config.download_external_redirects))
            self.cdx_delay.setValue(float(config.cdx_delay))
            self.download_delay.setValue(float(config.download_delay))
            self.rate_base.setValue(float(config.rate_limit_base_pause))
            self.rate_max.setValue(float(config.rate_limit_max_pause))
            self.rate_total.setValue(float(config.rate_limit_max_wait) / 60.0)
            self.media_enabled.setChecked(media.enabled)
            self.images.setChecked(media.include_images)
            self.videos.setChecked(media.include_videos)
            self.embedded.setChecked(media.discover_embedded)
            self.external.setChecked(media.allow_external_embeds)
            set_combo_data(self.strategy, media.snapshot_strategy)
            self.media_max.setValue(float(media.max_file_mb))
            self.media_targets.set_lines(media.targets)
            self.extensions.set_lines(media.include_extensions)
        self._exclude = list(media.exclude_extensions)
        self._preserve_paths = bool(media.preserve_paths)
        self._media_toggled()

    def media_config(self) -> MediaConfig:
        return MediaConfig(
            enabled=self.media_enabled.isChecked(), targets=self.media_targets.lines(),
            include_images=self.images.isChecked(), include_videos=self.videos.isChecked(),
            include_extensions=self.extensions.lines(), exclude_extensions=list(self._exclude),
            discover_embedded=self.embedded.isChecked(), allow_external_embeds=self.external.isChecked(),
            snapshot_strategy=self.strategy.currentData() or "earliest", max_file_mb=float(self.media_max.value()),
            preserve_paths=self._preserve_paths,
        )

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        return replace(config, workers=int(self.workers.value()), max_file_mb=float(self.max_file.value()),
                       download_external_redirects=self.redirects.isChecked(), cdx_delay=float(self.cdx_delay.value()),
                       download_delay=float(self.download_delay.value()),
                       rate_limit_base_pause=float(self.rate_base.value()),
                       rate_limit_max_pause=float(self.rate_max.value()),
                       rate_limit_max_wait=float(self.rate_total.value()) * 60.0, media=self.media_config())

    def set_advanced(self, enabled: bool) -> None:
        self.pacing.setVisible(enabled)
        self.media_more.setVisible(enabled)
        for widget in self.buttons:
            if widget.property("advanced"):
                widget.setVisible(enabled)
        self.button_grid.relayout(force=True)

    def run_state_changed(self, running: bool) -> None:
        for widget in self.buttons:
            widget.setEnabled(not running)
