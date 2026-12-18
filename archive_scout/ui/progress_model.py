"""Presentation model for engine progress and the activity feed.

Every number shown here is a counter or rate the engine already reports in a
``ProgressEvent``.  Nothing is extrapolated, averaged or estimated by the
interface; when the engine does not provide a value the interface shows "—".
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from ..events import ProgressEvent

STAGE_LABELS = {
    "index": "Finding captures", "index_status": "Finding captures", "index_retry": "Finding captures",
    "index_deferred": "Finding captures", "index_incomplete": "Finding captures",
    "discovery": "Finding media addresses", "download_prepare": "Preparing downloads",
    "download": "Preserving pages", "download_retry": "Preserving pages",
    "download_incomplete": "Preserving pages", "text_acquisition_end": "Preserving pages",
    "scan": "Searching saved pages", "scan_finalize": "Searching saved pages", "scan_incomplete": "Searching saved pages",
    "rescan": "Searching saved pages", "hitlist_verify": "Hitlist search",
    "media_index": "Finding media", "media_index_incomplete": "Finding media", "media_embed": "Finding linked media",
    "media_download": "Preserving media", "media_retry": "Preserving media", "media_incomplete": "Preserving media",
    "report": "Writing reports", "domains": "Collecting domains", "integrity": "Checking project health",
    "repair": "Repairing project", "backup": "Backing up", "diagnostics": "Exporting diagnostics",
    "import": "Importing pages", "resume": "Resuming", "resume_local": "Resuming",
    "network": "Connection", "network_paused": "Connection paused", "rate_limit": "Wayback asked us to slow down",
    "process_pause": "Paused", "database_wait": "Waiting for the database", "storage_full": "Disk full",
    "site_issue": "Site issue", "acquisition_health": "Download health", "acquisition_stall": "Download health",
    "redirect_skipped": "Redirect skipped", "retry": "Retrying", "stopped": "Stopped",
}
PROBLEM_STAGES = frozenset({
    "site_issue", "download_retry", "media_retry", "index_retry", "rate_limit", "acquisition_stall",
    "redirect_skipped", "storage_full", "network_paused", "database_wait",
})
NOTICE_STAGES = frozenset({"site_issue", "acquisition_stall", "storage_full", "redirect_skipped", "acquisition_health"})


def stage_label(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.replace("_", " ").capitalize() if stage else "Working")


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_count(value) -> str:
    number = _number(value)
    return "—" if number is None else f"{int(number):,}"


def format_rate(value) -> str:
    number = _number(value)
    return "—" if number is None else f"{number:,.1f}/s"


def format_duration(seconds) -> str:
    number = _number(seconds)
    if number is None or number < 0:
        return "—"
    number = int(round(number))
    hours, remainder = divmod(number, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


@dataclass
class ProgressSnapshot:
    stage: str = ""
    title: str = "Ready"
    message: str = "No operation is running."
    current: int | None = None
    total: int | None = None
    acquisition: dict = field(default_factory=dict)

    @property
    def fraction(self) -> float | None:
        if self.current is None or not self.total:
            return None
        return max(0.0, min(1.0, self.current / self.total))

    @property
    def is_acquisition(self) -> bool:
        return bool(self.acquisition)


def is_acquisition_event(event: ProgressEvent) -> bool:
    return event.stage == "download" and bool(event.detail) and "attempt_outcomes" in event.detail


def snapshot_from_event(event: ProgressEvent, previous: ProgressSnapshot | None = None) -> ProgressSnapshot:
    """Fold one engine event into what the progress panel shows.

    Acquisition counters persist between routine events of other stages so the
    processed/saved rates do not flicker while scanning interleaves with
    downloading; they are cleared when a new operation starts.
    """
    detail = event.detail or {}
    acquisition = dict(previous.acquisition) if previous else {}
    if is_acquisition_event(event):
        acquisition = {
            "state": str(detail.get("acquisition_state") or "Acquiring"),
            "satisfied": detail.get("captures_satisfied"),
            "total": detail.get("capture_total"),
            "remaining": detail.get("remaining_captures"),
            "processed_rate": detail.get("rolling_processed_rate_30s"),
            "average_rate": detail.get("operation_processed_rate"),
            "saved_rate": detail.get("rolling_save_rate_30s"),
            "processed_this_run": detail.get("operation_processed"),
            "saved_this_run": detail.get("validated_saves_this_operation"),
            "new_saves": detail.get("operation_new_saves", detail.get("new_saves")),
            "retained": detail.get("captures_retained"),
            "excluded": detail.get("captures_excluded_or_routed"),
            "unavailable": detail.get("captures_unavailable"),
            "elapsed": detail.get("acquisition_elapsed_seconds"),
            "engine_eta": detail.get("eta_seconds"),
            "retry_batch": bool(detail.get("retry_batch")),
        }
    current = event.current if isinstance(event.current, int) else None
    total = event.total if isinstance(event.total, int) else None
    if event.stage == "scan" and detail.get("scan_attempts") is not None and previous is not None:
        # Per-file scan telemetry keeps the headline of the phase in progress.
        return ProgressSnapshot(previous.stage, previous.title, previous.message,
                                previous.current, previous.total, acquisition)
    return ProgressSnapshot(event.stage, stage_label(event.stage), event.message, current, total, acquisition)


def acquisition_rows(snapshot: ProgressSnapshot) -> list[tuple[str, str]]:
    """Label/value pairs for the acquisition panel, engine values only."""
    data = snapshot.acquisition
    if not data:
        return []
    satisfied, total = data.get("satisfied"), data.get("total")
    return [
        ("State", str(data.get("state") or "—") + (" (selected retry)" if data.get("retry_batch") else "")),
        ("Captures handled", f"{format_count(satisfied)} of {format_count(total)}"),
        ("Remaining", format_count(data.get("remaining"))),
        ("Processed (last 30 s)", format_rate(data.get("processed_rate"))),
        ("Saved (last 30 s)", format_rate(data.get("saved_rate"))),
        ("Average this run", format_rate(data.get("average_rate"))),
        ("Processed this run", format_count(data.get("processed_this_run"))),
        ("Saved this run", format_count(data.get("saved_this_run"))),
        ("Kept / excluded / unavailable",
         f"{format_count(data.get('retained'))} / {format_count(data.get('excluded'))} / {format_count(data.get('unavailable'))}"),
        ("Running for", format_duration(data.get("elapsed"))),
    ]


@dataclass(frozen=True)
class ActivityEntry:
    when: float
    level: str  # "progress", "notice", "problem", "system"
    stage: str
    message: str

    def time_text(self) -> str:
        return datetime.fromtimestamp(self.when).strftime("%H:%M:%S")


def classify(event: ProgressEvent, kind: str) -> str:
    if event.stage in PROBLEM_STAGES:
        return "problem"
    lowered = event.message.casefold()
    if event.stage == "network" and any(token in lowered for token in ("failed", "timed out", "unavailable")):
        return "problem"
    if kind == "notice" or (event.detail or {}).get("retain_notice"):
        return "notice"
    return "progress"


class ActivityFeed:
    """Bounded in-memory activity list; durable errors stay in the database."""

    FILTERS = ("all", "progress", "notice", "problem", "system")

    def __init__(self, limit: int = 2000, clock=time.time) -> None:
        self.entries: deque[ActivityEntry] = deque(maxlen=max(10, int(limit)))
        self.clock = clock
        self.generation = 0

    def add_event(self, event: ProgressEvent, kind: str = "progress") -> ActivityEntry:
        entry = ActivityEntry(self.clock(), classify(event, kind), event.stage, event.message)
        self.entries.append(entry)
        self.generation += 1
        return entry

    def add_system(self, message: str, level: str = "system") -> ActivityEntry:
        entry = ActivityEntry(self.clock(), level, "", str(message))
        self.entries.append(entry)
        self.generation += 1
        return entry

    def clear(self) -> None:
        self.entries.clear()
        self.generation += 1

    def filtered(self, level: str = "all", text: str = "") -> list[ActivityEntry]:
        needle = text.casefold().strip()
        return [entry for entry in self.entries
                if (level == "all" or entry.level == level)
                and (not needle or needle in entry.message.casefold() or needle in entry.stage)]

    def as_text(self, entries: list[ActivityEntry] | None = None) -> str:
        rows = self.entries if entries is None else entries
        return "\n".join(f"[{entry.time_text()}] {entry.message}" for entry in rows)
