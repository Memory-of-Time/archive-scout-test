"""Database reads and small review writes for the desktop interface.

Reads use a read-only SQLite connection, so browsing a project never takes the
project lease, migrates it, or runs crash recovery.  Writes (reviews, notes,
tags, renaming or deleting a scan, ignoring errors, resolving site issues) go
through :func:`open_database` with ``migrate=False`` exactly as the 1.3.x
interface did, and therefore work while an operation is running.
"""
from __future__ import annotations

import json
import sqlite3
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import REVIEW_STATUSES, SCHEMA_VERSION
from ..database.connection import DATABASE_NAME, database_version, open_database
from ..database.repositories import (
    delete_scan_run, ignore_errors, list_error_categories, list_errors, list_scan_runs, list_site_issues,
    rename_scan_run, resolve_site_issue, result_count, result_rows, save_note, set_match_tags, set_review,
)
from ..downloads.downloader import replay_url
from ..scanning.full_text import search_documents

REVIEW_LABELS = {
    "unreviewed": "Unreviewed", "relevant": "Relevant", "possibly_relevant": "Possibly relevant",
    "false_positive": "False positive", "duplicate": "Duplicate", "dead_end": "Dead end",
    "needs_follow_up": "Needs follow-up",
}
assert tuple(REVIEW_LABELS) == tuple(REVIEW_STATUSES)
ERROR_STATUSES = ("open", "resolved", "ignored", "all")
MAX_VIEW_BYTES = 2 * 1024 * 1024
WAYBACK_HOSTS = frozenset({"web.archive.org"})


class SchemaState:
    MISSING = "missing"
    CURRENT = "current"
    UPGRADE = "upgrade"
    NEWER = "newer"
    UNREADABLE = "unreadable"


def database_path(root: Path | str) -> Path:
    return Path(root).expanduser() / DATABASE_NAME


def schema_state(root: Path | str) -> str:
    path = database_path(root)
    if not path.is_file():
        return SchemaState.MISSING
    version = database_version(path)
    if version is None:
        return SchemaState.UNREADABLE
    if version == SCHEMA_VERSION:
        return SchemaState.CURRENT
    return SchemaState.NEWER if version > SCHEMA_VERSION else SchemaState.UPGRADE


@contextmanager
def read_only(root: Path | str):
    path = database_path(root)
    if not path.is_file():
        raise FileNotFoundError("This project has no database yet. Run an operation to create it.")
    database = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA busy_timeout=10000")
        database.execute("PRAGMA query_only=ON")
        yield database
    finally:
        database.close()


@contextmanager
def writable(root: Path | str):
    database = open_database(Path(root).expanduser(), migrate=False)
    try:
        with database:
            yield database
    finally:
        database.close()


def upgrade_project(root: Path | str) -> None:
    """Explicit, backed-up schema upgrade (the engine makes the backup)."""
    database = open_database(Path(root).expanduser(), migrate=True)
    database.close()


# ----------------------------------------------------------------------- reads
def scan_runs(root) -> list[dict]:
    with read_only(root) as database:
        return [dict(row) for row in list_scan_runs(database)]


def scan_label(row: dict) -> str:
    name = row.get("name") or row.get("keyword_set_name") or "Scan"
    return f"#{row['id']} · {name} · {row.get('status') or ''}"


def results_page(root, scan_id: int, *, minimum: int = 0, status: str = "", search: str = "",
                 page: int = 0, page_size: int = 200) -> tuple[list[dict], int, int]:
    with read_only(root) as database:
        total = result_count(database, scan_id, minimum, status, search)
        last = max(0, (total - 1) // page_size)
        page = max(0, min(int(page), last))
        rows = result_rows(database, scan_id, minimum, status, search, limit=page_size, offset=page * page_size)
        return [dict(row) for row in rows], total, page


def full_text_search(root, query: str, *, field_name: str = "all", domain: str = "",
                     scan_id: int | None = None, limit: int = 500) -> list[dict]:
    with read_only(root) as database:
        rows = search_documents(database, query, limit=limit, field=field_name, domain=domain, scan_run_id=scan_id)
        result = []
        for row in rows:
            data = dict(row)
            data.update({"id": 0, "score": round(-float(row["rank"]), 3), "review_status": "search",
                         "hits_json": "{}", "snippets_json": json.dumps([row["snippet"] or ""]),
                         "note": "", "tags": ""})
            result.append(data)
        return result


def history_page(root, page: int = 0, page_size: int = 100) -> tuple[list[dict], int, int]:
    with read_only(root) as database:
        total = int(database.execute("SELECT COUNT(*) FROM scan_runs").fetchone()[0])
        last = max(0, (total - 1) // page_size)
        page = max(0, min(int(page), last))
        rows = database.execute(
            "SELECT sr.*,ks.name AS keyword_set_name FROM scan_runs sr JOIN keyword_sets ks ON ks.id=sr.keyword_set_id "
            "ORDER BY sr.id DESC LIMIT ? OFFSET ?", (page_size, page * page_size)).fetchall()
        return [dict(row) for row in rows], total, page


def error_categories(root) -> list[str]:
    with read_only(root) as database:
        return list_error_categories(database, unresolved_only=False)


def errors_page(root, *, status: str = "open", category: str = "", page: int = 0,
                page_size: int = 200) -> tuple[list[dict], int, int]:
    status = status if status in ERROR_STATUSES else "open"
    clause = {"open": "resolved=0 AND ignored=0", "resolved": "resolved=1 AND ignored=0",
              "ignored": "ignored=1"}.get(status, "1=1")
    params: list = []
    if category:
        clause += " AND category=?"
        params.append(category)
    with read_only(root) as database:
        total = int(database.execute("SELECT COUNT(*) FROM errors WHERE " + clause, params).fetchone()[0])
        last = max(0, (total - 1) // page_size)
        page = max(0, min(int(page), last))
        rows = list_errors(database, category=category, unresolved_only=False,
                           status=None if status == "all" else status, limit=page_size, offset=page * page_size)
        return [dict(row) for row in rows], total, page


def site_issues(root, *, status: str = "open", category: str = "", limit: int = 1000) -> list[dict]:
    if status == "ignored":
        return []  # site issues are resolved, never ignored
    resolved = {"open": False, "resolved": True}.get(status)
    with read_only(root) as database:
        return [dict(row) for row in list_site_issues(
            database, unresolved_only=False, limit=limit, resolved=resolved, category=category)]


# ---------------------------------------------------------------------- writes
def save_review(root, match_id: int, status: str, note: str, tags: list[str]) -> None:
    if status not in REVIEW_STATUSES:
        raise ValueError(f"Unsupported review status: {status}")
    with writable(root) as database:
        set_review(database, int(match_id), status)
        save_note(database, int(match_id), note.strip())
        set_match_tags(database, int(match_id), [value.strip() for value in tags])


def rename_scan(root, scan_id: int, name: str) -> None:
    with writable(root) as database:
        rename_scan_run(database, int(scan_id), name)


def delete_scan(root, scan_id: int) -> None:
    with writable(root) as database:
        delete_scan_run(database, int(scan_id))


def ignore(root, error_ids: list[int], ignored: bool = True) -> None:
    with writable(root) as database:
        ignore_errors(database, [int(value) for value in error_ids], ignored)


def resolve_issues(root, issue_ids: list[int]) -> None:
    with writable(root) as database:
        for issue_id in issue_ids:
            resolve_site_issue(database, int(issue_id), True)


# ------------------------------------------------------------------- helpers
@dataclass
class RetryPlan:
    capture_ids: list[int] = field(default_factory=list)
    media_ids: list[int] = field(default_factory=list)
    unavailable_capture_ids: list[int] = field(default_factory=list)
    unavailable_media_ids: list[int] = field(default_factory=list)

    @property
    def unavailable_count(self) -> int:
        return len(self.unavailable_capture_ids) + len(self.unavailable_media_ids)

    def without_unavailable(self) -> "RetryPlan":
        capture = [value for value in self.capture_ids if value not in set(self.unavailable_capture_ids)]
        media = [value for value in self.media_ids if value not in set(self.unavailable_media_ids)]
        return RetryPlan(capture, media)

    @property
    def empty(self) -> bool:
        return not self.capture_ids and not self.media_ids


def plan_retry(rows: list[dict]) -> RetryPlan:
    """Split selected error rows; non-retryable rows are marked for a choice."""
    plan = RetryPlan()
    for row in rows:
        unavailable = not bool(row.get("retryable", 1))
        if row.get("capture_id"):
            value = int(row["capture_id"])
            if value not in plan.capture_ids:
                plan.capture_ids.append(value)
                if unavailable:
                    plan.unavailable_capture_ids.append(value)
        elif row.get("media_capture_id"):
            value = int(row["media_capture_id"])
            if value not in plan.media_ids:
                plan.media_ids.append(value)
                if unavailable:
                    plan.unavailable_media_ids.append(value)
    plan.capture_ids.sort()
    plan.media_ids.sort()
    return plan


def error_location(row: dict) -> str:
    return str(row.get("original_url") or row.get("media_url") or row.get("path") or row.get("media_path") or "")


def format_error_detail(row: dict) -> str:
    return (
        f"Error ID: {row.get('id') or ''}\n"
        f"Operation: {row.get('operation') or ''}\n"
        f"Category: {row.get('category') or ''}\n"
        f"HTTP status: {row.get('http_status') or ''}\n"
        f"Can be retried: {'yes' if row.get('retryable') else 'no (confirmed unavailable)'}\n"
        f"Resolved: {'yes' if row.get('resolved') else 'no'}\n"
        f"Ignored: {'yes' if row.get('ignored') else 'no'}\n"
        f"Attempts: {row.get('attempt_count') or 0}\n"
        f"First seen: {row.get('first_seen') or ''}\n"
        f"Last seen: {row.get('last_seen') or ''}\n"
        f"Address or file: {error_location(row)}\n\n"
        f"Cause:\n{row.get('message') or ''}"
    )


def format_site_issue_detail(row: dict) -> str:
    return (
        f"Site issue ID: {row.get('id') or ''}\nHost: {row.get('host') or ''}\n"
        f"Target: {row.get('target') or ''}\nStage: {row.get('stage') or ''}\n"
        f"Category: {row.get('category') or ''}\nHTTP status: {row.get('http_status') or ''}\n"
        f"Occurrences: {row.get('occurrence_count') or 0}\n"
        f"First seen: {row.get('first_seen') or ''}\nLast seen: {row.get('last_seen') or ''}\n\n"
        f"Message:\n{row.get('message') or ''}"
    )


def hit_count(row: dict) -> int:
    try:
        return len(json.loads(row.get("hits_json") or "{}"))
    except (TypeError, ValueError):
        return 0


def snippets(row: dict) -> list[str]:
    try:
        values = json.loads(row.get("snippets_json") or "[]")
    except (TypeError, ValueError):
        return []
    return [str(value) for value in values] if isinstance(values, list) else []


def project_file(root: Path | str, path: str | None) -> Path | None:
    """Return a saved capture path only if it is a regular file in the project."""
    if not path:
        return None
    try:
        project = Path(root).expanduser().resolve()
        candidate = Path(path)
        candidate = (candidate if candidate.is_absolute() else project / candidate).resolve()
    except (OSError, RuntimeError):
        return None
    if not candidate.is_file() or not candidate.is_relative_to(project):
        return None
    return candidate


def read_saved_text(path: Path, limit: int = MAX_VIEW_BYTES) -> tuple[str, bool]:
    """Read a saved capture as inert text; nothing is parsed, run or fetched."""
    with Path(path).open("rb") as handle:
        data = handle.read(limit + 1)
    truncated = len(data) > limit
    return data[:limit].decode("utf-8", errors="replace").replace("\x00", "�"), truncated


def wayback_link(row: dict) -> str | None:
    if not row.get("timestamp") or not row.get("original_url"):
        return None
    url = replay_url(str(row["timestamp"]), str(row["original_url"]))
    return url if is_safe_web_link(url, wayback_only=True) else None


def is_safe_web_link(url: str, *, wayback_only: bool = False) -> bool:
    try:
        parts = urllib.parse.urlsplit(str(url))
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    return not wayback_only or (parts.scheme == "https" and parts.hostname in WAYBACK_HOSTS)


def display_path(path: Path | str) -> str:
    """Show a folder compactly: the home folder becomes ~ (the full path is in the tooltip)."""
    path = Path(path).expanduser()
    try:
        return str(Path("~") / path.resolve().relative_to(Path.home().resolve()))
    except (ValueError, OSError, RuntimeError):
        return str(path)


def display_time(value) -> str:
    """'2026-12-18T00:57:32+00:00' -> '2026-12-18 00:57 UTC'; other text is shown unchanged."""
    text = str(value or "")
    if len(text) >= 16 and text[4] == "-" and text[10] in "T ":
        suffix = " UTC" if text.endswith(("+00:00", "Z")) else ""
        return text[:10] + " " + text[11:16] + suffix
    return text


def project_name(root: Path | str) -> str:
    path = Path(root).expanduser()
    return path.name or str(path)
