"""Reusable building blocks for Archive Scout pages."""
from __future__ import annotations

from typing import Callable, Iterable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTableView, QToolButton,
    QVBoxLayout, QWidget,
)


def label(text: str = "", role: str | None = None, *, wrap: bool = True, selectable: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(wrap)
    # Labels never interpret archive-derived text as rich text.
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    return widget


def button(text: str, slot: Callable | None = None, *, kind: str | None = None, tooltip: str = "",
           shortcut: str | None = None, name: str | None = None) -> QPushButton:
    widget = QPushButton(text)
    if kind:
        widget.setProperty("kind", kind)
    if slot is not None:
        widget.clicked.connect(lambda _checked=False: slot())
    if tooltip:
        widget.setToolTip(tooltip)
    widget.setAccessibleName(text.replace("&", "").replace("…", ""))
    if tooltip:
        widget.setAccessibleDescription(tooltip)
    if shortcut:
        widget.setShortcut(QKeySequence(shortcut))
    if name:
        widget.setObjectName(name)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def shortcut(parent: QWidget, sequence: str, slot: Callable) -> QShortcut:
    item = QShortcut(QKeySequence(sequence), parent)
    item.setContext(Qt.ShortcutContext.WindowShortcut)
    item.activated.connect(slot)
    return item


def hbox(*widgets, spacing: int = 8, stretch_end: bool = False) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        if widget is None:
            layout.addStretch(1)
        elif isinstance(widget, QLabel) and widget.wordWrap():
            # A wrapping label beside buttons must take the free width, or it
            # wraps into a narrow column.
            layout.addWidget(widget, 3)
        elif isinstance(widget, QWidget):
            layout.addWidget(widget)
        else:
            layout.addLayout(widget)
    if stretch_end:
        layout.addStretch(1)
    return layout


class ReflowGrid(QWidget):
    """A grid of equal cells that drops columns as the space narrows.

    Used for button and tile groups so nothing is clipped at small window sizes or
    large text sizes. Hidden items take no cell; call :meth:`relayout` after
    changing visibility.
    """

    def __init__(self, max_columns: int = 3, spacing: int = 8, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.max_columns = max(1, max_columns)
        self.spacing = spacing
        self.items: list[QWidget] = []
        self.columns = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)

    def add(self, widget: QWidget) -> QWidget:
        self.items.append(widget)
        self.grid.addWidget(widget, len(self.items) - 1, 0)
        self.relayout(force=True)
        return widget

    def cell_width(self) -> int:
        visible = [item for item in self.items if not item.isHidden()] or self.items
        return max((item.sizeHint().width() for item in visible), default=0)

    def columns_for(self, width: int) -> int:
        cell = max(1, self.cell_width())
        return max(1, min(self.max_columns, (width + self.spacing) // (cell + self.spacing)))

    def relayout(self, force: bool = False) -> None:
        self.setMinimumWidth(self.cell_width())
        columns = self.columns_for(self.width()) if self.width() > 0 else self.max_columns
        if columns == self.columns and not force:
            return
        self.columns = columns
        for item in self.items:
            self.grid.removeWidget(item)
        visible = [item for item in self.items if not item.isHidden()]
        for index, item in enumerate(visible):
            self.grid.addWidget(item, index // columns, index % columns)
        for column in range(self.max_columns):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self.relayout()


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 16)
        self.body.setSpacing(10)
        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        if title:
            self.title_label = label(title, "cardTitle")
            self.title_label.setAccessibleName(title)
            self.header.addWidget(self.title_label, 1)
            self.body.addLayout(self.header)
            if subtitle:
                self.subtitle_label = label(subtitle, "muted")
                self.body.addWidget(self.subtitle_label)
        if title:
            self.setAccessibleName(title)

    def add(self, item) -> None:
        if isinstance(item, QWidget):
            self.body.addWidget(item)
        else:
            self.body.addLayout(item)

    def add_header_widget(self, widget: QWidget) -> None:
        self.header.addWidget(widget)


class Banner(QFrame):
    """Inline message with optional actions; hidden until shown."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("banner", "info")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.text = label("", selectable=True)
        self.text.setAccessibleName("Notice")
        layout.addWidget(self.text, 1)
        self.actions = QHBoxLayout()
        layout.addLayout(self.actions)
        self.hide()

    def show_message(self, text: str, kind: str = "info", actions: Iterable[tuple[str, Callable]] = ()) -> None:
        self.setProperty("banner", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self.text.setText(text)
        while self.actions.count():
            item = self.actions.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for caption, slot in actions:
            self.actions.addWidget(button(caption, slot))
        self.show()

    def clear(self) -> None:
        self.hide()
        self.text.clear()


class StatTile(QFrame):
    def __init__(self, caption: str, hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(2)
        self.value = label("—", "statValue", wrap=False)
        self.caption = label(caption, "statLabel")
        layout.addWidget(self.value)
        layout.addWidget(self.caption)
        self.setToolTip(hint)
        self.setAccessibleName(caption)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, text: str) -> None:
        self.value.setText(text)
        self.value.setAccessibleName(f"{self.caption.text()}: {text}")


class Collapsible(QWidget):
    """A titled section that can be opened and closed from the keyboard."""

    toggled = Signal(bool)

    def __init__(self, title: str, content: QWidget, *, opened: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(opened)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.toggle.setAccessibleName(title)
        self.toggle.toggled.connect(self._toggled)
        self.content = content
        self.content.setVisible(opened)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.content)

    def _toggled(self, opened: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.content.setVisible(opened)
        self.toggled.emit(opened)

    def set_open(self, opened: bool) -> None:
        self.toggle.setChecked(opened)


class LineListEdit(QPlainTextEdit):
    """One entry per line; used for websites, keywords and filters."""

    def __init__(self, placeholder: str = "", *, rows: int = 5, accessible: str = "") -> None:
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        metrics = self.fontMetrics()
        self.setMinimumHeight(metrics.lineSpacing() * rows + 14)
        if accessible:
            self.setAccessibleName(accessible)

    def lines(self) -> list[str]:
        return [line.strip() for line in self.toPlainText().splitlines() if line.strip()]

    def set_lines(self, values: Iterable[str]) -> None:
        self.setPlainText("\n".join(str(value) for value in values))

    def current_line(self) -> str:
        return self.textCursor().block().text().strip()


class ReadOnlyText(QPlainTextEdit):
    """Inert text display: archive content is shown as plain text only."""

    def __init__(self, accessible: str = "", placeholder: str = "") -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setPlaceholderText(placeholder)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        if accessible:
            self.setAccessibleName(accessible)


def form() -> QFormLayout:
    layout = QFormLayout()
    layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    layout.setHorizontalSpacing(14)
    layout.setVerticalSpacing(10)
    return layout


def add_row(layout: QFormLayout, caption: str, widget: QWidget, help_text: str = "") -> QWidget:
    widget.setAccessibleName(caption)
    if help_text:
        widget.setToolTip(help_text)
        widget.setAccessibleDescription(help_text)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        # The help text takes the row's full width even when the control is
        # narrow (spin boxes), so it never wraps into a clipped column.
        holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        grows = widget.sizePolicy().horizontalPolicy() in (QSizePolicy.Policy.Expanding,
                                                           QSizePolicy.Policy.MinimumExpanding)
        if not grows:
            column.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            column.addWidget(widget)
        column.addWidget(label(help_text, "muted"))
        layout.addRow(caption, holder)
    else:
        layout.addRow(caption, widget)
    return widget


def spin(minimum: int, maximum: int, value: int = 0, suffix: str = "") -> QSpinBox:
    widget = QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(suffix)
    widget.setGroupSeparatorShown(True)
    return widget


def dspin(minimum: float, maximum: float, value: float = 0.0, *, decimals: int = 3, step: float = 0.125,
          suffix: str = "") -> QDoubleSpinBox:
    widget = QDoubleSpinBox()
    widget.setRange(minimum, maximum)
    widget.setDecimals(decimals)
    widget.setSingleStep(step)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def combo(items: Iterable[tuple[str, object]]) -> QComboBox:
    widget = QComboBox()
    for text, data in items:
        widget.addItem(text, data)
    return widget


def set_combo_data(widget: QComboBox, value) -> None:
    index = widget.findData(value)
    widget.setCurrentIndex(index if index >= 0 else 0)


def check(text: str, tooltip: str = "") -> QCheckBox:
    widget = QCheckBox(text)
    if tooltip:
        widget.setToolTip(tooltip)
        widget.setAccessibleDescription(tooltip)
    return widget


class ScrollPage(QScrollArea):
    """Scrollable page body with a readable maximum width."""

    def __init__(self, max_width: int = 1180) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer = QWidget()
        outer.setObjectName("PageBody")
        row = QHBoxLayout(outer)
        row.setContentsMargins(28, 22, 28, 28)
        self.inner = QWidget()
        self.inner.setMaximumWidth(max_width)
        self.layout_ = QVBoxLayout(self.inner)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(16)
        row.addWidget(self.inner, 1)
        self.setWidget(outer)

    def add(self, item, stretch: int = 0) -> None:
        if isinstance(item, QWidget):
            self.layout_.addWidget(item, stretch)
        else:
            self.layout_.addLayout(item, stretch)

    def finish(self) -> None:
        self.layout_.addStretch(1)


def page_header(title: str, subtitle: str) -> QWidget:
    holder = QWidget()
    column = QVBoxLayout(holder)
    column.setContentsMargins(0, 0, 0, 4)
    column.setSpacing(4)
    heading = label(title, "pageTitle")
    heading.setAccessibleName(title)
    column.addWidget(heading)
    column.addWidget(label(subtitle, "muted"))
    return holder


class KeyValueGrid(QWidget):
    def __init__(self, columns: int = 2) -> None:
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(6)
        self.columns = max(1, columns)
        self._labels: dict[str, QLabel] = {}

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        if [key for key, _ in rows] != list(self._labels):
            while self.grid.count():
                item = self.grid.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self._labels.clear()
            for index, (key, _value) in enumerate(rows):
                row, column = divmod(index, self.columns)
                self.grid.addWidget(label(key, "muted", wrap=False), row, column * 2)
                value = label("", wrap=False, selectable=True)
                self.grid.addWidget(value, row, column * 2 + 1)
                self._labels[key] = value
        for key, value in rows:
            self._labels[key].setText(value)
            self._labels[key].setAccessibleName(f"{key}: {value}")


class RowsModel(QAbstractTableModel):
    """Table model over dict rows. Values are shown as plain display text."""

    def __init__(self, columns: list[tuple[str, str]], formatters: dict[str, Callable] | None = None,
                 colors: Callable[[dict], str | None] | None = None) -> None:
        super().__init__()
        self.columns = columns
        self.formatters = formatters or {}
        self.colors = colors
        self.rows: list[dict] = []

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 (Qt API)
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.columns)

    def value(self, row: dict, key: str):
        formatter = self.formatters.get(key)
        return formatter(row) if formatter else row.get(key)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        key = self.columns[index.column()][0]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            value = self.value(row, key)
            return "" if value is None else str(value)
        if role == Qt.ItemDataRole.UserRole:
            value = self.value(row, key)
            return value if isinstance(value, (int, float)) else str(value or "").casefold()
        if role == Qt.ItemDataRole.ForegroundRole and self.colors is not None:
            from PySide6.QtGui import QColor
            color = self.colors(row)
            return QColor(color) if color else None
        return None

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section][1]
        return None


class RowsTable(QTableView):
    activated_row = Signal(dict)
    selection_changed_rows = Signal(list)

    def __init__(self, columns: list[tuple[str, str]], *, formatters=None, colors=None, multi: bool = False,
                 accessible: str = "", stretch_column: str | None = None) -> None:
        super().__init__()
        self.model_ = RowsModel(columns, formatters, colors)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model_)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.setModel(self.proxy)
        self.setSortingEnabled(True)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multi
                              else QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 12)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(stretch_column is None)
        if stretch_column is not None:
            keys = [key for key, _ in columns]
            if stretch_column in keys:
                header.setSectionResizeMode(keys.index(stretch_column), QHeaderView.ResizeMode.Stretch)
        if accessible:
            self.setAccessibleName(accessible)
        self.doubleClicked.connect(self._activated)
        self.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed_rows.emit(self.selected_rows()))

    def set_rows(self, rows: list[dict]) -> None:
        self.model_.set_rows(rows)
        self.resizeColumnsToContents()
        header = self.horizontalHeader()
        for column in range(self.model_.columnCount()):
            if header.sectionResizeMode(column) != QHeaderView.ResizeMode.Stretch:
                header.resizeSection(column, min(header.sectionSize(column), 420))

    def rows(self) -> list[dict]:
        return list(self.model_.rows)

    def selected_rows(self) -> list[dict]:
        rows = []
        for index in self.selectionModel().selectedRows():
            source = self.proxy.mapToSource(index)
            if source.isValid():
                rows.append(self.model_.rows[source.row()])
        return rows

    def current_row(self) -> dict | None:
        rows = self.selected_rows()
        return rows[0] if rows else None

    def select_index(self, position: int) -> None:
        if 0 <= position < self.proxy.rowCount():
            index = self.proxy.index(position, 0)
            self.setCurrentIndex(index)
            self.selectRow(position)
            self.scrollTo(index)

    def view_position(self, row: dict) -> int:
        for position in range(self.proxy.rowCount()):
            source = self.proxy.mapToSource(self.proxy.index(position, 0))
            if self.model_.rows[source.row()] is row:
                return position
        return -1

    def ordered_rows(self) -> list[dict]:
        return [self.model_.rows[self.proxy.mapToSource(self.proxy.index(position, 0)).row()]
                for position in range(self.proxy.rowCount())]

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self._activated(self.currentIndex())
            return
        super().keyPressEvent(event)

    def _activated(self, index: QModelIndex) -> None:
        source = self.proxy.mapToSource(index)
        if source.isValid():
            self.activated_row.emit(self.model_.rows[source.row()])


class Pager(QWidget):
    changed = Signal(int)

    def __init__(self, noun: str = "items") -> None:
        super().__init__()
        self.page = 0
        self.last = 0
        self.noun = noun
        self.previous = button("Previous", self._previous, tooltip="Show the previous page")
        self.next = button("Next", self._next, tooltip="Show the next page")
        self.text = label("", "muted", wrap=False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.previous)
        layout.addWidget(self.next)
        self.update_state(0, 0, 100)

    def update_state(self, page: int, total: int, page_size: int) -> None:
        self.page = page
        self.last = max(0, (total - 1) // max(1, page_size))
        self.text.setText(f"Page {page + 1} of {self.last + 1} · {total:,} {self.noun}")
        self.previous.setEnabled(page > 0)
        self.next.setEnabled(page < self.last)

    def _previous(self) -> None:
        if self.page > 0:
            self.changed.emit(self.page - 1)

    def _next(self) -> None:
        if self.page < self.last:
            self.changed.emit(self.page + 1)


def empty_state(text: str) -> QLabel:
    widget = label(text, "muted")
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setMinimumHeight(80)
    return widget
