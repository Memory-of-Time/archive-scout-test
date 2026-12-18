"""Desktop entry point."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from ...constants import APP_NAME, VERSION
from ..preferences import load_preferences


def create_application(argv: list[str] | None = None) -> QApplication:
    app = QApplication.instance()
    if app is None:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(list(argv if argv is not None else sys.argv[:1]))
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setOrganizationName(APP_NAME)
    return app


def main() -> None:
    app = create_application()
    from .shell import MainWindow

    preferences, legacy = load_preferences()
    window = MainWindow(preferences, legacy)
    window.show()
    if os.environ.get("ARCHIVE_SCOUT_STARTUP_PROBE") == "1":
        # Packaging smoke test: prove the bundle starts, then exit without saving.
        QTimer.singleShot(250, app.quit)
    app.exec()


if __name__ == "__main__":
    main()
