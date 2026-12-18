"""Plain-language catalogue of the operations the desktop interface can start.

The engine's mode names are unchanged; this module only decides how each one is
described, where it appears, and what it needs before it can start.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..constants import OPERATION_MODES
from ..operations import RETIRED_MODES, retired_operation_message


@dataclass(frozen=True)
class Operation:
    mode: str
    title: str
    summary: str
    page: str
    needs_keywords: bool = False
    needs_targets: bool = False
    advanced: bool = False
    network: bool = True


OPERATIONS: tuple[Operation, ...] = (
    Operation("index", "Find captures", "Ask the Wayback Machine which pages it holds for your websites and dates. Nothing is downloaded.", "discover", needs_targets=True),
    Operation("media_index", "Find image and video captures", "List image and video files for your media websites without downloading them.", "discover"),
    Operation("discover_urls", "Find media from a domain list", "Index image or video addresses for every domain in a .txt list. Writes one address per line.", "discover", advanced=True),
    Operation("all", "Find, preserve, search and report", "The complete run: find captures, save text pages, search them with the keyword set marked for the next scan, then write reports.", "acquire", needs_keywords=True, needs_targets=True),
    Operation("download_only", "Find and preserve (no searching)", "Find captures and save text pages without keyword searching or scan reports. Optional media follows if it is switched on.", "acquire", needs_targets=True),
    Operation("download", "Preserve pending pages and search them", "Save text pages that were found earlier but not yet downloaded, then search them.", "acquire", needs_keywords=True),
    Operation("external_media_after_scan", "Full run, then media linked from pages", "The complete run, then find and save media files embedded in the saved pages, including other sites.", "acquire", needs_keywords=True, needs_targets=True, advanced=True),
    Operation("media_all", "Find and preserve media", "Find and download the selected image and video types.", "acquire"),
    Operation("media_download", "Preserve pending media", "Download media files that were found earlier but not yet saved.", "acquire"),
    Operation("retry_download_errors", "Retry failed page downloads", "Try failed text-page downloads again without searching them.", "acquire"),
    Operation("media_retry", "Retry failed media downloads", "Try failed media downloads again.", "acquire"),
    Operation("resume", "Resume interrupted work", "Continue the last unfinished operation from its saved checkpoints.", "acquire"),
    Operation("rescan", "Search saved pages again", "Search pages already saved on this computer with the selected keyword set. No Wayback requests.", "search", needs_keywords=True, network=False),
    Operation("retry_errors", "Retry pages and media with errors", "Retry unresolved page and media errors; valid saved files are searched again before anything is downloaded.", "search", needs_keywords=True),
    Operation("hitlist", "Quick hitlist search", "Search every found address and saved page for a list of literal words, without downloading. Writes a CSV.", "search", network=False),
    Operation("report", "Write reports", "Rebuild the project reports from what is already saved. No downloading or searching.", "reports", network=False),
    Operation("integrity", "Check project health", "Check saved files and database links. Nothing is deleted.", "operations", network=False),
    Operation("repair", "Repair project", "Make a safety backup, fix stuck states and missing-file records, and rebuild search indexes.", "operations", network=False, advanced=True),
    Operation("backup", "Back up project database", "Save a consistent copy of the project database in the project's backups folder.", "operations", network=False),
    Operation("diagnostics", "Export diagnostics", "Write a support package with run diagnostics, sanitized settings and recent errors. Archived content is not included.", "diagnostics", network=False),
    Operation("import_folder", "Import a folder of saved pages", "Add an existing folder of saved HTML and text pages to this project.", "operations", network=False, advanced=True),
)

BY_MODE = {operation.mode: operation for operation in OPERATIONS}
MODE_FOR_LEGACY_LABEL = dict(OPERATION_MODES)
MODE_FOR_LEGACY_LABEL["Fast URL discovery from a domain list"] = "discover_urls"


def operation(mode: str) -> Operation:
    if mode in RETIRED_MODES:
        raise KeyError(retired_operation_message(mode))
    return BY_MODE[mode]


def operations_for(page: str, *, advanced: bool = True) -> list[Operation]:
    return [item for item in OPERATIONS if item.page == page and (advanced or not item.advanced)]


def retired_summary() -> str:
    names = ", ".join(RETIRED_MODES.values())
    return ("Archive Scout 1.4.0 retired archive analysis, Research Intelligence and AI relevance "
            f"({names}). Tables and reports created by earlier versions stay in your project folders.")
