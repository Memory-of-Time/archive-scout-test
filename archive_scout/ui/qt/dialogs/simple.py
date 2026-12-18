"""Small dialogs: inert text viewer, per-website settings, media list discovery."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QLineEdit, QRadioButton, QVBoxLayout,
)

from ....cdx.media_formats import MEDIA_KINDS
from ....utils import normalize_cdx_date
from ...project_state import OVERRIDE_FIELDS, OVERRIDE_LABELS, parse_target_override
from ..widgets import ReadOnlyText, add_row, button, form, hbox, label


class TextViewer(QDialog):
    """Shows text exactly as text: nothing is rendered, run, or fetched."""

    def __init__(self, title: str, text: str, parent=None, *, note: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 600)
        layout = QVBoxLayout(self)
        if note:
            layout.addWidget(label(note, "muted"))
        self.text = ReadOnlyText(accessible=title)
        self.text.setPlainText(text)
        layout.addWidget(self.text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = buttons.addButton("Copy all", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class TargetOverrideDialog(QDialog):
    def __init__(self, target: str, values: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Website settings")
        self.result_values: dict = dict(values)
        layout = QVBoxLayout(self)
        layout.addWidget(label(f"Settings for {target}", "cardTitle"))
        layout.addWidget(label("Leave a field empty to use the project's setting.", "muted"))
        grid = form()
        self.fields: dict[str, QLineEdit] = {}
        for key in OVERRIDE_FIELDS:
            field = QLineEdit(str(values.get(key, "")))
            self.fields[key] = field
            add_row(grid, OVERRIDE_LABELS[key], field)
        layout.addLayout(grid)
        self.error = label("", "muted")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        clear = buttons.addButton("Use project settings", QDialogButtonBox.ButtonRole.ResetRole)
        clear.clicked.connect(self._clear)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _clear(self) -> None:
        self.result_values = {}
        self.accept()

    def _save(self) -> None:
        try:
            self.result_values = parse_target_override({key: field.text() for key, field in self.fields.items()})
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class MediaListDialog(QDialog):
    """Options for finding media addresses for every domain in a .txt list."""

    def __init__(self, previous: tuple | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find media from a domain list")
        source, kind, start, end = previous or ("", "images", "1996", str(datetime.now().year))
        self.selection: tuple[Path, str, str, str] | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(label("Archive Scout lists image or video addresses for every domain in a text file "
                               "with one *.example.com/* entry per line. Results go to the project's "
                               "reports/domain-media-index folder.", "muted"))
        grid = form()
        self.source = QLineEdit(source)
        browse = button("Choose…", self._browse)
        add_row(grid, "Domain list (.txt)", self.source)
        grid.addRow("", browse)
        self.kinds = {}
        row = []
        for media_kind in MEDIA_KINDS:
            radio = QRadioButton(media_kind.capitalize())
            radio.setChecked(media_kind == (kind or "images"))
            self.kinds[media_kind] = radio
            row.append(radio)
        grid.addRow("Media type", hbox(*row, None))
        self.start = QLineEdit(start)
        self.end = QLineEdit(end)
        add_row(grid, "From", self.start)
        add_row(grid, "To", self.end)
        layout.addLayout(grid)
        self.error = label("", "muted")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose the domain list", self.source.text(), "Text files (*.txt)")
        if path:
            self.source.setText(path)

    def _accept(self) -> None:
        try:
            path = Path(self.source.text().strip()).expanduser()
            if path.suffix.casefold() != ".txt" or not path.is_file():
                raise ValueError("Choose an existing .txt domain list.")
            kind = next(name for name, radio in self.kinds.items() if radio.isChecked())
            start, end = self.start.text().strip(), self.end.text().strip()
            if normalize_cdx_date(start, end=False) > normalize_cdx_date(end, end=True):
                raise ValueError("The start date is after the end date.")
        except (ValueError, StopIteration) as exc:
            self.error.setText(str(exc) or "Choose Images or Videos.")
            return
        self.selection = (path, kind, start, end)
        self.accept()
