"""Project settings as the desktop interface creates, shows and validates them."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from ..config import KeywordSetConfig, MediaConfig, NetworkConfig, ProjectConfig
from ..constants import DEFAULT_IMAGE_EXTENSIONS, DEFAULT_VIDEO_EXTENSIONS
from ..defaults import PRESETS
from ..operations import RETIRED_MODES, retired_operation_message
from ..utils import normalize_cdx_date
from .operations_catalog import BY_MODE

# Values the 1.3.x desktop interface applied to projects it created.  They are
# deliberately kept for new desktop projects so pacing is unchanged by the
# redesign; the engine's own dataclass defaults are used by the CLI.
GUI_RATE_LIMIT_MAX_WAIT_SECONDS = 15 * 60.0
GUI_NETWORK_RETRY_MAX_SECONDS = 120.0
OVERRIDE_FIELDS = ("from_date", "to_date", "cdx_match_type", "page_size", "workers", "cdx_delay", "download_delay")
OVERRIDE_LABELS = {
    "from_date": "Start date", "to_date": "End date", "cdx_match_type": "Address matching (matchType)",
    "page_size": "Results per index request", "workers": "Download workers",
    "cdx_delay": "Delay between index requests (seconds)", "download_delay": "Delay between downloads (seconds)",
}
MATCH_TYPES = ("", "exact", "prefix", "host", "domain")


def default_media_config(enabled: bool = False, images: bool = True, videos: bool = True,
                         embedded: bool = True, external: bool = False) -> MediaConfig:
    return MediaConfig(
        enabled=enabled, include_images=images, include_videos=videos,
        include_extensions=list(DEFAULT_IMAGE_EXTENSIONS) + list(DEFAULT_VIDEO_EXTENSIONS),
        discover_embedded=embedded, allow_external_embeds=external,
    )


def new_project_config(output_dir: Path | str, *, preset: str = "Blank project", targets=None, keywords=None,
                       keyword_set_name: str = "Current keywords", from_date: str = "", to_date: str = "",
                       media: MediaConfig | None = None) -> ProjectConfig:
    """Create a desktop project with the same defaults 1.3.x applied."""
    values = PRESETS.get(preset, PRESETS["Blank project"])
    # None means "use the preset"; an explicit empty list is kept empty.
    targets = list(values.get("targets") or []) if targets is None else list(targets)
    source = (values.get("keywords") or []) if keywords is None else keywords
    rules = [str(value).strip() for value in source if str(value).strip()]
    start = normalize_cdx_date(from_date or str(values.get("from_date", values["from_year"])), end=False)
    end = normalize_cdx_date(to_date or str(values.get("to_date", values["to_year"])), end=True)
    if start > end:
        raise ValueError("The start date is after the end date.")
    keyword_sets = [KeywordSetConfig(keyword_set_name, rules, True)] if rules else []
    return ProjectConfig(
        output_dir=Path(output_dir).expanduser(), targets=targets, keywords=rules,
        keyword_set_name=keyword_set_name, keyword_sets=keyword_sets,
        from_year=int(start[:4]), to_year=int(end[:4]), from_date=start, to_date=end,
        cdx_filters=list(values.get("cdx_filters", ["statuscode:200"])),
        cdx_collapses=list(values.get("cdx_collapses", ["urlkey"])),
        cdx_match_type=str(values.get("cdx_match_type") or ""),
        cdx_extra_params=list(values.get("cdx_extra_params", [])),
        rate_limit_max_wait=GUI_RATE_LIMIT_MAX_WAIT_SECONDS,
        network=NetworkConfig(retry_max_seconds=GUI_NETWORK_RETRY_MAX_SECONDS),
        media=media or default_media_config(),
    ).normalized()


def display_date(value: str, *, end: bool = False) -> str:
    """Show a stored CDX date the way a person would type it."""
    text = str(value or "")
    if len(text) < 8 or not text[:8].isdigit():
        return text
    if (not end and text.endswith("0101000000")) or (end and text.endswith("1231235959")):
        return text[:4]
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}"


def parse_dates(start_text: str, end_text: str) -> tuple[str, str]:
    start = normalize_cdx_date(start_text, end=False)
    end = normalize_cdx_date(end_text, end=True)
    if start > end:
        raise ValueError("The start date is after the end date.")
    return start, end


def with_dates(config: ProjectConfig, start_text: str, end_text: str) -> ProjectConfig:
    start, end = parse_dates(start_text, end_text)
    return replace(config, from_date=start, to_date=end, from_year=int(start[:4]), to_year=int(end[:4]))


def parse_target_override(values: dict[str, str]) -> dict:
    """Validate one per-website override; empty fields inherit the project value."""
    result: dict = {}
    for key in OVERRIDE_FIELDS:
        text = str(values.get(key, "") or "").strip()
        if not text:
            continue
        label = OVERRIDE_LABELS[key]
        if key in {"from_date", "to_date"}:
            normalize_cdx_date(text, end=key == "to_date")
            result[key] = text
        elif key == "cdx_match_type":
            if text not in MATCH_TYPES:
                raise ValueError(f"{label} must be one of: exact, prefix, host, domain.")
            result[key] = text
        elif key in {"page_size", "workers"}:
            try:
                number = int(text)
            except ValueError as exc:
                raise ValueError(f"{label} must be a whole number.") from exc
            if number < 1:
                raise ValueError(f"{label} must be at least 1.")
            result[key] = number
        else:
            try:
                number = float(text)
            except ValueError as exc:
                raise ValueError(f"{label} must be a number of seconds.") from exc
            if number < 0:
                raise ValueError(f"{label} cannot be negative.")
            result[key] = number
    if "from_date" in result and "to_date" in result:
        parse_dates(result["from_date"], result["to_date"])
    return result


@dataclass(frozen=True)
class Readiness:
    ok: bool
    message: str = ""
    page: str = ""


def check_ready(config: ProjectConfig, mode: str) -> Readiness:
    """Explain, in plain language, what an operation still needs."""
    if mode in RETIRED_MODES:
        return Readiness(False, retired_operation_message(mode), "operations")
    item = BY_MODE.get(mode)
    if mode != "discover_urls" and not str(config.output_dir or "").strip():
        return Readiness(False, "Choose a project folder first.", "settings")
    if item is not None and item.needs_targets and not config.targets:
        return Readiness(False, "Add at least one website on the Discover page.", "discover")
    if item is not None and item.needs_keywords and not config.selected_keyword_sets():
        return Readiness(False, "Turn on “Use in next scan” for a keyword set with at least one keyword "
                         "on the Search & Scan page.", "search")
    if item is not None and item.needs_keywords and not any(s.rules for s in config.selected_keyword_sets()):
        return Readiness(False, "The keyword set chosen for the next scan has no keywords.", "search")
    if mode == "import_folder" and not str(config.import_source or "").strip():
        return Readiness(False, "Choose the folder of saved pages to import on the Operations page.", "operations")
    if mode == "hitlist" and not (config.hitlist_keywords or config.hitlist_file or config.keywords):
        # The engine falls back to the primary keyword set when no hitlist is given.
        return Readiness(False, "Add hitlist words, choose a hitlist file or add keywords on the Search & Scan page.", "search")
    return Readiness(True)


def project_summary(config: ProjectConfig) -> list[tuple[str, str]]:
    media = config.media.normalized()
    kinds = [name for name, on in (("images", media.include_images), ("videos", media.include_videos)) if on]
    selected = config.selected_keyword_sets()
    return [
        ("Project folder", str(config.output_dir)),
        ("Websites", "\n".join(config.targets) or "None yet"),
        ("Dates", f"{display_date(config.from_date)} to {display_date(config.to_date, end=True)}"),
        ("Preserve", "Text pages" + (" and " + " and ".join(kinds) if media.enabled and kinds else "")),
        ("Keywords", (f"{selected[0].name}: {len(selected[0].rules)} rule(s)" if selected else "None (preserve only)")),
    ]
