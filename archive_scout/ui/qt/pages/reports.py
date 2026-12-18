"""Reports: what reports contain, writing them, and the history of scans."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QFileDialog, QGridLayout, QInputDialog, QWidget

from ....config import REPORT_FIELD_NAMES, REPORT_OUTPUT_NAMES, ProjectConfig, ReportConfig
from ... import queries
from ...operations_catalog import BY_MODE
from ..widgets import Card, Collapsible, Pager, RowsTable, add_row, button, check, combo, form, hbox, label, set_combo_data, spin
from .base import Page

OUTPUT_LABELS = {
    "matches_ranked": "Ranked matches", "matched_urls": "Matched addresses", "wayback_urls": "Wayback links for matches",
    "interesting_links": "Interesting links", "keyword_counts": "Keyword counts", "all_indexed_urls": "Every found address",
    "errors": "Errors", "site_issues": "Site issues", "summary": "Summary", "media_indexed": "Media found",
    "media_downloaded": "Media preserved", "media_wayback_urls": "Media Wayback links", "media_errors": "Media errors",
    "media_summary": "Media summary",
}
SUPPORTED_FIELDS = {
    "matches_ranked": set(REPORT_FIELD_NAMES["matches_ranked"]), "matched_urls": {"original_url"},
    "wayback_urls": {"wayback_url"}, "interesting_links": {"source_url", "link"}, "keyword_counts": {"count", "keyword"},
    "all_indexed_urls": {"timestamp", "mime_type", "state", "original_url"}, "errors": set(REPORT_FIELD_NAMES["errors"]),
    "site_issues": set(REPORT_FIELD_NAMES["site_issues"]), "summary": set(REPORT_FIELD_NAMES["summary"]) - {"bodies_searched"},
    "media_indexed": set(REPORT_FIELD_NAMES["media_indexed"]), "media_downloaded": set(REPORT_FIELD_NAMES["media_downloaded"]),
    "media_wayback_urls": set(REPORT_FIELD_NAMES["media_wayback_urls"]), "media_errors": set(REPORT_FIELD_NAMES["media_errors"]),
    "media_summary": set(REPORT_FIELD_NAMES["media_summary"]),
}
HISTORY_PAGE = 100


class ReportsPage(Page):
    key = "reports"
    title = "Reports"
    subtitle = "Write reports from what this project has preserved, and manage earlier scans."

    def build(self) -> None:
        self.fields: dict[str, set[str]] = {name: set(values) for name, values in REPORT_FIELD_NAMES.items()}
        self.history_page = 0
        write = Card("Write reports", "A snapshot copies the current results into a new dated folder. It can be written while "
                                      "an operation is running and never changes the project.")
        self.snapshot_button = button("Write a report snapshot now", self.write_snapshot, kind="primary")
        self.rebuild_button = button(BY_MODE["report"].title, lambda: self.ctx.start_operation("report"),
                                     tooltip=BY_MODE["report"].summary)
        write.add(hbox(self.snapshot_button, self.rebuild_button,
                       button("Open reports folder", lambda: self.ctx.open_project_subfolder("reports")), None))
        self.add(write)

        contents = Card("What reports include")
        contents.add(hbox(label("Quick choices:", wrap=False), button("Everything", lambda: self.preset("all")),
                          button("Matched addresses only", lambda: self.preset("urls")),
                          button("Every found address only", lambda: self.preset("index_urls")),
                          button("Nothing", lambda: self.preset("none")), None))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        self.outputs: dict[str, QCheckBox] = {}
        for index, name in enumerate(REPORT_OUTPUT_NAMES):
            box = check(OUTPUT_LABELS.get(name, name))
            self.outputs[name] = box
            grid.addWidget(box, index // 3, index % 3)
        contents.add(grid)
        layout = form()
        self.sort = combo([("Highest score first", "score"), ("Oldest first", "oldest"), ("Newest first", "newest"),
                           ("By address", "url")])
        add_row(layout, "Order of matches", self.sort)
        self.max_matches = spin(0, 10_000_000, 0)
        self.max_matches.setSpecialValueText("No limit")
        add_row(layout, "Most matches listed", self.max_matches)
        contents.add(layout)

        detail = QWidget()
        detail_layout = form()
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail.setLayout(detail_layout)
        self.snippets = spin(0, 1000, 0)
        self.snippets.setSpecialValueText("No limit")
        add_row(detail_layout, "Snippets per match", self.snippets)
        self.snippet_chars = spin(0, 100000, 0)
        self.snippet_chars.setSpecialValueText("No limit")
        add_row(detail_layout, "Characters per snippet", self.snippet_chars)
        self.links = spin(0, 100000, 0)
        self.links.setSpecialValueText("No limit")
        add_row(detail_layout, "Links per page", self.links)
        self.retain = check("Keep full match details for future scans",
                            "Turning this off makes future scans smaller. It never deletes existing evidence or reviews.")
        add_row(detail_layout, "Storage", self.retain)
        self.domains = check("Collect every domain mentioned in preserved pages")
        add_row(detail_layout, "Domains", self.domains)
        self.field_output = combo([(OUTPUT_LABELS.get(name, name), name) for name in REPORT_OUTPUT_NAMES])
        self.field_output.currentIndexChanged.connect(self._show_fields)
        add_row(detail_layout, "Columns for", self.field_output)
        self.field_grid_holder = QWidget()
        self.field_grid = QGridLayout(self.field_grid_holder)
        self.field_grid.setContentsMargins(0, 0, 0, 0)
        detail_layout.addRow("", self.field_grid_holder)
        self.detail = Collapsible("Snippets, columns and storage", detail)
        contents.add(self.detail)
        self.add(contents)

        history = Card("Scan history", "Each scan keeps its matches, reviews, notes and tags.")
        self.history = RowsTable(
            [("id", "#"), ("name", "Name"), ("keyword_set_name", "Keyword set"), ("status", "Status"), ("started_at", "Started"),
             ("document_count", "Pages"), ("match_count", "Matches"), ("duration", "Duration"), ("source_operation", "Started by")],
            formatters={"duration": lambda row: f"{float(row.get('duration_seconds') or 0):.1f} s",
                        "started_at": lambda row: queries.display_time(row.get("started_at")),
                        "name": lambda row: row.get("name") or ""},
            multi=True, accessible="Scan history", stretch_column="name")
        self.history.setMinimumHeight(240)
        history.add(self.history)
        self.history_pager = Pager("scans")
        self.history_pager.changed.connect(self._history_page_changed)
        history.add(self.history_pager)
        history.add(hbox(button("Rename…", self.rename_scan), button("Compare two scans…", self.compare_scans),
                         button("Write reports for this scan", self.scan_snapshot), button("Refresh", self.load_history),
                         None, button("Delete scan…", self.delete_scan, kind="danger")))
        self.add(history)

        self.watch(self.sort, self.max_matches, self.snippets, self.snippet_chars, self.links, self.retain, self.domains,
                   *self.outputs.values())
        self._show_fields()

    # -------------------------------------------------------------- config
    def _show_fields(self) -> None:
        while self.field_grid.count():
            item = self.field_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        output = self.field_output.currentData() or REPORT_OUTPUT_NAMES[0]
        supported = SUPPORTED_FIELDS.get(output, set())
        for index, name in enumerate(REPORT_FIELD_NAMES.get(output, ())):
            text = name.replace("_", " ") + ("" if name in supported else " (not used by this report)")
            box = check(text)
            box.setChecked(name in self.fields[output])
            box.setEnabled(name in supported)
            box.toggled.connect(lambda on, output=output, name=name: self._field_toggled(output, name, on))
            self.field_grid.addWidget(box, index // 3, index % 3)

    def _field_toggled(self, output: str, name: str, enabled: bool) -> None:
        (self.fields[output].add if enabled else self.fields[output].discard)(name)
        self._edited()

    def preset(self, which: str) -> None:
        for name, box in self.outputs.items():
            box.setChecked(which == "all" or (which == "urls" and name == "matched_urls")
                           or (which == "index_urls" and name == "all_indexed_urls"))
            if which in {"all", "urls"}:
                self.fields[name] = set(REPORT_FIELD_NAMES[name])
            elif which == "index_urls" and name == "all_indexed_urls":
                self.fields[name] = {"original_url"}
        self._show_fields()
        self.ctx.mark_dirty()

    def report_config(self) -> ReportConfig:
        return ReportConfig(
            outputs=[name for name, box in self.outputs.items() if box.isChecked()],
            fields={name: [value for value in REPORT_FIELD_NAMES[name] if value in self.fields[name]] for name in REPORT_FIELD_NAMES},
            retain_scan_details=self.retain.isChecked(), sort_order=self.sort.currentData() or "score",
            max_matches=int(self.max_matches.value()), snippet_limit=int(self.snippets.value()),
            snippet_chars=int(self.snippet_chars.value()), link_limit=int(self.links.value()),
        ).normalized()

    def load_config(self, config: ProjectConfig) -> None:
        report = config.report if isinstance(config.report, ReportConfig) else ReportConfig(**config.report)
        report = report.normalized()
        with self.loading():
            for name, box in self.outputs.items():
                box.setChecked(name in report.outputs)
            self.fields = {name: set(report.fields_for(name)) for name in REPORT_FIELD_NAMES}
            set_combo_data(self.sort, report.sort_order)
            self.max_matches.setValue(report.max_matches)
            self.snippets.setValue(report.snippet_limit)
            self.snippet_chars.setValue(report.snippet_chars)
            self.links.setValue(report.link_limit)
            self.retain.setChecked(report.retain_scan_details)
            self.domains.setChecked(bool(config.extract_domains))
            self._show_fields()

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        return replace(config, report=self.report_config(), extract_domains=self.domains.isChecked())

    def set_advanced(self, enabled: bool) -> None:
        self.detail.setVisible(enabled)

    def run_state_changed(self, running: bool) -> None:
        self.rebuild_button.setEnabled(not running)

    def project_opened(self) -> None:
        self.history.set_rows([])
        self.load_history()

    def operation_finished(self, kind: str) -> None:
        self.load_history()

    def refresh(self) -> None:
        self.load_history()

    # ------------------------------------------------------------ snapshots
    def write_snapshot(self, scan_id: int | None = None) -> None:
        try:
            config = self.ctx.controller.config if self.ctx.controller.is_running() and self.ctx.controller.config else self.ctx.collect_config()
            config = replace(config, report=self.report_config())
            self.ctx.controller.write_snapshot(config, scan_id)
        except (ValueError, RuntimeError) as exc:
            self.ctx.error(str(exc))
            return
        self.snapshot_button.setEnabled(False)
        self.ctx.status("Writing report snapshot…")

    def snapshot_finished(self, ok: bool, text: str) -> None:
        self.snapshot_button.setEnabled(True)
        if ok:
            self.ctx.feed_message(f"Report snapshot written to {text}")
            self.ctx.info_with_folder("Report snapshot written.", Path(text))
        else:
            self.ctx.feed_message("Report snapshot failed: " + text, "problem")
            self.ctx.error("The report snapshot could not be written: " + text)

    # -------------------------------------------------------------- history
    def load_history(self) -> None:
        if not self.ctx.has_database():
            return
        root, page = self.ctx.session.root, self.history_page
        self.ctx.tasks.run("history", lambda: queries.history_page(root, page, HISTORY_PAGE), self._history_loaded,
                           lambda error: self.ctx.status(f"Scan history could not be read: {error}"))

    def _history_loaded(self, result) -> None:
        rows, total, page = result
        self.history_page = page
        self.history.set_rows(rows)
        self.history_pager.update_state(page, total, HISTORY_PAGE)

    def _history_page_changed(self, page: int) -> None:
        self.history_page = page
        self.load_history()

    def _one_scan(self) -> dict | None:
        rows = self.history.selected_rows()
        if len(rows) != 1:
            self.ctx.info("Select one scan first.")
            return None
        return rows[0]

    def rename_scan(self) -> None:
        row = self._one_scan()
        if not row:
            return
        name, ok = QInputDialog.getText(self, "Rename scan", "New name:", text=row.get("name") or "")
        if ok:
            root = self.ctx.session.root
            self.ctx.tasks.run("history-write", lambda: queries.rename_scan(root, int(row["id"]), name),
                               lambda _r: (self.load_history(), self.ctx.scans_changed()), self.ctx.error)

    def delete_scan(self) -> None:
        row = self._one_scan()
        if not row:
            return
        if not self.ctx.confirm(f"Delete scan #{row['id']} with its matches, reviews, notes and tags? "
                                "Preserved pages stay in the project. This cannot be undone.", "Delete scan"):
            return
        root = self.ctx.session.root
        self.ctx.tasks.run("history-write", lambda: queries.delete_scan(root, int(row["id"])),
                           lambda _r: (self.load_history(), self.ctx.scans_changed()), self.ctx.error)

    def compare_scans(self) -> None:
        rows = self.history.selected_rows()
        if len(rows) != 2:
            self.ctx.info("Select exactly two scans to compare (hold Ctrl or Shift).")
            return
        first, second = int(rows[0]["id"]), int(rows[1]["id"])
        path, _ = QFileDialog.getSaveFileName(self, "Save comparison", f"scan-{first}-vs-{second}.txt", "Text (*.txt)")
        if not path:
            return
        root = self.ctx.session.root

        def work():
            from ....reports.compare import generate_scan_comparison
            with queries.read_only(root) as database:
                return generate_scan_comparison(database, first, second, Path(path))

        self.ctx.tasks.run("compare", work, lambda result: self.ctx.info_with_folder("Comparison written.", Path(result).parent),
                           lambda error: self.ctx.error(f"The comparison failed: {error}"))

    def scan_snapshot(self) -> None:
        row = self._one_scan()
        if row:
            self.write_snapshot(int(row["id"]))
