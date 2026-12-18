"""Keyword-set editing rules shared by the desktop interface and its tests."""
from __future__ import annotations

import json
from pathlib import Path

MAX_IMPORT_BYTES = 8 * 1024 * 1024


def enforce_active_keyword_set_selection(
    keyword_sets: list[dict], active_index: int, enabled: bool
) -> None:
    """Make the open keyword set the only set eligible for the next scan.

    Older/imported project files can contain several ``selected=True`` sets.
    The interface exposes one "Use in next scan" switch, so treating old hidden
    selections as additional scan jobs is surprising and expensive.  A checked
    active set therefore becomes exclusive; an unchecked active set leaves no
    set selected for the next scan.  The sets and their rules remain saved.
    """
    if not (0 <= int(active_index) < len(keyword_sets)):
        return
    for index, item in enumerate(keyword_sets):
        item["selected"] = bool(enabled and index == int(active_index))


def save_keyword_editor_state(
    keyword_sets: list[dict], active_index: int, rules: list[str], enabled: bool
) -> None:
    """Save one editor without changing selection merely by browsing sets."""
    if not (0 <= active_index < len(keyword_sets)):
        return
    item = keyword_sets[active_index]
    was_selected = bool(item.get("selected", True))
    item["rules"] = list(rules)
    if enabled and not was_selected:
        enforce_active_keyword_set_selection(keyword_sets, active_index, True)
    elif not enabled and was_selected:
        item["selected"] = False


def unique_set_name(keyword_sets: list[dict], requested: str) -> str:
    existing = {str(item.get("name", "")).casefold() for item in keyword_sets}
    base = requested.strip() or "Keyword set"
    candidate, suffix = base, 2
    while candidate.casefold() in existing:
        candidate = f"{base} {suffix}"
        suffix += 1
    return candidate


def add_keyword_set(keyword_sets: list[dict], name: str, rules: list[str] | None = None) -> int:
    """Append a set, make it the one used next, and return its index."""
    keyword_sets.append({"name": unique_set_name(keyword_sets, name), "rules": list(rules or []), "selected": True})
    index = len(keyword_sets) - 1
    enforce_active_keyword_set_selection(keyword_sets, index, True)
    return index


def read_keyword_file(path: Path) -> tuple[str, list[str]]:
    """Read a ``.txt`` (one rule per line) or ``.json`` keyword set as data."""
    path = Path(path)
    if path.stat().st_size > MAX_IMPORT_BYTES:
        raise ValueError("Keyword files larger than 8 MB are not imported.")
    if path.suffix.casefold() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("A keyword JSON file must contain an object with a rules list.")
        name = str(payload.get("name") or path.stem)
        rules = [str(value) for value in (payload.get("rules") or payload.get("keywords") or [])]
    else:
        name = path.stem
        rules = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    return name, [rule for rule in (value.strip() for value in rules) if rule]


def lines(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]
