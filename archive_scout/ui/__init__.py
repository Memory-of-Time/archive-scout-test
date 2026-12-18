"""Desktop interface.

Importing this package does not load a GUI toolkit: the pure helpers in it
(preferences, queries, progress and dashboard models) are used by tests and
tools without a display.  :func:`main` loads the PySide6 interface.
"""


def main() -> None:
    from .qt.app import main as qt_main

    qt_main()


__all__ = ["main"]
