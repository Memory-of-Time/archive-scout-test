"""Application preferences, kept apart from project settings.

Archive Scout 1.3.x stored every GUI field, including a full project payload,
in ``settings.json``.  1.4.0 keeps per-project settings in each project's
``project.json`` and stores only application preferences in
``preferences.json``.  The old file is read once for migration and is never
modified or deleted, so a 1.3.x installation keeps working after a rollback.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..constants import APP_NAME
from ..utils import atomic_write_text

PREFERENCES_FILE = "preferences.json"
LEGACY_SETTINGS_FILE = "settings.json"
THEMES = ("system", "light", "dark")
INTERFACE_MODES = ("simple", "advanced")
ACQUISITION_UPDATE_CHOICES = ("every", "0.5", "1", "5")
MAX_RECENT_PROJECTS = 8


def app_support_dir() -> Path:
    """Keep existing GUI preferences across the public product rename."""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "archive-scout"
    preferred = base / APP_NAME
    previous = base / "Scout"
    if not preferred.exists() and previous.is_dir():
        return previous
    return preferred


@dataclass
class Preferences:
    theme: str = "system"
    interface_mode: str = "simple"
    font_scale: float = 1.0
    window_geometry: str = ""
    acquisition_update: str = "5"
    show_error_activity: bool = True
    recent_projects: list[str] = field(default_factory=list)
    last_project: str = ""
    welcome_completed: bool = False
    migrated_from_legacy: bool = False

    def normalized(self) -> "Preferences":
        recent: list[str] = []
        for value in self.recent_projects or []:
            text = str(value or "").strip()
            if text and text not in recent:
                recent.append(text)
        try:
            scale = float(self.font_scale)
        except (TypeError, ValueError):
            scale = 1.0
        update = str(self.acquisition_update)
        if update == "Every available update":
            update = "every"
        return Preferences(
            theme=self.theme if self.theme in THEMES else "system",
            interface_mode=self.interface_mode if self.interface_mode in INTERFACE_MODES else "simple",
            font_scale=min(1.6, max(0.8, scale)),
            window_geometry=str(self.window_geometry or ""),
            acquisition_update=update if update in ACQUISITION_UPDATE_CHOICES else "5",
            show_error_activity=bool(self.show_error_activity),
            recent_projects=recent[:MAX_RECENT_PROJECTS],
            last_project=str(self.last_project or ""),
            welcome_completed=bool(self.welcome_completed),
            migrated_from_legacy=bool(self.migrated_from_legacy),
        )

    def acquisition_interval_seconds(self) -> float:
        return 0.0 if self.acquisition_update == "every" else float(self.acquisition_update)

    def remember_project(self, folder: Path | str) -> None:
        text = str(Path(folder).expanduser())
        self.recent_projects = [text] + [value for value in self.recent_projects if value != text]
        self.recent_projects = self.recent_projects[:MAX_RECENT_PROJECTS]
        self.last_project = text

    def forget_project(self, folder: Path | str) -> None:
        text = str(Path(folder).expanduser())
        self.recent_projects = [value for value in self.recent_projects if value != text]
        if self.last_project == text:
            self.last_project = ""


@dataclass
class LegacyState:
    """What a 1.3.x ``settings.json`` contributed at first 1.4.0 start."""

    output_dir: str = ""
    payload: dict | None = None


def _from_payload(payload: dict) -> Preferences:
    known = {item.name for item in fields(Preferences)}
    return Preferences(**{key: value for key, value in payload.items() if key in known}).normalized()


def _legacy_preferences(payload: dict) -> Preferences:
    appearance = payload.get("appearance") if isinstance(payload.get("appearance"), dict) else {}
    theme = str(appearance.get("theme") or "System").casefold()
    mode = str(appearance.get("interface_mode") or "Simple").casefold()
    update = str(appearance.get("acquisition_update_seconds") or "5")
    preferences = Preferences(
        theme=theme, interface_mode=mode,
        font_scale=appearance.get("font_scale") or 1.0,
        acquisition_update="every" if update == "Every available update" else update,
        show_error_activity=bool(appearance.get("show_error_activity", True)),
        welcome_completed=True, migrated_from_legacy=True,
    )
    output = str(payload.get("output_dir") or "").strip()
    if output:
        preferences.remember_project(output)
    return preferences.normalized()


def load_preferences(directory: Path | None = None) -> tuple[Preferences, LegacyState | None]:
    """Return preferences and, on first 1.4.0 start, the legacy project draft.

    Damaged files fall back to defaults; they are never rewritten here.
    """
    directory = Path(directory) if directory is not None else app_support_dir()
    current = directory / PREFERENCES_FILE
    if current.is_file():
        try:
            payload = json.loads(current.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                return _from_payload(payload), None
        except (OSError, ValueError, TypeError):
            pass
        return Preferences(), None
    legacy = directory / LEGACY_SETTINGS_FILE
    if legacy.is_file():
        try:
            payload = json.loads(legacy.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict):
            return _legacy_preferences(payload), LegacyState(str(payload.get("output_dir") or ""), payload)
    return Preferences(), None


def save_preferences(preferences: Preferences, directory: Path | None = None) -> Path:
    directory = Path(directory) if directory is not None else app_support_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / PREFERENCES_FILE
    atomic_write_text(path, json.dumps(asdict(preferences.normalized()), indent=2, ensure_ascii=False) + "\n")
    return path
