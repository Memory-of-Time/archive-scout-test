"""Main window: navigation, project lifecycle, operations and notifications."""
from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QStackedWidget, QVBoxLayout, QWidget,
)

from ...config import ProjectConfig, load_project_config, project_config_from_payload, save_project_config
from ...constants import APP_NAME, VERSION
from ...events import ProgressEvent
from ...runtime import bundled_resource
from .. import queries
from ..operations_catalog import BY_MODE, retired_summary
from ..preferences import LegacyState, Preferences, save_preferences
from ..progress_model import ActivityFeed, format_rate, snapshot_from_event
from ..project_state import check_ready
from ..worker import describe_outcome
from . import theme
from .controller import EngineController
from .pages.acquire import AcquirePage
from .pages.diagnostics import DiagnosticsPage
from .pages.discover import DiscoverPage
from .pages.operations import OperationsPage
from .pages.overview import OverviewPage
from .pages.reports import ReportsPage
from .pages.search import SearchPage
from .pages.settings import SettingsPage
from .tasks import TaskRunner
from .widgets import Banner, Card, ScrollPage, button, hbox, label, page_header, shortcut

PAGE_CLASSES = (OverviewPage, DiscoverPage, AcquirePage, SearchPage, ReportsPage, OperationsPage, DiagnosticsPage, SettingsPage)


class ProjectSession:
    def __init__(self) -> None:
        self.config: ProjectConfig | None = None
        self.root: Path | None = None
        self.draft = False
        self.dirty = False
        self.schema = queries.SchemaState.MISSING


class WelcomePage(QWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window_ = window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.body = ScrollPage(max_width=820)
        outer.addWidget(self.body)
        self.body.add(page_header(f"Welcome to {APP_NAME}",
                                  "Archive Scout finds pages and media that the Wayback Machine holds for the websites you "
                                  "choose, preserves them in a project folder on this computer, and helps you search and "
                                  "review them."))
        start = Card("Get started")
        start.add(label("A project is a folder that holds everything for one investigation: the websites and dates, "
                        "preserved pages and media, searches, reviews and reports.", "muted"))
        start.add(hbox(button("Start a new project", window.new_project, kind="primary", tooltip="Ctrl+N"),
                       button("Open a project…", window.choose_project, tooltip="Ctrl+O"), None))
        self.body.add(start)
        self.recent_card = Card("Recent projects")
        self.recent = QListWidget()
        self.recent.setAccessibleName("Recent projects")
        self.recent.setMinimumHeight(140)
        self.recent.itemActivated.connect(lambda item: window.open_project(Path(item.data(Qt.ItemDataRole.UserRole))))
        self.recent_card.add(self.recent)
        self.recent_card.add(label("Press Enter or double-click to open a project.", "muted"))
        self.body.add(self.recent_card)
        news = Card("New in 1.4.0")
        news.add(label("A redesigned interface with guided project setup, live download rates, and light and dark themes. "
                       + retired_summary(), "muted"))
        self.body.add(news)
        self.body.finish()

    def refresh(self, preferences: Preferences) -> None:
        self.recent.clear()
        for folder in preferences.recent_projects:
            item = QListWidgetItem(f"{Path(folder).name or folder}    {folder}")
            item.setData(Qt.ItemDataRole.UserRole, folder)
            self.recent.addItem(item)
        self.recent_card.setVisible(bool(preferences.recent_projects))


class MainWindow(QMainWindow):
    def __init__(self, preferences: Preferences, legacy: LegacyState | None = None, *,
                 preferences_dir: Path | None = None, restore_last: bool = True) -> None:
        super().__init__()
        self.preferences = preferences.normalized()
        self.preferences_dir = preferences_dir
        self.session = ProjectSession()
        self.feed = ActivityFeed()
        self.tasks = TaskRunner(self)
        self.controller = EngineController(self)
        self._close_pending = False
        self._run_snapshot = None
        self._discovery_previous = None
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        icon = _application_icon()
        if icon is not None:
            self.setWindowIcon(icon)
        self._build()
        self._connect()
        self.settings_page.load_preferences(self.preferences)
        self.apply_preferences()
        self._restore_geometry()
        if restore_last:
            self._startup(legacy)
        else:
            self.show_welcome()

    # ================================================================ layout
    def _build(self) -> None:
        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(232)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(10, 16, 10, 12)
        side.setSpacing(6)
        brand = QHBoxLayout()
        icon_label = QLabel()
        icon = _application_icon()
        if icon is not None:
            icon_label.setPixmap(icon.pixmap(28, 28))
        brand.addWidget(icon_label)
        brand_text = QVBoxLayout()
        name = QLabel(APP_NAME)
        name.setObjectName("Brand")
        version = QLabel(f"Version {VERSION}")
        version.setObjectName("BrandVersion")
        brand_text.addWidget(name)
        brand_text.addWidget(version)
        brand.addLayout(brand_text, 1)
        side.addLayout(brand)
        side.addSpacing(8)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setAccessibleName("Pages")
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setTextElideMode(Qt.TextElideMode.ElideRight)
        side.addWidget(self.nav, 1)
        side.addWidget(button("New project", self.new_project, tooltip="Ctrl+N"))
        side.addWidget(button("Open project…", self.choose_project, tooltip="Ctrl+O"))
        row.addWidget(sidebar)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(20, 10, 20, 10)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.project_name = label("No project open", wrap=False)
        self.project_name.setObjectName("ProjectName")
        self.project_path = label("", "muted", wrap=False, selectable=True)
        names.addWidget(self.project_name)
        names.addWidget(self.project_path)
        top_row.addLayout(names, 1)
        self.save_button = button("Save", self.save_project, tooltip="Save the project settings (Ctrl+S)")
        self.folder_button = button("Open folder", lambda: self.open_folder(self.session.root) if self.session.root else None,
                                    tooltip="Show the project folder in your file manager")
        top_row.addWidget(self.folder_button)
        top_row.addWidget(self.save_button)
        column.addWidget(top)
        banner_holder = QWidget()
        banner_row = QVBoxLayout(banner_holder)
        banner_row.setContentsMargins(20, 10, 20, 0)
        self.banner = Banner()
        banner_row.addWidget(self.banner)
        column.addWidget(banner_holder)
        self.banner_holder = banner_holder
        banner_holder.hide()

        self.stack = QStackedWidget()
        self.welcome = WelcomePage(self)
        self.stack.addWidget(self.welcome)
        self.pages = [cls(self) for cls in PAGE_CLASSES]
        for index, page in enumerate(self.pages):
            self.stack.addWidget(page)
            item = QListWidgetItem(page.title)
            item.setToolTip(f"{page.subtitle} (Ctrl+{index + 1})")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, page.title)
            self.nav.addItem(item)
        self.page_by_key = {page.key: page for page in self.pages}
        self.overview_page: OverviewPage = self.page_by_key["overview"]
        self.settings_page: SettingsPage = self.page_by_key["settings"]
        self.reports_page: ReportsPage = self.page_by_key["reports"]
        column.addWidget(self.stack, 1)

        run = QFrame()
        run.setObjectName("RunBar")
        run_row = QHBoxLayout(run)
        run_row.setContentsMargins(20, 8, 20, 8)
        self.run_status = label("Ready", wrap=False)
        self.run_status.setAccessibleName("Status")
        self.run_rates = label("", "muted", wrap=False)
        self.run_bar = QProgressBar()
        self.run_bar.setRange(0, 1000)
        self.run_bar.setTextVisible(False)
        self.run_bar.setFixedWidth(180)
        self.run_bar.setAccessibleName("Progress")
        self.run_bar.hide()
        self.stop_button = button("Stop", self.stop_operation, kind="danger",
                                  tooltip="Stop after the current request. Progress is saved. (Ctrl+.)")
        self.stop_button.setEnabled(False)
        run_row.addWidget(self.run_status, 1)
        run_row.addWidget(self.run_rates)
        run_row.addWidget(self.run_bar)
        run_row.addWidget(self.stop_button)
        column.addWidget(run)
        row.addLayout(column, 1)
        self.setCentralWidget(central)

        for index in range(len(self.pages)):
            shortcut(self, f"Ctrl+{index + 1}", lambda index=index: self.show_page(self.pages[index].key))
        shortcut(self, "Ctrl+N", self.new_project)
        shortcut(self, "Ctrl+O", self.choose_project)
        shortcut(self, "Ctrl+S", self.save_project)
        shortcut(self, "Ctrl+.", self.stop_operation)
        shortcut(self, "F5", self.refresh_current)

    def _connect(self) -> None:
        self.nav.currentRowChanged.connect(self._nav_changed)
        self.controller.progress.connect(lambda event: self._on_event(event, "progress"))
        self.controller.notice.connect(lambda event: self._on_event(event, "notice"))
        self.controller.notices_dropped.connect(
            lambda count: self.feed_message(f"{count:,} messages were not shown while busy; problems remain in the project database.", "system"))
        self.controller.finished.connect(self._on_finished)
        self.controller.running_changed.connect(self._on_running)
        self.controller.snapshot_finished.connect(self.reports_page.snapshot_finished)
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _scheme: self._system_theme_changed())
        except AttributeError:
            pass

    # ============================================================ navigation
    def show_page(self, key: str) -> None:
        page = self.page_by_key.get(key)
        if page is None:
            return
        if self.session.config is None and key != "settings":
            self.show_welcome()
            return
        self.nav.setCurrentRow(self.pages.index(page))

    def show_welcome(self) -> None:
        self.welcome.refresh(self.preferences)
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(-1)
        self.nav.blockSignals(False)
        self.stack.setCurrentWidget(self.welcome)

    def _nav_changed(self, row: int) -> None:
        if row < 0:
            return
        page = self.pages[row]
        if self.session.config is None and page.key != "settings":
            self.show_welcome()
            return
        self.stack.setCurrentWidget(page)
        page.shown()

    def current_page(self):
        widget = self.stack.currentWidget()
        return widget if widget in self.pages else None

    def refresh_current(self) -> None:
        page = self.current_page()
        if page is self.overview_page:
            page.refresh_totals()
        elif page is not None and hasattr(page, "refresh"):
            page.refresh()

    # =========================================================== preferences
    def update_preferences(self, **values) -> None:
        for key, value in values.items():
            setattr(self.preferences, key, value)
        self.preferences = self.preferences.normalized()
        self.apply_preferences()
        self.save_preferences()

    def apply_preferences(self) -> None:
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, self.preferences.theme, self.preferences.font_scale)
        advanced = self.preferences.interface_mode == "advanced"
        for page in self.pages:
            page.set_advanced(advanced)
        self.controller.set_acquisition_interval(self.preferences.acquisition_interval_seconds())
        self.controller.set_show_error_updates(self.preferences.show_error_activity)

    def _system_theme_changed(self) -> None:
        if self.preferences.theme == "system":
            self.apply_preferences()

    def save_preferences(self) -> None:
        try:
            save_preferences(self.preferences, self.preferences_dir)
        except OSError as exc:
            self.status(f"Preferences could not be saved: {exc}")

    def _restore_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        self.setMinimumSize(900, 600)
        restored = False
        if self.preferences.window_geometry:
            try:
                restored = self.restoreGeometry(QByteArray(base64.b64decode(self.preferences.window_geometry)))
            except (ValueError, TypeError):
                restored = False
        if not restored and available is not None:
            width = min(1320, max(900, available.width() - 80))
            height = min(860, max(600, available.height() - 80))
            self.resize(width, height)
            self.move(available.center().x() - width // 2, available.center().y() - height // 2)

    # =============================================================== startup
    def _startup(self, legacy: LegacyState | None) -> None:
        if legacy is not None:
            self.preferences.welcome_completed = True
            self.save_preferences()
            folder = Path(legacy.output_dir).expanduser() if legacy.output_dir else None
            if folder is not None and (folder / "project.json").is_file():
                if self.open_project(folder, quiet=True):
                    return
            elif folder is not None and legacy.payload:
                try:
                    config = project_config_from_payload(legacy.payload, folder / "project.json")
                except Exception:
                    config = None
                if config is not None:
                    self._open_config(config, draft=True)
                    return
        last = Path(self.preferences.last_project).expanduser() if self.preferences.last_project else None
        if last is not None and (last / "project.json").is_file() and self.open_project(last, quiet=True):
            return
        self.show_welcome()

    # ============================================================== projects
    def has_database(self) -> bool:
        return self.session.root is not None and self.session.schema == queries.SchemaState.CURRENT

    def mark_dirty(self) -> None:
        if self.session.config is not None and not self.session.dirty:
            self.session.dirty = True
            self._update_title()

    def _update_title(self) -> None:
        if self.session.config is None:
            self.setWindowTitle(f"{APP_NAME} {VERSION}")
            self.project_name.setText("No project open")
            self.project_path.setText("")
        else:
            name = queries.project_name(self.session.root)
            marker = " •" if self.session.dirty else ""
            self.setWindowTitle(f"{name}{marker} — {APP_NAME} {VERSION}")
            self.project_name.setText(name + ("  (unsaved changes)" if self.session.dirty else ""))
            self.project_path.setText(queries.display_path(self.session.root))
            self.project_path.setToolTip(str(self.session.root))
        self.save_button.setEnabled(self.session.config is not None)
        self.folder_button.setEnabled(self.session.root is not None)

    def _confirm_leave(self) -> bool:
        if self.session.config is None or not self.session.dirty:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, "Save changes to this project's settings first?", parent=self)
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Don't save", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            return self.save_project()
        return box.clickedButton() is discard

    def choose_project(self) -> None:
        start = self.preferences.last_project or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Open an Archive Scout project", start,
                                              "Archive Scout project (project.json);;JSON files (*.json)")
        if path:
            self.open_project(Path(path))

    def open_project(self, path: Path, *, quiet: bool = False) -> bool:
        if self.controller.busy():
            self.error("Stop the running operation before opening another project.")
            return False
        if not self._confirm_leave():
            return False
        path = Path(path).expanduser()
        project_file = path if path.suffix.casefold() == ".json" else path / "project.json"
        try:
            config = load_project_config(project_file)
        except FileNotFoundError:
            if not quiet:
                self.error(f"There is no Archive Scout project at {path}.")
            self.preferences.forget_project(project_file.parent)
            self.save_preferences()
            self.welcome.refresh(self.preferences)
            return False
        except Exception as exc:
            if not quiet:
                self.error(f"The project could not be opened: {exc}")
            return False
        self._open_config(config, draft=False)
        return True

    def _open_config(self, config: ProjectConfig, *, draft: bool) -> None:
        config = config.normalized()
        self.session.config = config
        self.session.root = Path(config.output_dir).expanduser()
        self.session.draft = draft
        self.session.dirty = draft
        self.session.schema = queries.schema_state(self.session.root)
        for page in self.pages:
            with page.loading():
                page.load_config(config)
        self.preferences.remember_project(self.session.root)
        self.preferences.welcome_completed = True
        self.save_preferences()
        self._update_title()
        self._update_banner()
        for page in self.pages:
            page.project_opened()
        self.feed_message(f"Opened project {self.session.root}")
        if self.current_page() is None:
            self.show_page("overview")

    def _update_banner(self) -> None:
        state = self.session.schema
        if self.session.draft:
            self.banner.show_message("These settings were restored from Archive Scout 1.3 and are not saved as a project yet. "
                                     "Save them to create the project in this folder.", "info", [("Save project", self.save_project)])
        elif state == queries.SchemaState.UPGRADE:
            self.banner.show_message("This project was created by an earlier version. Results and errors can be browsed after "
                                     "it is upgraded; a backup of the database is made first. Running any operation also "
                                     "upgrades it.", "warning", [("Upgrade now", self.upgrade_project)])
        elif state == queries.SchemaState.NEWER:
            self.banner.show_message("This project was created by a newer version of Archive Scout and cannot be used here. "
                                     "It has not been changed.", "error")
        elif state == queries.SchemaState.UNREADABLE:
            self.banner.show_message("The project database could not be read. Nothing was changed. Try Check project health "
                                     "on the Operations page, or restore a backup.", "error")
        else:
            self.banner.clear()
        self.banner_holder.setVisible(not self.banner.isHidden())

    def upgrade_project(self) -> None:
        if self.controller.busy() or self.session.root is None:
            return
        root = self.session.root
        self.status("Upgrading the project (a backup is made first)…")

        def done(_result) -> None:
            self.session.schema = queries.schema_state(root)
            self._update_banner()
            self.reload_project_data()
            self.status("Project upgraded.")

        self.tasks.run("upgrade", lambda: queries.upgrade_project(root), done,
                       lambda error: self.error(f"The project could not be upgraded: {error}"))

    def reload_project_data(self) -> None:
        if self.session.root is not None:
            self.session.schema = queries.schema_state(self.session.root)
            self._update_banner()
        for page in self.pages:
            page.project_opened()

    def scans_changed(self) -> None:
        self.page_by_key["search"].refresh()

    def collect_config(self) -> ProjectConfig:
        if self.session.config is None:
            raise ValueError("Open or create a project first.")
        config = self.session.config
        for page in self.pages:
            config = page.apply_to(config)
        try:
            return config.normalized()
        except (ValueError, KeyError) as exc:
            raise ValueError(f"Check the websites and settings: {exc}") from exc

    def save_project(self) -> bool:
        try:
            config = self.collect_config()
            self.session.root.mkdir(parents=True, exist_ok=True)
            save_project_config(config)
        except (ValueError, OSError) as exc:
            self.error(f"The project was not saved: {exc}")
            return False
        self.session.config = config
        self.session.dirty = False
        self.session.draft = False
        self._update_title()
        self._update_banner()
        self.status("Project saved.")
        return True

    def new_project(self) -> None:
        if self.controller.busy():
            self.error("Stop the running operation before creating another project.")
            return
        if not self._confirm_leave():
            return
        from .dialogs.new_project import NewProjectWizard
        wizard = NewProjectWizard(self)
        if not wizard.exec():
            return
        try:
            config = wizard.build_config()
            Path(config.output_dir).mkdir(parents=True, exist_ok=True)
            save_project_config(config)
        except (ValueError, OSError) as exc:
            self.error(f"The project could not be created: {exc}")
            return
        self.session.dirty = False
        self._open_config(config, draft=False)
        self.show_page("overview")
        if wizard.start_requested():
            self.start_operation("all" if config.selected_keyword_sets() else "download_only")

    def media_policy_changed(self) -> None:
        try:
            media = self.page_by_key["acquire"].media_config()
        except (ValueError, TypeError):
            return
        if self.session.config is not None:
            self.overview_page.media_policy_changed(replace(self.session.config, media=media))

    # ============================================================ operations
    def start_operation(self, mode: str, *, prepare: Callable[[ProjectConfig], ProjectConfig] | None = None) -> None:
        if self.controller.busy():
            self.info("An operation is already running. Wait for it to finish or stop it first.")
            return
        if mode == "discover_urls":
            self._start_media_list()
            return
        try:
            config = self.collect_config()
        except ValueError as exc:
            self.error(str(exc))
            return
        # A selection made on Errors & Diagnostics applies to that run only.
        config = replace(config, retry_capture_ids=[], retry_media_capture_ids=[])
        if prepare is not None:
            config = prepare(config)
        if mode == "external_media_after_scan":
            config = replace(config, media=replace(config.media, enabled=True, discover_embedded=True, allow_external_embeds=True))
        ready = check_ready(config, mode)
        if not ready.ok:
            self.error(ready.message)
            if ready.page:
                self.show_page(ready.page)
            return
        if self.session.schema == queries.SchemaState.NEWER:
            self.error("This project was created by a newer version of Archive Scout and cannot be changed here.")
            return
        try:
            self.controller.start(config.normalized(), mode)
        except Exception as exc:
            self.error(str(exc))
            return
        self.session.config = config
        self.session.dirty = False
        self.session.draft = False
        self._update_title()
        self._update_banner()
        title = BY_MODE[mode].title if mode in BY_MODE else mode
        self.feed_message(f"Started: {title}")
        self.run_status.setText(f"{title}: starting…")

    def _start_media_list(self) -> None:
        if self.session.root is None:
            self.error("Open or create a project first; results are saved in its reports folder.")
            return
        from .dialogs.simple import MediaListDialog
        dialog = MediaListDialog(self._discovery_previous, self)
        if not dialog.exec() or dialog.selection is None:
            return
        source, kind, start, end = dialog.selection
        self._discovery_previous = (str(source), kind, start, end)
        try:
            self.controller.start_discovery(source, self.session.root, kind, start, end)
        except Exception as exc:
            self.error(str(exc))
            return
        self.feed_message(f"Started: finding {kind} for the domains in {source.name}")

    def stop_operation(self) -> None:
        if self.controller.is_running():
            self.controller.stop()
            self.stop_button.setEnabled(False)
            self.run_status.setText("Stopping after the current request… progress is being saved.")
            self.feed_message("Stop requested; the current request finishes first.")

    def _on_running(self, running: bool) -> None:
        self.stop_button.setEnabled(running)
        self.run_bar.setVisible(running)
        if running:
            self._run_snapshot = None
            self.run_bar.setRange(0, 0)
            self.run_rates.setText("")
        for page in self.pages:
            page.run_state_changed(running)

    def _on_event(self, event: ProgressEvent, kind: str) -> None:
        entry = self.feed.add_event(event, kind)
        self.overview_page.append_entry(entry)
        self.overview_page.on_event(event, kind)
        if kind != "progress":
            return
        self._run_snapshot = snapshot_from_event(event, self._run_snapshot)
        snapshot = self._run_snapshot
        if not self.controller.stop_requested:
            self.run_status.setText(f"{snapshot.title}: {snapshot.message}")
        if snapshot.acquisition:
            data = snapshot.acquisition
            self.run_rates.setText(f"{format_rate(data.get('processed_rate'))} processed · "
                                   f"{format_rate(data.get('saved_rate'))} saved")
        fraction = snapshot.fraction
        if fraction is None:
            self.run_bar.setRange(0, 0)
        else:
            self.run_bar.setRange(0, 1000)
            self.run_bar.setValue(int(fraction * 1000))

    def _on_finished(self, kind: str, payload) -> None:
        outcome = describe_outcome(kind, payload)
        self.run_status.setText(outcome.status)
        if self.run_rates.text() and not self.run_rates.text().startswith("Last run"):
            self.run_rates.setText("Last run: " + self.run_rates.text())
        if self.session.root is not None:
            self.session.schema = queries.schema_state(self.session.root)
        self._update_banner()
        for page in self.pages:
            page.operation_finished(kind)
        self.feed_message(outcome.feed, outcome.level)
        if outcome.dialog_kind and not self._close_pending:
            if outcome.dialog_kind == "info" and kind == "complete":
                self.info_with_folder(outcome.dialog, self.session.root / "reports" if self.session.root else None)
            else:
                icon = {"info": QMessageBox.Icon.Information, "warning": QMessageBox.Icon.Warning,
                        "error": QMessageBox.Icon.Critical}[outcome.dialog_kind]
                self._message(icon, outcome.dialog, outcome.details)
        if self._close_pending:
            self.close()

    # ========================================================== notifications
    def feed_message(self, text: str, level: str = "system") -> None:
        entry = self.feed.add_system(text, level)
        self.overview_page.append_entry(entry)

    def status(self, text: str) -> None:
        self.statusBar().showMessage(text, 6000)

    def _message(self, icon, text: str, details: str = "") -> None:
        box = QMessageBox(icon, APP_NAME, text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if details:
            box.setDetailedText(details)
        box.exec()

    def info(self, text: str) -> None:
        self._message(QMessageBox.Icon.Information, text)

    def error(self, text: str) -> None:
        self._message(QMessageBox.Icon.Warning, text)

    def confirm(self, text: str, accept: str = "Continue") -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        ok = box.addButton(accept, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is ok

    def info_with_folder(self, text: str, folder: Path | None) -> None:
        box = QMessageBox(QMessageBox.Icon.Information, APP_NAME, text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        open_button = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole) if folder else None
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if open_button is not None and box.clickedButton() is open_button:
            self.open_folder(folder)

    def open_folder(self, folder: Path | None) -> None:
        """Reveal a folder in the file manager; folders are never executed."""
        if folder is None:
            return
        folder = Path(folder)
        if not folder.is_dir():
            self.info(f"The folder does not exist yet:\n{folder}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def open_project_subfolder(self, name: str) -> None:
        if self.session.root is not None:
            self.open_folder(self.session.root / name)

    # ================================================================ closing
    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self.controller.busy():
            if not self._close_pending:
                if not self.confirm("An operation is running. Stop it and close Archive Scout? The window closes as soon "
                                    "as the current request has finished and progress is saved.", "Stop and close"):
                    event.ignore()
                    return
                self._close_pending = True
                self.controller.stop()
                self.stop_button.setEnabled(False)
                self.run_status.setText("Stopping… Archive Scout closes when progress is saved.")
            event.ignore()
            return
        if not self._close_pending and not self._confirm_leave():
            event.ignore()
            return
        self.preferences.window_geometry = base64.b64encode(bytes(self.saveGeometry())).decode("ascii")
        self.save_preferences()
        self.controller.shutdown()
        self.tasks.wait(5000)
        event.accept()


def _application_icon() -> QIcon | None:
    try:
        png = bundled_resource("assets", "archive_scout.png")
        if png.exists():
            icon = QIcon(str(png))
            ico = bundled_resource("assets", "archive_scout.ico")
            if ico.exists():
                icon.addFile(str(ico))
            return icon
    except OSError:
        return None
    return None


AppContext = MainWindow
