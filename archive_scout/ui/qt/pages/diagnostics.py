"""Errors & Diagnostics: problems recorded in the project and support exports."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QSplitter, QTabWidget, QVBoxLayout, QWidget

from ... import queries
from ...operations_catalog import BY_MODE
from ..widgets import Card, Pager, ReadOnlyText, RowsTable, button, combo, hbox, label, set_combo_data
from .base import Page

STATUS_FILTERS = (("Open", "open"), ("Resolved", "resolved"), ("Ignored", "ignored"), ("All", "all"))
PAGE_SIZE = 100


class DiagnosticsPage(Page):
    key = "diagnostics"
    title = "Errors & Diagnostics"
    subtitle = "Problems recorded while finding and preserving captures. Nothing here is deleted automatically."
    scrolls = False

    def build(self) -> None:
        self.error_page = 0
        self.status_filter = combo(STATUS_FILTERS)
        self.status_filter.setAccessibleName("Show problems that are")
        self.category_filter = combo([("Every category", "")])
        self.category_filter.setAccessibleName("Category")
        self.status_filter.activated.connect(lambda _i: self.refresh(reset=True))
        self.category_filter.activated.connect(lambda _i: self.refresh(reset=True))
        self.add(hbox(label("Show", wrap=False), self.status_filter, self.category_filter,
                      button("Refresh", lambda: self.refresh(reset=True), tooltip="F5"), None))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._errors_tab(), "Page and media errors")
        self.tabs.addTab(self._issues_tab(), "Site issues")
        self.tabs.addTab(self._diagnostics_tab(), "Diagnostics")
        self.add(self.tabs, 1)

    def _errors_tab(self) -> QWidget:
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 10, 0, 0)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.errors = RowsTable(
            [("operation", "Step"), ("category", "Category"), ("attempt_count", "Attempts"), ("retry", "Can retry"),
             ("last_seen", "Last seen"), ("location", "Address or file"), ("message", "Cause")],
            formatters={"retry": lambda row: "Yes" if row.get("retryable") else "No (unavailable)",
                        "last_seen": lambda row: queries.display_time(row.get("last_seen")),
                        "location": queries.error_location},
            multi=True, accessible="Errors", stretch_column="location")
        self.errors.selection_changed_rows.connect(self._error_selected)
        self.error_detail = ReadOnlyText("Error details", "Select an error to see its details.")
        splitter.addWidget(self.errors)
        splitter.addWidget(self.error_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        column.addWidget(splitter, 1)
        self.error_pager = Pager("errors")
        self.error_pager.changed.connect(self._error_page_changed)
        column.addWidget(self.error_pager)
        self.retry_button = button("Retry selected…", self.retry_selected, kind="primary",
                                   tooltip="Try the selected pages or media again. Valid preserved pages are searched again first.")
        self.retry_downloads = button(BY_MODE["retry_download_errors"].title, lambda: self.ctx.start_operation("retry_download_errors"),
                                      tooltip=BY_MODE["retry_download_errors"].summary)
        self.ignore_button = button("Ignore selected", lambda: self.set_ignored(True),
                                    tooltip="Hide these errors from the open list. They stay in the database and reports.")
        self.unignore_button = button("Stop ignoring", lambda: self.set_ignored(False))
        column.addLayout(hbox(self.retry_button, self.retry_downloads, self.ignore_button, self.unignore_button, None,
                              button("Save details…", self.export_details)))
        return holder

    def _issues_tab(self) -> QWidget:
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 10, 0, 0)
        column.addWidget(label("Site issues summarise repeated problems with one website, such as blocked or missing pages.", "muted"))
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.issues = RowsTable(
            [("host", "Website"), ("stage", "Step"), ("category", "Category"), ("http_status", "HTTP"),
             ("occurrence_count", "Times"), ("last_seen", "Last seen"), ("message", "Message")],
            formatters={"http_status": lambda row: row.get("http_status") or "",
                        "last_seen": lambda row: queries.display_time(row.get("last_seen"))},
            multi=True, accessible="Site issues", stretch_column="message")
        self.issues.selection_changed_rows.connect(self._issue_selected)
        self.issue_detail = ReadOnlyText("Site issue details")
        splitter.addWidget(self.issues)
        splitter.addWidget(self.issue_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        column.addWidget(splitter, 1)
        column.addLayout(hbox(button("Mark selected as resolved", self.resolve_selected), None))
        return holder

    def _diagnostics_tab(self) -> QWidget:
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 10, 0, 0)
        card = Card("Support package", BY_MODE["diagnostics"].summary + " Secrets are removed from settings.")
        self.diagnostics_button = button(BY_MODE["diagnostics"].title, lambda: self.ctx.start_operation("diagnostics"), kind="primary")
        card.add(hbox(self.diagnostics_button, button("Open diagnostics folder", lambda: self.ctx.open_project_subfolder("diagnostics")), None))
        column.addWidget(card)
        column.addStretch(1)
        return holder

    # ------------------------------------------------------------- loading
    def project_opened(self) -> None:
        self.errors.set_rows([])
        self.issues.set_rows([])
        self.error_detail.clear()
        self.issue_detail.clear()
        self.refresh(reset=True)

    def operation_finished(self, kind: str) -> None:
        self.refresh()

    def run_state_changed(self, running: bool) -> None:
        for widget in (self.retry_button, self.retry_downloads, self.diagnostics_button):
            widget.setEnabled(not running)

    def refresh(self, reset: bool = False) -> None:
        if not self.ctx.has_database():
            return
        if reset:
            self.error_page = 0
        root, status, category, page = (self.ctx.session.root, self.status_filter.currentData(),
                                         self.category_filter.currentData() or "", self.error_page)
        self.unignore_button.setVisible(status == "ignored")
        self.ignore_button.setVisible(status != "ignored")

        def work():
            return (queries.error_categories(root),
                    queries.errors_page(root, status=status, category=category, page=page, page_size=PAGE_SIZE),
                    queries.site_issues(root, status=status, category=category))

        self.ctx.tasks.run("errors", work, self._loaded, lambda error: self.ctx.status(f"Errors could not be read: {error}"))

    def _loaded(self, result) -> None:
        categories, (rows, total, page), issues = result
        selected = self.category_filter.currentData() or ""
        self.category_filter.clear()
        self.category_filter.addItem("Every category", "")
        for value in categories:
            self.category_filter.addItem(value, value)
        set_combo_data(self.category_filter, selected)
        self.error_page = page
        self.errors.set_rows(rows)
        self.error_pager.update_state(page, total, PAGE_SIZE)
        self.issues.set_rows(issues)
        self.error_detail.clear()
        self.issue_detail.clear()

    def _error_page_changed(self, page: int) -> None:
        self.error_page = page
        self.refresh()

    def _error_selected(self, rows: list[dict]) -> None:
        self.error_detail.setPlainText(queries.format_error_detail(rows[0]) if rows else "")

    def _issue_selected(self, rows: list[dict]) -> None:
        self.issue_detail.setPlainText(queries.format_site_issue_detail(rows[0]) if rows else "")

    # ------------------------------------------------------------- actions
    def retry_selected(self) -> None:
        plan = queries.plan_retry(self.errors.selected_rows())
        if plan.empty:
            self.ctx.info("Select one or more page or media errors to retry.")
            return
        if plan.unavailable_count:
            box = QMessageBox(QMessageBox.Icon.Question, "Retry selected",
                              f"{plan.unavailable_count:,} of the selected items were confirmed unavailable by the Wayback "
                              "Machine (missing, excluded or blocked). Retrying them is unlikely to succeed.", parent=self)
            skip = box.addButton("Retry the others", QMessageBox.ButtonRole.AcceptRole)
            include = box.addButton("Retry all selected", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(skip)
            box.exec()
            if box.clickedButton() is skip:
                plan = plan.without_unavailable()
            elif box.clickedButton() is not include:
                return
            if plan.empty:
                self.ctx.info("Nothing is left to retry.")
                return
        mode = "retry_errors" if plan.capture_ids else "media_retry"

        def prepare(config):
            return replace(config, retry_capture_ids=list(plan.capture_ids), retry_media_capture_ids=list(plan.media_ids))

        self.ctx.start_operation(mode, prepare=prepare)

    def set_ignored(self, ignored: bool) -> None:
        ids = [int(row["id"]) for row in self.errors.selected_rows()]
        if not ids:
            return
        root = self.ctx.session.root
        self.ctx.tasks.run("errors-write", lambda: queries.ignore(root, ids, ignored), lambda _r: self.refresh(),
                           lambda error: self.ctx.error(str(error)))

    def resolve_selected(self) -> None:
        ids = [int(row["id"]) for row in self.issues.selected_rows()]
        if not ids:
            return
        root = self.ctx.session.root
        self.ctx.tasks.run("issues-write", lambda: queries.resolve_issues(root, ids), lambda _r: self.refresh(),
                           lambda error: self.ctx.error(str(error)))

    def export_details(self) -> None:
        text = self.error_detail.toPlainText() if self.tabs.currentIndex() == 0 else self.issue_detail.toPlainText()
        if not text:
            self.ctx.info("Select an error or site issue first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save details", "archive-scout-error-details.txt", "Text (*.txt)")
        if path:
            try:
                Path(path).write_text(text + "\n", encoding="utf-8")
            except OSError as exc:
                self.ctx.error(str(exc))
