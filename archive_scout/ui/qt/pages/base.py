"""Base class shared by every page of the main window."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget,
)

from ....config import ProjectConfig
from ..widgets import ScrollPage, page_header

if TYPE_CHECKING:
    from ..shell import AppContext


class Page(QWidget):
    key = ""
    title = ""
    subtitle = ""
    scrolls = True

    def __init__(self, ctx: "AppContext") -> None:
        super().__init__()
        self.ctx = ctx
        self._loading = False
        self.setAccessibleName(self.title)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        if self.scrolls:
            self.body = ScrollPage()
            outer.addWidget(self.body)
            self.body.add(page_header(self.title, self.subtitle))
        else:
            self.body = None
            holder = QWidget()
            holder.setObjectName("PageBody")
            self.plain = QVBoxLayout(holder)
            self.plain.setContentsMargins(28, 22, 28, 16)
            self.plain.setSpacing(14)
            self.plain.addWidget(page_header(self.title, self.subtitle))
            outer.addWidget(holder)
        self.build()
        if self.body is not None:
            self.body.finish()

    # -- to override -----------------------------------------------------------
    def build(self) -> None:
        pass

    def load_config(self, config: ProjectConfig) -> None:
        pass

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        return config

    def project_opened(self) -> None:
        pass

    def run_state_changed(self, running: bool) -> None:
        pass

    def operation_finished(self, kind: str) -> None:
        pass

    def set_advanced(self, enabled: bool) -> None:
        pass

    def shown(self) -> None:
        pass

    # -- helpers ---------------------------------------------------------------
    def add(self, item, stretch: int = 0) -> None:
        if self.body is not None:
            self.body.add(item, stretch)
        elif isinstance(item, QWidget):
            self.plain.addWidget(item, stretch)
        else:
            self.plain.addLayout(item, stretch)

    def loading(self) -> "_Loading":
        return _Loading(self)

    def watch(self, *widgets: QWidget) -> None:
        """Mark the project changed when a person edits one of these widgets."""
        for widget in widgets:
            if isinstance(widget, QPlainTextEdit):
                widget.textChanged.connect(self._edited)
            elif isinstance(widget, QLineEdit):
                widget.textEdited.connect(self._edited)
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                widget.valueChanged.connect(self._edited)
            elif isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self._edited)
            elif isinstance(widget, QAbstractButton):
                widget.toggled.connect(self._edited)

    def _edited(self, *_args) -> None:
        if not self._loading:
            self.ctx.mark_dirty()


class _Loading:
    def __init__(self, page: Page) -> None:
        self.page = page

    def __enter__(self):
        self.previous = self.page._loading
        self.page._loading = True
        return self

    def __exit__(self, *_exc) -> None:
        self.page._loading = self.previous
