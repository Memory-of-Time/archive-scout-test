"""Search & Scan: keyword sets, hitlist, and reviewing the results."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit, QSplitter,
    QTabWidget, QVBoxLayout, QWidget,
)

from ....config import KeywordSetConfig, ProjectConfig
from ...keyword_sets import (
    add_keyword_set, enforce_active_keyword_set_selection, read_keyword_file, save_keyword_editor_state, unique_set_name,
)
from ...operations_catalog import operations_for
from ... import queries
from ..theme import REVIEW_COLORS, current as current_theme
from ..widgets import (
    Card, LineListEdit, Pager, ReadOnlyText, RowsTable, add_row, button, check, combo, form, hbox, label, set_combo_data,
    shortcut, spin,
)
from .base import Page

RULE_HELP = ("One rule per line. Start a line with required:, exclude:, exact:, regex: or high: to change how it "
             "counts. Add options after a bar, for example: archive footage | weight=3 | whole | case | label=Footage.")
PAGE_SIZE = 200


class SearchPage(Page):
    key = "search"
    title = "Search & Scan"
    subtitle = "Choose what to look for in preserved pages, then review what matched."
    scrolls = False

    def build(self) -> None:
        self.keyword_sets: list[dict] = []
        self.current_set = -1
        self.scan_map: dict[int, dict] = {}
        self.result_page = 0
        self.mode = "scan"  # or "fulltext"
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_results(), "Results")
        self.tabs.addTab(self._build_keywords(), "Keywords and searching")
        self.add(self.tabs, 1)
        shortcut(self, "Ctrl+Return", self.save_review)
        shortcut(self, "Ctrl+J", self.next_unreviewed)

    # ============================================================== keywords
    def _build_keywords(self) -> QWidget:
        from ..widgets import ScrollPage
        page = ScrollPage()
        sets = Card("Keyword sets", "A keyword set is a named list of rules. One set is used by the next scan.")
        self.set_box = QComboBox()
        self.set_box.setAccessibleName("Keyword set")
        self.set_box.activated.connect(self._switch_set)
        self.use_next = check("Use this set in the next scan",
                              "Only the open set can be used; turning it on turns off older selections.")
        self.use_next.toggled.connect(self._use_next_toggled)
        sets.add(hbox(label("Set", wrap=False), self.set_box, self.use_next, None))
        sets.add(hbox(button("New…", self.new_set), button("Duplicate", self.duplicate_set), button("Rename…", self.rename_set),
                      button("Import…", self.import_set), button("Export…", self.export_set),
                      button("Delete…", self.delete_set, kind="danger"), None))
        self.rules = LineListEdit("archive footage\nrequired: interview\nexclude: advertisement", rows=10,
                                  accessible="Keyword rules")
        sets.add(self.rules)
        sets.add(label(RULE_HELP, "muted"))
        layout = form()
        self.minimum_score = spin(0, 100000, 1)
        add_row(layout, "Lowest score to keep", self.minimum_score, "Pages scoring below this are not listed as matches.")
        sets.add(layout)
        page.add(sets)

        hit = Card("Quick hitlist search", "Looks for literal words in every found address and preserved page without "
                   "downloading anything. Leave both empty to use the keyword set above.")
        self.hitlist = LineListEdit("one word or phrase per line", rows=4, accessible="Hitlist words")
        self.hitlist_file = QLineEdit()
        self.hitlist_file.setPlaceholderText("Optional hitlist file")
        self.hitlist_file.setAccessibleName("Hitlist file")
        hit.add(self.hitlist)
        hit.add(hbox(self.hitlist_file, button("Choose…", self.choose_hitlist)))
        page.add(hit)

        run = Card("Run a search")
        self.run_buttons = []
        for item in operations_for("search"):
            widget = button(item.title, lambda mode=item.mode: self.ctx.start_operation(mode),
                            kind="primary" if item.mode == "rescan" else None, tooltip=item.summary)
            self.run_buttons.append(widget)
        run.add(hbox(*self.run_buttons, None))
        page.add(run)
        page.finish()
        self.watch(self.rules, self.use_next, self.minimum_score, self.hitlist, self.hitlist_file)
        return page

    def _refresh_set_box(self, index: int | None = None) -> None:
        with self.loading():
            self.set_box.clear()
            for item in self.keyword_sets:
                self.set_box.addItem(item["name"])
            if not self.keyword_sets:
                self.current_set = -1
                self.rules.set_lines([])
                self.use_next.setChecked(False)
                self.rules.setEnabled(False)
                self.use_next.setEnabled(False)
                return
            self.rules.setEnabled(True)
            self.use_next.setEnabled(True)
            index = index if index is not None else min(max(self.current_set, 0), len(self.keyword_sets) - 1)
            self.current_set = index
            self.set_box.setCurrentIndex(index)
            self.use_next.setChecked(bool(self.keyword_sets[index].get("selected", True)))
            self.rules.set_lines(self.keyword_sets[index].get("rules") or [])

    def _store_editor(self) -> None:
        save_keyword_editor_state(self.keyword_sets, self.current_set, self.rules.lines(), self.use_next.isChecked())

    def _switch_set(self, index: int) -> None:
        self._store_editor()
        self._refresh_set_box(index)

    def _use_next_toggled(self, enabled: bool) -> None:
        if not self._loading and 0 <= self.current_set < len(self.keyword_sets):
            self._store_editor()

    def new_set(self) -> None:
        self._store_editor()
        name, ok = QInputDialog.getText(self, "New keyword set", "Name for the new keyword set:", text="New keyword set")
        if ok and name.strip():
            self._refresh_set_box(add_keyword_set(self.keyword_sets, name))
            self.ctx.mark_dirty()

    def duplicate_set(self) -> None:
        self._store_editor()
        if self.current_set < 0:
            return
        source = self.keyword_sets[self.current_set]
        self._refresh_set_box(add_keyword_set(self.keyword_sets, source["name"] + " copy", source.get("rules")))
        self.ctx.mark_dirty()

    def rename_set(self) -> None:
        if self.current_set < 0:
            return
        item = self.keyword_sets[self.current_set]
        name, ok = QInputDialog.getText(self, "Rename keyword set", "New name:", text=item["name"])
        if ok and name.strip() and name.strip() != item["name"]:
            others = [entry for index, entry in enumerate(self.keyword_sets) if index != self.current_set]
            item["name"] = unique_set_name(others, name)
            self._store_editor()
            self._refresh_set_box(self.current_set)
            self.ctx.mark_dirty()

    def delete_set(self) -> None:
        if self.current_set < 0:
            return
        name = self.keyword_sets[self.current_set]["name"]
        if not self.ctx.confirm(f"Delete the keyword set “{name}” from this project's settings? "
                                "Earlier scan results that used it are kept.", "Delete set"):
            return
        del self.keyword_sets[self.current_set]
        self._refresh_set_box(max(0, self.current_set - 1))
        self.ctx.mark_dirty()

    def import_set(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import keyword set", "", "Text or JSON (*.txt *.json);;All files (*)")
        if not path:
            return
        try:
            name, rules = read_keyword_file(Path(path))
        except (OSError, ValueError) as exc:
            self.ctx.error(f"Could not import the keyword set: {exc}")
            return
        self._store_editor()
        self._refresh_set_box(add_keyword_set(self.keyword_sets, name, rules))
        self.ctx.mark_dirty()

    def export_set(self) -> None:
        self._store_editor()
        if self.current_set < 0:
            return
        item = self.keyword_sets[self.current_set]
        path, _ = QFileDialog.getSaveFileName(self, "Export keyword set", item["name"] + ".txt", "Text (*.txt)")
        if path:
            try:
                Path(path).write_text("\n".join(item.get("rules") or []) + "\n", encoding="utf-8")
            except OSError as exc:
                self.ctx.error(str(exc))
                return
            self.ctx.status(f"Keyword set exported to {path}")

    def choose_hitlist(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose hitlist file", self.hitlist_file.text(), "Text (*.txt);;All files (*)")
        if path:
            self.hitlist_file.setText(path)
            self.ctx.mark_dirty()

    # ================================================================ results
    def _build_results(self) -> QWidget:
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 12, 0, 0)
        column.setSpacing(10)
        self.scan_box = QComboBox()
        self.scan_box.setAccessibleName("Scan")
        self.scan_box.setMinimumWidth(240)
        self.scan_box.activated.connect(lambda _index: self.load_results(reset=True))
        self.review_filter = combo([("Any review state", "")] + [(text, key) for key, text in queries.REVIEW_LABELS.items()])
        self.review_filter.setAccessibleName("Review state filter")
        self.review_filter.activated.connect(lambda _index: self.load_results(reset=True))
        self.min_filter = spin(0, 100000, 1)
        self.min_filter.setPrefix("Score ≥ ")
        self.min_filter.setAccessibleName("Lowest score shown")
        self.text_filter = QLineEdit()
        self.text_filter.setPlaceholderText("Filter by address or title")
        self.text_filter.setAccessibleName("Filter by address or title")
        self.text_filter.setClearButtonEnabled(True)
        self.text_filter.returnPressed.connect(lambda: self.load_results(reset=True))
        column.addLayout(hbox(label("Scan", wrap=False), self.scan_box, self.review_filter, self.min_filter, self.text_filter,
                              button("Show", lambda: self.load_results(reset=True), tooltip="Apply the filters (F5)")))
        self.fts_query = QLineEdit()
        self.fts_query.setPlaceholderText("Search all preserved text (full-text search)")
        self.fts_query.setAccessibleName("Full-text search")
        self.fts_query.setClearButtonEnabled(True)
        self.fts_query.returnPressed.connect(self.run_fulltext)
        self.fts_field = combo([("Everywhere", "all"), ("Titles", "title"), ("Page text", "body"), ("Addresses", "url")])
        self.fts_field.setAccessibleName("Search in")
        self.fts_domain = QLineEdit()
        self.fts_domain.setPlaceholderText("Only this domain (optional)")
        self.fts_domain.setAccessibleName("Only this domain")
        self.back_button = button("Back to scan results", lambda: self.load_results(reset=True))
        self.back_button.hide()
        column.addLayout(hbox(self.fts_query, self.fts_field, self.fts_domain, button("Search text", self.run_fulltext),
                              self.back_button))
        self.state = label("", "muted")
        column.addWidget(self.state)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.table = RowsTable(
            [("score", "Score"), ("review", "Review"), ("timestamp", "Captured"), ("title", "Title"),
             ("original_url", "Address"), ("hits", "Hits")],
            formatters={"review": lambda row: queries.REVIEW_LABELS.get(row.get("review_status"), "Search result"),
                        "title": lambda row: row.get("title") or "(untitled)",
                        "hits": lambda row: queries.hit_count(row) if row.get("review_status") != "search" else "",
                        "timestamp": lambda row: _timestamp(row.get("timestamp"))},
            colors=self._row_color, accessible="Results", stretch_column="original_url")
        self.table.selection_changed_rows.connect(lambda _rows: self.show_detail())
        self.table.activated_row.connect(lambda _row: self.view_saved())
        splitter.addWidget(self.table)
        splitter.addWidget(self._build_detail())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        column.addWidget(splitter, 1)
        self.pager = Pager("results")
        self.pager.changed.connect(self._page_changed)
        exports = hbox(self.pager, button("Export CSV…", lambda: self.export("csv")), button("Export JSON…", lambda: self.export("json")),
                       button("Export Markdown…", lambda: self.export("markdown")),
                       button("Review package…", self.export_package, tooltip="A .zip with results and saved copies for review elsewhere."))
        column.addLayout(exports)
        return holder

    def _build_detail(self) -> QWidget:
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 0, 0, 0)
        column.setSpacing(8)
        self.detail_title = label("Select a result to review it.", "cardTitle", selectable=True)
        self.detail_address = label("", "muted", selectable=True)
        column.addWidget(self.detail_title)
        column.addWidget(self.detail_address)
        column.addWidget(label("Matching text", "sectionTitle"))
        self.snippets = ReadOnlyText("Matching text", "Matching snippets appear here as plain text.")
        column.addWidget(self.snippets, 2)
        self.review_status = combo([(text, key) for key, text in queries.REVIEW_LABELS.items()])
        self.review_status.setAccessibleName("Review state")
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("tags, separated, by commas")
        self.tags.setAccessibleName("Tags")
        column.addLayout(hbox(self.review_status, self.tags))
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("Your notes about this page")
        self.note.setAccessibleName("Notes")
        self.note.setTabChangesFocus(True)
        column.addWidget(self.note, 1)
        self.save_button = button("Save review", self.save_review, kind="primary", tooltip="Save review, tags and notes (Ctrl+Enter)")
        column.addLayout(hbox(self.save_button, button("Next unreviewed", self.next_unreviewed, tooltip="Ctrl+J"), None))
        column.addLayout(hbox(button("View saved copy", self.view_saved, tooltip="Show the preserved page as plain text"),
                              button("Show in folder", self.show_in_folder),
                              button("Open in Wayback", self.open_wayback, tooltip="Open the archived capture in your browser"), None))
        column.addLayout(hbox(button("Copy address", self.copy_address), button("Redirect destination…", self.redirect_destination),
                              button("Copy details", self.copy_details), None))
        return panel

    def _row_color(self, row: dict) -> str | None:
        return REVIEW_COLORS[current_theme().name].get(row.get("review_status"))

    # -------------------------------------------------------------- loading
    def load_config(self, config: ProjectConfig) -> None:
        with self.loading():
            sets = [item.to_payload() for item in config.normalized_keyword_sets()]
            active = [index for index, item in enumerate(sets) if item.get("selected")]
            if len(active) > 1:
                enforce_active_keyword_set_selection(sets, active[0], True)
            self.keyword_sets = sets
            self.current_set = active[0] if active else 0
            self.minimum_score.setValue(int(config.minimum_score))
            self.min_filter.setValue(int(config.minimum_score))
            self.hitlist.set_lines(config.hitlist_keywords)
            self.hitlist_file.setText(config.hitlist_file)
        self._refresh_set_box(self.current_set if self.keyword_sets else None)

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        self._store_editor()
        sets = [KeywordSetConfig(item["name"], list(item.get("rules") or []), bool(item.get("selected", True)))
                for item in self.keyword_sets]
        return replace(config, keyword_sets=sets,
                       keywords=list(self.keyword_sets[0].get("rules") or []) if self.keyword_sets else [],
                       keyword_set_name=self.keyword_sets[0]["name"] if self.keyword_sets else "Current keywords",
                       minimum_score=int(self.minimum_score.value()), hitlist_keywords=self.hitlist.lines(),
                       hitlist_file=self.hitlist_file.text().strip())

    def project_opened(self) -> None:
        self.table.set_rows([])
        self.show_detail()
        self.scan_box.clear()
        self.load_scans()

    def operation_finished(self, kind: str) -> None:
        self.load_scans()

    def run_state_changed(self, running: bool) -> None:
        for widget in self.run_buttons:
            widget.setEnabled(not running)

    def shown(self) -> None:
        if self.scan_box.count() == 0:
            self.load_scans()

    def refresh(self) -> None:
        self.load_scans()

    def load_scans(self) -> None:
        if not self.ctx.has_database():
            self.state.setText("Nothing has been searched yet. Run a search from the Keywords and searching tab.")
            return
        root = self.ctx.session.root
        self.ctx.tasks.run("scans", lambda: queries.scan_runs(root), self._scans_loaded, self._load_failed)

    def _scans_loaded(self, rows: list[dict]) -> None:
        selected = self.scan_box.currentData()
        self.scan_map = {int(row["id"]): row for row in rows}
        self.scan_box.clear()
        for row in rows:
            self.scan_box.addItem(queries.scan_label(row), int(row["id"]))
        if not rows:
            self.state.setText("No scans yet. Search preserved pages from the Keywords and searching tab.")
            self.table.set_rows([])
            self.pager.update_state(0, 0, PAGE_SIZE)
            return
        if selected is not None:
            set_combo_data(self.scan_box, selected)
        self.load_results(reset=selected is None)

    def _load_failed(self, error: str) -> None:
        self.state.setText(f"Results could not be read: {error}")

    def load_results(self, reset: bool = False) -> None:
        self.mode = "scan"
        self.back_button.hide()
        scan_id = self.scan_box.currentData()
        if scan_id is None or not self.ctx.has_database():
            return
        if reset:
            self.result_page = 0
        root = self.ctx.session.root
        status, minimum, search = self.review_filter.currentData() or "", int(self.min_filter.value()), self.text_filter.text()
        page = self.result_page
        self.state.setText("Loading results…")
        self.ctx.tasks.run("results", lambda: queries.results_page(root, int(scan_id), minimum=minimum, status=status,
                                                                    search=search, page=page, page_size=PAGE_SIZE),
                           self._results_loaded, self._load_failed)

    def _results_loaded(self, result) -> None:
        rows, total, page = result
        self.result_page = page
        self.table.set_rows(rows)
        self.pager.update_state(page, total, PAGE_SIZE)
        self.state.setText(f"{total:,} matching pages in this scan." if total else "No pages match these filters.")
        self.show_detail()

    def _page_changed(self, page: int) -> None:
        self.result_page = page
        self.load_results()

    def run_fulltext(self) -> None:
        query = self.fts_query.text().strip()
        if not query or not self.ctx.has_database():
            return
        root = self.ctx.session.root
        field_name, domain, scan_id = self.fts_field.currentData(), self.fts_domain.text(), self.scan_box.currentData()
        self.state.setText("Searching preserved text…")
        self.ctx.tasks.run("results", lambda: queries.full_text_search(root, query, field_name=field_name, domain=domain,
                                                                        scan_id=scan_id),
                           self._fulltext_loaded, lambda error: self.state.setText(f"Search failed: {error}"))

    def _fulltext_loaded(self, rows: list[dict]) -> None:
        self.mode = "fulltext"
        self.back_button.show()
        self.table.set_rows(rows)
        self.pager.update_state(0, len(rows), max(1, len(rows)))
        self.state.setText(f"{len(rows):,} pages contain this text (up to 500 shown). Full-text results cannot be reviewed; "
                           "find them in a scan to review them.")
        self.show_detail()

    # --------------------------------------------------------------- detail
    def selected(self) -> dict | None:
        return self.table.current_row()

    def show_detail(self) -> None:
        row = self.selected()
        reviewable = bool(row and row.get("id"))
        for widget in (self.review_status, self.tags, self.note, self.save_button):
            widget.setEnabled(reviewable)
        if not row:
            self.detail_title.setText("Select a result to review it.")
            self.detail_address.setText("")
            self.snippets.setPlainText("")
            self.note.setPlainText("")
            self.tags.setText("")
            return
        self.detail_title.setText(row.get("title") or "(untitled)")
        self.detail_address.setText(f"{row.get('original_url') or ''}\nCaptured {_timestamp(row.get('timestamp'))}")
        self.snippets.setPlainText("\n\n".join(queries.snippets(row)))
        set_combo_data(self.review_status, row.get("review_status") if reviewable else "unreviewed")
        self.tags.setText(row.get("tags") or "")
        self.note.setPlainText(row.get("note") or "")

    def save_review(self) -> None:
        row = self.selected()
        if not row or not row.get("id") or self.ctx.session.root is None:
            return
        status, note = self.review_status.currentData(), self.note.toPlainText()
        tags = [value.strip() for value in self.tags.text().split(",")]
        root, match_id = self.ctx.session.root, int(row["id"])

        def done(_result) -> None:
            row.update({"review_status": status, "note": note.strip(),
                        "tags": ", ".join(dict.fromkeys(value for value in tags if value))})
            self.table.model_.layoutChanged.emit()
            self.ctx.status("Review saved.")

        self.ctx.tasks.run(f"review-{match_id}", lambda: queries.save_review(root, match_id, status, note, tags), done,
                           lambda error: self.ctx.error(f"The review was not saved: {error}"))

    def next_unreviewed(self) -> None:
        rows = self.table.ordered_rows()
        if not rows:
            return
        current = self.selected()
        start = (self.table.view_position(current) + 1) if current is not None else 0
        for offset in range(len(rows)):
            position = (start + offset) % len(rows)
            if rows[position].get("review_status", "unreviewed") == "unreviewed":
                self.table.select_index(position)
                self.note.setFocus()
                return
        self.ctx.info("There are no unreviewed results on this page.")

    def _saved_file(self) -> Path | None:
        row = self.selected()
        if not row or self.ctx.session.root is None:
            return None
        path = queries.project_file(self.ctx.session.root, row.get("path"))
        if path is None:
            self.ctx.info("This page's preserved copy is not in the project folder.")
        return path

    def view_saved(self) -> None:
        path = self._saved_file()
        if path is None:
            return
        try:
            text, truncated = queries.read_saved_text(path)
        except OSError as exc:
            self.ctx.error(str(exc))
            return
        from ..dialogs.simple import TextViewer
        note = "The preserved page is shown as plain text. Nothing in it is run or loaded."
        if truncated:
            note += " Only the first 2 MB are shown."
        TextViewer(path.name, text, self, note=note).exec()

    def show_in_folder(self) -> None:
        path = self._saved_file()
        if path is not None:
            self.ctx.open_folder(path.parent)

    def open_wayback(self) -> None:
        row = self.selected()
        link = queries.wayback_link(row) if row else None
        if link:
            QDesktopServices.openUrl(QUrl(link))

    def copy_address(self) -> None:
        row = self.selected()
        if row:
            QApplication.clipboard().setText(str(row.get("original_url") or ""))
            self.ctx.status("Address copied.")

    def redirect_destination(self) -> None:
        row = self.selected()
        destination = str((row or {}).get("final_url") or "")
        if not destination:
            self.ctx.info("No redirect destination was recorded for this capture.")
            return
        if not queries.is_safe_web_link(destination):
            QApplication.clipboard().setText(destination)
            self.ctx.info("The redirect destination is not a web address, so it was copied instead of opened.")
            return
        box = QMessageBox(QMessageBox.Icon.Question, "Redirect destination",
                          "This page redirected to the address below. Opening it loads a live website, not the archive.\n\n"
                          + destination, parent=self)
        open_button = box.addButton("Open in browser", QMessageBox.ButtonRole.AcceptRole)
        copy_button = box.addButton("Copy address", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is open_button:
            QDesktopServices.openUrl(QUrl(destination))
        elif box.clickedButton() is copy_button:
            QApplication.clipboard().setText(destination)

    def copy_details(self) -> None:
        row = self.selected()
        if not row:
            return
        lines = [f"Title: {row.get('title') or '(untitled)'}", f"Address: {row.get('original_url') or ''}",
                 f"Captured: {row.get('timestamp') or ''}", f"Score: {row.get('score')}",
                 f"Review: {queries.REVIEW_LABELS.get(row.get('review_status'), '')}", f"Tags: {row.get('tags') or ''}",
                 f"Notes: {row.get('note') or ''}", "", "Matching text:", *queries.snippets(row)]
        QApplication.clipboard().setText("\n".join(lines))
        self.ctx.status("Result details copied.")

    # -------------------------------------------------------------- exports
    def export(self, format_name: str) -> None:
        scan_id = self.scan_box.currentData()
        if scan_id is None or self.ctx.session.root is None:
            return
        extension = ".md" if format_name == "markdown" else "." + format_name
        path, _ = QFileDialog.getSaveFileName(self, "Export results", f"scan-{scan_id}{extension}")
        if not path:
            return
        root, status, minimum, search = self.ctx.session.root, self.review_filter.currentData() or "", int(self.min_filter.value()), self.text_filter.text()

        def work():
            from ....reports.export import export_scan
            with queries.read_only(root) as database:
                return export_scan(database, int(scan_id), Path(path), format_name, status, minimum, search)

        self.ctx.tasks.run("export", work, lambda result: self.ctx.status(f"Exported to {result}"),
                           lambda error: self.ctx.error(f"Export failed: {error}"))

    def export_package(self) -> None:
        scan_id = self.scan_box.currentData()
        if scan_id is None or self.ctx.session.root is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export review package", f"scan-{scan_id}-review.zip", "Zip (*.zip)")
        if not path:
            return
        root, status, minimum, search = self.ctx.session.root, self.review_filter.currentData() or "", int(self.min_filter.value()), self.text_filter.text()

        def work():
            from ....reports.export import export_review_package
            with queries.read_only(root) as database:
                return export_review_package(database, int(scan_id), Path(path), status, minimum, search)

        self.ctx.tasks.run("export", work, lambda result: self.ctx.status(f"Review package written to {result}"),
                           lambda error: self.ctx.error(f"Export failed: {error}"))


def _timestamp(value) -> str:
    text = str(value or "")
    if len(text) >= 8 and text[:8].isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text
