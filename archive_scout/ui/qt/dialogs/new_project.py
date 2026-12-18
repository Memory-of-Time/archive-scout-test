"""Guided creation of a new project: folder, websites, dates, media, keywords, review."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QLineEdit, QRadioButton, QVBoxLayout, QWizard, QWizardPage

from ....defaults import PRESETS
from ...keyword_sets import lines
from ...project_state import default_media_config, new_project_config, parse_dates, project_summary
from ..widgets import LineListEdit, add_row, button, check, combo, form, label

DEFAULT_PARENT = Path.home() / "Downloads" / "Archive Scout"


class _FolderPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Where should the project live?")
        self.setSubTitle("Everything Archive Scout finds and preserves is kept in this folder.")
        layout = QVBoxLayout(self)
        grid = form()
        self.folder = QLineEdit(str(DEFAULT_PARENT / "New project"))
        self.folder.textChanged.connect(self._changed)
        add_row(grid, "Project folder", self.folder)
        grid.addRow("", button("Choose…", self._browse))
        self.preset = combo([(name, name) for name in sorted(PRESETS, key=lambda name: name != "Blank project")])
        add_row(grid, "Start from", self.preset, "A blank project, or a saved example with websites and keywords filled in.")
        layout.addLayout(grid)
        self.note = label("", "muted")
        layout.addWidget(self.note)
        self._changed()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose or create the project folder", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def _changed(self) -> None:
        path = Path(self.folder.text().strip()).expanduser() if self.folder.text().strip() else None
        if path is None:
            self.note.setText("Type or choose a folder.")
        elif (path / "project.json").exists():
            self.note.setText("This folder already holds an Archive Scout project. Choose another folder, "
                              "or cancel and use Open project.")
        elif path.exists() and any(path.iterdir()):
            self.note.setText("This folder is not empty. The project files will be added next to what is there.")
        else:
            self.note.setText("The folder will be created if it does not exist.")
        self.completeChanged.emit()

    def isComplete(self) -> bool:  # noqa: N802 (Qt API)
        text = self.folder.text().strip()
        return bool(text) and not (Path(text).expanduser() / "project.json").exists()

    def chosen(self) -> Path:
        return Path(self.folder.text().strip()).expanduser()


class _SitesPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Which websites?")
        self.setSubTitle("One address pattern per line. You can add or change websites later on the Discover page.")
        layout = QVBoxLayout(self)
        self.sites = LineListEdit("example.com/*", rows=8, accessible="Websites")
        self.sites.textChanged.connect(self.completeChanged)
        layout.addWidget(self.sites)
        layout.addWidget(label("Examples: example.com/* for one website, *.example.com/* to include subdomains, "
                               "example.com/forum/* for one section.", "muted"))

    def isComplete(self) -> bool:  # noqa: N802
        return bool(self.sites.lines())


class _DatesPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Which dates?")
        self.setSubTitle("Captures from the start of the first date to the end of the last date are included.")
        layout = QVBoxLayout(self)
        grid = form()
        self.start = QLineEdit("2000")
        self.end = QLineEdit("2010")
        add_row(grid, "From", self.start, "A year (2004), month (2004-06) or day (2004-06-30).")
        add_row(grid, "To", self.end)
        layout.addLayout(grid)
        self.error = label("", "muted")
        layout.addWidget(self.error)
        self.start.textChanged.connect(self.completeChanged)
        self.end.textChanged.connect(self.completeChanged)

    def isComplete(self) -> bool:  # noqa: N802
        try:
            parse_dates(self.start.text(), self.end.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            return False
        self.error.setText("")
        return True


class _PreservePage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("What should be preserved?")
        self.setSubTitle("Text pages are always preserved. Images and videos are optional.")
        layout = QVBoxLayout(self)
        text = check("Text pages")
        text.setChecked(True)
        text.setEnabled(False)
        self.images = check("Images")
        self.videos = check("Videos")
        self.embedded = check("Media linked inside preserved pages")
        self.embedded.setChecked(True)
        self.external = check("…including media hosted on other websites")
        for widget in (text, self.images, self.videos, self.embedded, self.external):
            layout.addWidget(widget)
        layout.addWidget(label("Archived websites can contain illegal material. Preserve media only from large, "
                               "well-known websites to reduce your risk.", "muted"))
        self.images.toggled.connect(self._toggled)
        self.videos.toggled.connect(self._toggled)
        self.embedded.toggled.connect(self._toggled)
        self._toggled()

    def _toggled(self) -> None:
        media = self.images.isChecked() or self.videos.isChecked()
        self.embedded.setEnabled(media)
        self.external.setEnabled(media and self.embedded.isChecked())

    def media(self):
        enabled = self.images.isChecked() or self.videos.isChecked()
        return default_media_config(enabled=enabled, images=self.images.isChecked() or not enabled,
                                    videos=self.videos.isChecked() or not enabled, embedded=self.embedded.isChecked(),
                                    external=enabled and self.embedded.isChecked() and self.external.isChecked())


class _KeywordsPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Anything to look for? (optional)")
        self.setSubTitle("Keywords let Archive Scout search preserved pages and rank what matches. "
                         "Leave this empty to preserve pages without searching.")
        layout = QVBoxLayout(self)
        grid = form()
        self.name = QLineEdit("Current keywords")
        add_row(grid, "Keyword set name", self.name)
        layout.addLayout(grid)
        self.rules = LineListEdit("one word or phrase per line", rows=8, accessible="Keywords")
        layout.addWidget(self.rules)


class _ReviewPage(QWizardPage):
    def __init__(self, wizard: "NewProjectWizard") -> None:
        super().__init__()
        self.wizard_ = wizard
        self.setTitle("Review and start")
        self.setSubTitle("Check the summary. Everything can be changed later.")
        layout = QVBoxLayout(self)
        self.summary = label("", selectable=True)
        layout.addWidget(self.summary)
        self.start_now = QRadioButton("Create the project and start now")
        self.create_only = QRadioButton("Create the project only")
        self.start_now.setChecked(True)
        layout.addWidget(self.start_now)
        layout.addWidget(self.create_only)
        self.what = label("", "muted")
        layout.addWidget(self.what)
        layout.addStretch(1)

    def initializePage(self) -> None:  # noqa: N802
        try:
            config = self.wizard_.build_config()
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        self.summary.setText("\n\n".join(f"{key}\n{value}" for key, value in project_summary(config)))
        if config.selected_keyword_sets():
            self.what.setText("Starting runs the complete workflow: find captures, preserve pages, search them and write reports.")
        else:
            self.what.setText("Starting finds captures and preserves pages. Add keywords later to search them.")


class NewProjectWizard(QWizard):
    def __init__(self, parent=None, folder: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New project")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setButtonText(QWizard.WizardButton.FinishButton, "Create project")
        self.resize(720, 560)
        self.folder_page = _FolderPage()
        if folder is not None:
            self.folder_page.folder.setText(str(folder))
        self.sites_page = _SitesPage()
        self.dates_page = _DatesPage()
        self.preserve_page = _PreservePage()
        self.keywords_page = _KeywordsPage()
        self.review_page = _ReviewPage(self)
        for page in (self.folder_page, self.sites_page, self.dates_page, self.preserve_page, self.keywords_page, self.review_page):
            self.addPage(page)
        self.folder_page.preset.currentIndexChanged.connect(self._preset_changed)

    def _preset_changed(self) -> None:
        values = PRESETS.get(self.folder_page.preset.currentData() or "", {})
        if values.get("targets") and not self.sites_page.sites.lines():
            self.sites_page.sites.set_lines(values["targets"])
        if values.get("keywords") and not self.keywords_page.rules.lines():
            self.keywords_page.rules.set_lines(values["keywords"])
        self.dates_page.start.setText(str(values.get("from_date", values.get("from_year", "2000"))))
        self.dates_page.end.setText(str(values.get("to_date", values.get("to_year", "2010"))))

    def build_config(self):
        return new_project_config(
            self.folder_page.chosen(), preset=self.folder_page.preset.currentData() or "Blank project",
            targets=self.sites_page.sites.lines(), keywords=lines(self.keywords_page.rules.toPlainText()),
            keyword_set_name=self.keywords_page.name.text().strip() or "Current keywords",
            from_date=self.dates_page.start.text(), to_date=self.dates_page.end.text(),
            media=self.preserve_page.media())

    def start_requested(self) -> bool:
        return self.review_page.start_now.isChecked()
