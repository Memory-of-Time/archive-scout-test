"""Operations: project health, backups, imports and the full operation list."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QLineEdit

from ....config import ProjectConfig
from ....projects.backups import list_project_backups, restore_project_backup
from ...operations_catalog import BY_MODE, OPERATIONS, retired_summary
from ..widgets import Card, add_row, button, check, combo, form, hbox, label, spin
from .base import Page


class OperationsPage(Page):
    key = "operations"
    title = "Operations"
    subtitle = "Look after the project: check it, back it up, repair it, or import pages saved elsewhere."

    def build(self) -> None:
        health = Card("Health and backups", "Database backups keep the project's records, not the preserved files. "
                                            "Copy the whole project folder for a complete, independent backup.")
        self.run_buttons = []
        for mode in ("integrity", "backup", "repair"):
            item = BY_MODE[mode]
            widget = button(item.title, lambda mode=mode: self.ctx.start_operation(mode), tooltip=item.summary)
            widget.setProperty("advanced", item.advanced)
            self.run_buttons.append(widget)
        self.restore_button = button("Restore a backup…", self.restore_backup,
                                     tooltip="Replace the project database with a backup. A safety copy is made first.")
        health.add(hbox(*self.run_buttons, self.restore_button, None))
        layout = form()
        self.auto_backup = check("Make a safety backup before risky operations")
        add_row(layout, "Automatic backups", self.auto_backup)
        self.backup_keep = spin(1, 100, 5)
        add_row(layout, "Backups to keep", self.backup_keep)
        health.add(layout)
        self.add(health)

        self.import_card = Card("Import saved pages", "Add a folder of HTML or text pages saved by other tools. The files are "
                                                      "copied into the project so searching stays portable.")
        self.import_source = QLineEdit()
        self.import_source.setPlaceholderText("Folder to import")
        self.import_source.setAccessibleName("Folder to import")
        self.import_button = button(BY_MODE["import_folder"].title, lambda: self.ctx.start_operation("import_folder"))
        self.run_buttons.append(self.import_button)
        self.import_card.add(hbox(self.import_source, button("Choose…", self.choose_import), self.import_button))
        self.add(self.import_card)

        self.all_card = Card("Every operation", "Start any operation by name. Each one explains what it does before it starts.")
        self.operation = combo([(item.title, item.mode) for item in OPERATIONS])
        self.operation.setAccessibleName("Operation")
        self.operation_help = label("", "muted")
        self.operation.currentIndexChanged.connect(self._describe)
        self.start_any = button("Start", lambda: self.ctx.start_operation(self.operation.currentData()), kind="primary")
        self.run_buttons.append(self.start_any)
        self.all_card.add(hbox(self.operation, self.start_any, None))
        self.all_card.add(self.operation_help)
        self.add(self.all_card)
        self._describe()

        retired = Card("Retired features")
        retired.add(label(retired_summary() + " Merging another project into this one is no longer available; "
                          "copy the project folder instead.", "muted"))
        self.add(retired)
        self.watch(self.auto_backup, self.backup_keep, self.import_source)

    def _describe(self) -> None:
        item = BY_MODE.get(self.operation.currentData())
        self.operation_help.setText(item.summary if item else "")

    def choose_import(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose the folder to import", self.import_source.text())
        if folder:
            self.import_source.setText(folder)
            self.ctx.mark_dirty()

    def load_config(self, config: ProjectConfig) -> None:
        with self.loading():
            self.auto_backup.setChecked(bool(config.auto_backup))
            self.backup_keep.setValue(int(config.backup_keep))
            self.import_source.setText(config.import_source)

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        return replace(config, auto_backup=self.auto_backup.isChecked(), backup_keep=int(self.backup_keep.value()),
                       import_source=self.import_source.text().strip())

    def set_advanced(self, enabled: bool) -> None:
        self.import_card.setVisible(enabled)
        self.all_card.setVisible(enabled)
        for widget in self.run_buttons:
            if widget.property("advanced"):
                widget.setVisible(enabled)

    def run_state_changed(self, running: bool) -> None:
        for widget in self.run_buttons + [self.restore_button]:
            widget.setEnabled(not running)

    def restore_backup(self) -> None:
        root = self.ctx.session.root
        if root is None:
            return
        if self.ctx.controller.busy():
            self.ctx.error("Stop the running operation before restoring a backup.")
            return
        backups = list_project_backups(root)
        start = str(backups[0].parent) if backups else str(Path(root) / "backups")
        selected, _ = QFileDialog.getOpenFileName(self, "Choose a database backup", start, "Archive Scout database (*.sqlite3)")
        if not selected:
            return
        if not self.ctx.confirm("Restore this backup? A safety copy of the current database is made first, "
                                "so this can be undone by restoring that copy.", "Restore"):
            return
        self.ctx.tasks.run("restore", lambda: restore_project_backup(root, Path(selected)),
                           lambda safety: (self.ctx.info(f"Backup restored. The previous database was kept at:\n{safety}"),
                                           self.ctx.reload_project_data()),
                           lambda error: self.ctx.error(f"The backup could not be restored: {error}"))
