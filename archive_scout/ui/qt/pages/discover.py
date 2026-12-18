"""Discover: which websites and dates to look for, and finding captures."""
from __future__ import annotations

import urllib.parse
from dataclasses import replace

from PySide6.QtWidgets import QLineEdit, QWidget, QVBoxLayout

from ....cdx.parameters import build_cdx_params, cdx_year_window
from ....config import ProjectConfig
from ....constants import CDX_URL
from ...operations_catalog import operations_for
from ...project_state import MATCH_TYPES, display_date, with_dates
from ..widgets import Card, Collapsible, LineListEdit, add_row, button, check, combo, dspin, form, hbox, label, set_combo_data, spin
from .base import Page


class DiscoverPage(Page):
    key = "discover"
    title = "Discover"
    subtitle = "Choose the websites and dates to look for, then find what the Wayback Machine holds."

    def build(self) -> None:
        self.target_settings: dict[str, dict] = {}
        sites = Card("Websites", "One address pattern per line. Use example.com/* for one site, "
                                 "*.example.com/* to include its subdomains, or example.com/forum/* for one section.")
        self.targets = LineListEdit("example.com/*\n*.example.org/*", rows=6, accessible="Websites")
        self.targets.textChanged.connect(self._update_override_status)
        self.targets.cursorPositionChanged.connect(self._update_override_status)
        self.override_status = label("", "muted")
        sites.add(self.targets)
        sites.add(hbox(self.override_status, None, button("Settings for this website…", self.edit_override,
                       tooltip="Give the website on the current line its own dates, workers or delays.")))
        self.add(sites)

        dates = Card("Dates", "Captures from the start of the first date to the end of the last date are included. "
                              "Type a year (2004), a month (2004-06) or a day (2004-06-30).")
        layout = form()
        self.from_date = QLineEdit()
        self.to_date = QLineEdit()
        add_row(layout, "From", self.from_date)
        add_row(layout, "To", self.to_date)
        dates.add(layout)
        self.add(dates)

        find = Card("Find captures", "Finding captures only lists addresses; nothing is downloaded yet.")
        self.buttons = []
        for item in operations_for("discover"):
            widget = button(item.title, lambda mode=item.mode: self.ctx.start_operation(mode),
                            kind="primary" if item.mode == "index" else None, tooltip=item.summary)
            widget.setProperty("advanced", item.advanced)
            self.buttons.append(widget)
        find.add(hbox(*self.buttons, None))
        self.add(find)

        advanced = QWidget()
        column = QVBoxLayout(advanced)
        column.setContentsMargins(0, 0, 0, 0)
        layout = form()
        self.filters = LineListEdit("statuscode:200", rows=3, accessible="Index filters")
        add_row(layout, "Filters", self.filters, "Wayback index filters, one per line. statuscode:200 keeps successful captures.")
        self.collapse_urlkey = check("One capture per address in the date range (collapse by URL key)")
        self.collapse_digest = check("Skip captures whose content did not change (collapse by digest)")
        add_row(layout, "Duplicates", self.collapse_urlkey)
        layout.addRow("", self.collapse_digest)
        self.match_type = combo([("Automatic" if value == "" else value, value) for value in MATCH_TYPES])
        add_row(layout, "Address matching", self.match_type, "How each website pattern is matched. Automatic reads the pattern.")
        self.scope = combo([("Across the whole date range", "range"), ("Separately for each year", "year")])
        add_row(layout, "Index scope", self.scope, "Each year separately finds more versions of the same address, with more requests.")
        self.page_size = spin(1, 10_000_000, 100000)
        add_row(layout, "Results per index request", self.page_size)
        self.extra = LineListEdit("key=value", rows=2, accessible="Extra index parameters")
        add_row(layout, "Extra parameters", self.extra, "Advanced Wayback index parameters, one key=value per line.")
        self.skip_slow = check("Move on from a website whose index takes too long, and come back to it later")
        self.slow_minutes = dspin(1, 1440, 10, decimals=0, step=5, suffix=" min")
        add_row(layout, "Slow websites", self.skip_slow)
        layout.addRow("Time limit", self.slow_minutes)
        column.addLayout(layout)
        column.addLayout(hbox(button("Preview the first index request", self.preview,
                                     tooltip="Show the exact Wayback index address for the first website."), None))
        self.advanced = Collapsible("Index request options", advanced)
        self.add(self.advanced)

        self.watch(self.targets, self.from_date, self.to_date, self.filters, self.collapse_urlkey, self.collapse_digest,
                   self.match_type, self.scope, self.page_size, self.extra, self.skip_slow, self.slow_minutes)

    # ------------------------------------------------------------------ config
    def load_config(self, config: ProjectConfig) -> None:
        with self.loading():
            self.targets.set_lines(config.targets)
            self.target_settings = {key: dict(value) for key, value in (config.target_settings or {}).items()}
            self.from_date.setText(display_date(config.from_date))
            self.to_date.setText(display_date(config.to_date, end=True))
            self.filters.set_lines(config.cdx_filters)
            self.collapse_urlkey.setChecked("urlkey" in config.cdx_collapses)
            self.collapse_digest.setChecked("digest" in config.cdx_collapses)
            set_combo_data(self.match_type, config.cdx_match_type or "")
            set_combo_data(self.scope, config.text_collapse_scope)
            self.page_size.setValue(int(config.page_size))
            self.extra.set_lines(config.cdx_extra_params)
            self.skip_slow.setChecked(bool(config.skip_slow_index_targets))
            self.slow_minutes.setValue(float(config.index_target_minutes))
        self._update_override_status()

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        try:
            config = with_dates(config, self.from_date.text(), self.to_date.text())
        except ValueError as exc:
            raise ValueError(f"Discover › Dates: {exc}") from exc
        collapses = [value for value, on in (("urlkey", self.collapse_urlkey.isChecked()),
                                             ("digest", self.collapse_digest.isChecked())) if on]
        targets = self.targets.lines()
        settings = {key: value for key, value in self.target_settings.items() if key in targets and value}
        return replace(config, targets=targets, target_settings=settings, cdx_filters=self.filters.lines(),
                       cdx_collapses=collapses, cdx_match_type=self.match_type.currentData() or "",
                       text_collapse_scope=self.scope.currentData() or "range", page_size=int(self.page_size.value()),
                       cdx_extra_params=self.extra.lines(), skip_slow_index_targets=self.skip_slow.isChecked(),
                       index_target_minutes=float(self.slow_minutes.value()))

    def set_advanced(self, enabled: bool) -> None:
        self.advanced.setVisible(enabled)
        for widget in self.buttons:
            if widget.property("advanced"):
                widget.setVisible(enabled)

    def run_state_changed(self, running: bool) -> None:
        for widget in self.buttons:
            widget.setEnabled(not running)

    # ------------------------------------------------------------- overrides
    def _update_override_status(self) -> None:
        line = self.targets.current_line()
        count = sum(1 for key in self.target_settings if key in self.targets.lines())
        if line and line in self.target_settings:
            text = f"“{line}” has its own settings."
        elif line:
            text = f"“{line}” uses the project settings."
        else:
            text = "Place the cursor on a website to give it its own settings."
        if count:
            text += f" {count} website(s) have their own settings."
        self.override_status.setText(text)

    def edit_override(self) -> None:
        from ..dialogs.simple import TargetOverrideDialog
        line = self.targets.current_line()
        if not line:
            self.ctx.info("Place the cursor on a website line first.")
            return
        dialog = TargetOverrideDialog(line, self.target_settings.get(line) or {}, self)
        if dialog.exec():
            if dialog.result_values:
                self.target_settings[line] = dialog.result_values
            else:
                self.target_settings.pop(line, None)
            self.ctx.mark_dirty()
            self._update_override_status()

    # --------------------------------------------------------------- preview
    def preview(self) -> None:
        try:
            config = self.ctx.collect_config()
            if not config.targets:
                raise ValueError("Add a website first.")
            config = config.for_target(config.targets[0])
            window = ((config.from_date, config.to_date) if config.text_collapse_scope == "range"
                      else cdx_year_window(config, config.from_year))
            if not window:
                raise ValueError("The dates do not contain a year that can be indexed.")
            url = CDX_URL + "?" + urllib.parse.urlencode(
                build_cdx_params(config, config.targets[0], window[0], window[1]), doseq=True)
        except ValueError as exc:
            self.ctx.error(str(exc))
            return
        from ..dialogs.simple import TextViewer
        TextViewer("First index request", url, self, note="This is the request Archive Scout sends first. "
                   "It is shown as text and is not opened.").exec()
