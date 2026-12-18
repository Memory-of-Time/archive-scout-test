"""Toolkit-free worker bodies shared by the desktop interface and its tests.

The engine runs on a worker thread and talks to the interface only through a
:class:`CoalescingEventQueue`. Every worker body ends with exactly one terminal
queue item, so the interface can never miss the end of an operation.
"""
from __future__ import annotations

import threading
import traceback
from dataclasses import dataclass
from pathlib import Path

from ..cdx.client import RateLimitDeferred
from ..config import ProjectConfig
from ..events import ConnectivityPaused, ProgressEvent, Stopped
from ..operations import IncompleteCoverage, RetiredOperation, run_project
from ..runtime import FrozenBundleError
from .event_queue import CoalescingEventQueue
from .progress_model import NOTICE_STAGES, is_acquisition_event

TERMINAL_KINDS = ("complete", "incomplete_result", "incomplete", "stopped", "deferred", "error")


def route_engine_event(events: CoalescingEventQueue, event: ProgressEvent) -> None:
    """Same routing as 1.3.x: notices are kept, routine progress is coalesced."""
    if not events.display_engine_event(event):
        return
    if event.detail and event.detail.get("retain_notice"):
        events.put_notice(event)
    elif is_acquisition_event(event):
        events.put_acquisition(event)
    elif event.stage in NOTICE_STAGES:
        events.put_notice(event)
    else:
        events.put_progress(event)


def run_operation(config: ProjectConfig, mode: str, stop_event: threading.Event, events: CoalescingEventQueue) -> None:
    """Worker body; every outcome becomes exactly one terminal queue item."""
    try:
        paths = run_project(config, mode, stop_event, lambda event: route_engine_event(events, event))
        if getattr(paths, "status", "complete") == "incomplete":
            events.put(("incomplete_result", {"message": getattr(paths, "message", "") or "Unfinished work was kept.",
                                              "paths": dict(paths)}))
        else:
            events.put(("complete", paths))
    except IncompleteCoverage as exc:
        events.put(("incomplete", {"message": str(exc), "paths": exc.paths}))
    except (RateLimitDeferred, ConnectivityPaused) as exc:
        events.put(("deferred", str(exc)))
    except Stopped:
        events.put(("stopped", None))
    except (FrozenBundleError, RetiredOperation) as exc:
        events.put(("error", str(exc)))
    except Exception:
        events.put(("error", traceback.format_exc()))


def run_discovery(source: Path, root: Path, media_kind: str, start: str, end: str,
                  stop_event: threading.Event, events: CoalescingEventQueue) -> None:
    from ..cdx.media_discovery import run_media_discovery
    from ..operations import OperationPaths
    try:
        paths, counts = run_media_discovery(source, root / "reports" / "domain-media-index", media_kind, start, end,
                                            stop_event=stop_event, callback=lambda event: route_engine_event(events, event))
        message = f"{counts['matches']:,} distinct {media_kind} addresses were indexed.\n\n{paths['urls']}"
        if counts["complete_scope"]:
            events.put(("complete", OperationPaths(paths, message=message)))
        else:
            events.put(("incomplete_result", {"message": message + f"\n\nUnfinished domains and years: {paths['deferred']}",
                                              "paths": dict(paths)}))
    except Stopped:
        events.put(("stopped", None))
    except ConnectivityPaused as exc:
        events.put(("deferred", str(exc)))
    except (OSError, ValueError) as exc:
        events.put(("error", str(exc)))
    except Exception:
        events.put(("error", traceback.format_exc()))


@dataclass(frozen=True)
class Outcome:
    """What the interface says when an operation ends."""

    status: str
    feed: str
    level: str
    dialog: str = ""
    dialog_kind: str = ""  # "info", "warning", "error" or "" for no dialog
    details: str = ""


def describe_outcome(kind: str, payload) -> Outcome:
    """Plain-language end-of-operation text that keeps the engine's own reasons."""
    if kind == "complete":
        text = getattr(payload, "message", "") or "The operation is complete."
        return Outcome("Finished.", text, "system", text, "info")
    if kind in {"incomplete_result", "incomplete"}:
        text = payload.get("message") if isinstance(payload, dict) else str(payload)
        text = text or "Some requested work is unfinished."
        status = "Finished; some work remains and can be resumed." if kind == "incomplete_result" else \
            "Finished, but search coverage is incomplete."
        return Outcome(status, text, "notice", text + "\n\nReports were written and unfinished work was kept. "
                       "Use Resume interrupted work to continue.", "warning")
    if kind == "stopped":
        return Outcome("Stopped. Progress was saved.", "Stopped. Progress was saved.", "system")
    if kind == "deferred":
        text = str(payload or "")
        return Outcome("Paused safely: the Wayback Machine could not be reached. Progress was saved.", text, "notice",
                       "Archive Scout could not get a stable connection to the Wayback Machine after trying the available "
                       "connection methods. The exact queue was saved; nothing was marked as failed. Use Resume "
                       "interrupted work when the connection recovers.", "info", text)
    text = str(payload or "Unknown error")
    summary = text.strip().splitlines()[-1] if text.strip() else text
    return Outcome("Stopped by an error.", summary, "problem",
                   "The operation stopped because of an error. Progress up to this point was saved.\n\n" + summary,
                   "error", text if text != summary else "")
