"""Run short database reads and writes off the interface thread.

Each task has a key.  Starting a task supersedes any unfinished task with the
same key, and a superseded result is dropped instead of overwriting newer data.
"""
from __future__ import annotations

import traceback
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class _Signals(QObject):
    done = Signal(str, int, object, object)  # key, generation, result, error text


class _Job(QRunnable):
    def __init__(self, key: str, generation: int, function: Callable, signals: _Signals) -> None:
        super().__init__()
        self.key, self.generation, self.function, self.signals = key, generation, function, signals
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            result, error = self.function(), None
        except Exception as exc:  # reported to the page, never raised in a worker thread
            result, error = None, _describe(exc)
        try:
            self.signals.done.emit(self.key, self.generation, result, error)
        except RuntimeError:
            pass  # the window closed while the task ran


def _describe(exc: BaseException) -> str:
    message = str(exc).strip() or type(exc).__name__
    if isinstance(exc, (OSError, ValueError, RuntimeError, LookupError)):
        return message
    return message + "\n\n" + "".join(traceback.format_exception_only(type(exc), exc)).strip()


class TaskRunner(QObject):
    def __init__(self, parent: QObject | None = None, max_threads: int = 4) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max_threads)
        self.signals = _Signals()
        self.signals.done.connect(self._finished)
        self._generation: dict[str, int] = {}
        self._callbacks: dict[tuple[str, int], tuple[Callable | None, Callable | None]] = {}

    def run(self, key: str, function: Callable, on_done: Callable | None = None,
            on_error: Callable | None = None) -> int:
        generation = self._generation.get(key, 0) + 1
        self._generation[key] = generation
        self._callbacks[(key, generation)] = (on_done, on_error)
        self.pool.start(_Job(key, generation, function, self.signals))
        return generation

    def busy(self, key: str) -> bool:
        return any(task_key == key for task_key, _ in self._callbacks)

    def cancel(self, key: str) -> None:
        """Forget pending results for a key (the work itself finishes safely)."""
        self._generation[key] = self._generation.get(key, 0) + 1

    def wait(self, milliseconds: int = 5000) -> bool:
        return self.pool.waitForDone(milliseconds)

    @Slot(str, int, object, object)
    def _finished(self, key: str, generation: int, result, error) -> None:
        on_done, on_error = self._callbacks.pop((key, generation), (None, None))
        if generation != self._generation.get(key):
            return
        if error is not None:
            if on_error is not None:
                on_error(error)
        elif on_done is not None:
            on_done(result)
