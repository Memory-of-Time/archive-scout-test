"""Runs one engine operation at a time and delivers its events to the window.

The engine is unchanged: ``run_project`` (or media-list discovery) runs on a
worker thread and reports through its callback.  Events pass through the same
bounded :class:`CoalescingEventQueue` the 1.3.x interface used, and a Qt timer
drains them on the interface thread.  The worker is never killed: Stop sets the
engine's stop event and the worker ends after its current request.
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from ...config import ProjectConfig
from ...events import ProgressEvent
from ...runtime import ensure_frozen_bundle_available
from ..event_queue import CoalescingEventQueue
from ..worker import TERMINAL_KINDS, run_discovery, run_operation

BURST = 500


class EngineController(QObject):
    progress = Signal(object)          # ProgressEvent (routine, coalesced)
    notice = Signal(object)            # ProgressEvent kept as a notice
    notices_dropped = Signal(int)
    finished = Signal(str, object)     # terminal kind, payload
    running_changed = Signal(bool)
    snapshot_finished = Signal(bool, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.events: CoalescingEventQueue[ProgressEvent] = CoalescingEventQueue(max_events=256)
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.mode: str = ""
        self.config: ProjectConfig | None = None
        self.stop_requested = False
        self.snapshot_worker: threading.Thread | None = None
        self._snapshot_result: tuple[bool, str] | None = None
        self._snapshot_lock = threading.Lock()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.pump)
        self.timer.start(100)

    # ------------------------------------------------------------------ state
    def is_running(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def busy(self) -> bool:
        """True while a worker exists, including the moment after it ended
        but before its terminal event was delivered."""
        return self.worker is not None

    def set_acquisition_interval(self, seconds: float) -> None:
        self.events.set_acquisition_interval(seconds)

    def set_show_error_updates(self, enabled: bool) -> None:
        self.events.show_error_updates = bool(enabled)

    # ---------------------------------------------------------------- control
    def _begin(self, target, args, mode: str, config: ProjectConfig | None) -> None:
        if self.worker is not None:
            raise RuntimeError("Another operation is still running or shutting down. Wait for it to finish first.")
        ensure_frozen_bundle_available()
        self.stop_event.clear()
        self.stop_requested = False
        self.events.reset_acquisition()
        self.mode, self.config = mode, config
        self.worker = threading.Thread(target=target, args=args, name=f"archive-scout-{mode}", daemon=True)
        self.worker.start()
        self.running_changed.emit(True)

    def start(self, config: ProjectConfig, mode: str) -> None:
        self._begin(run_operation, (config, mode, self.stop_event, self.events), mode, config)

    def start_discovery(self, source: Path, root: Path, media_kind: str, start: str, end: str) -> None:
        self._begin(run_discovery, (Path(source), Path(root), media_kind, start, end, self.stop_event, self.events),
                    "discover_urls", None)

    def stop(self) -> None:
        if self.is_running():
            self.stop_requested = True
            self.stop_event.set()

    # --------------------------------------------------------- report snapshot
    def snapshot_running(self) -> bool:
        return self.snapshot_worker is not None and self.snapshot_worker.is_alive()

    def write_snapshot(self, config: ProjectConfig, scan_id: int | None = None) -> None:
        """Report snapshot of committed data; safe during an operation."""
        if self.snapshot_running():
            raise RuntimeError("A report snapshot is already being written.")
        from ...reports.snapshot import export_project_snapshot

        def work() -> None:
            try:
                paths = export_project_snapshot(config, scan_run_id=scan_id)
                result = (True, str(paths["snapshot_folder"]))
            except Exception as exc:
                result = (False, f"{type(exc).__name__}: {exc}")
            with self._snapshot_lock:
                self._snapshot_result = result

        self.snapshot_worker = threading.Thread(target=work, name="archive-scout-report", daemon=True)
        self.snapshot_worker.start()

    # ------------------------------------------------------------------- pump
    def pump(self) -> None:
        processed = 0
        terminal: tuple[str, object] | None = None
        try:
            while processed < BURST:
                try:
                    kind, payload = self.events.get_nowait()
                except Exception:  # queue.Empty
                    break
                processed += 1
                if kind == "progress":
                    if payload is not None:
                        self.progress.emit(payload)
                elif kind == "notice":
                    self.notice.emit(payload)
                elif kind == "notices_dropped":
                    self.notices_dropped.emit(int(payload))
                elif kind in TERMINAL_KINDS:
                    terminal = (kind, payload)
                    break
            if terminal is not None:
                self._finish(*terminal)
            with self._snapshot_lock:
                result, self._snapshot_result = self._snapshot_result, None
            if result is not None:
                self.snapshot_worker = None
                self.snapshot_finished.emit(*result)
        finally:
            self.timer.start(10 if processed >= BURST or terminal is not None else 100)

    def _finish(self, kind: str, payload) -> None:
        worker = self.worker
        if worker is not None:
            # The terminal item is queued as the worker's last statement.
            worker.join(timeout=5)
        self.worker = None
        self.finished.emit(kind, payload)
        self.running_changed.emit(False)

    def shutdown(self) -> None:
        self.timer.stop()
