"""Settings: appearance and activity preferences, and project connection options."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QWidget

from ....config import NetworkConfig, ProjectConfig
from ....constants import APP_NAME, VERSION
from ... import queries
from ...preferences import app_support_dir
from ...operations_catalog import retired_summary
from ..widgets import Card, Collapsible, add_row, check, combo, dspin, form, label, set_combo_data, spin
from .base import Page

TEXT_SIZES = (("Smaller", 0.9), ("Standard", 1.0), ("Larger", 1.15), ("Largest", 1.3))


class SettingsPage(Page):
    key = "settings"
    title = "Settings"
    subtitle = "Preferences for this computer, and connection options saved with the project."

    def build(self) -> None:
        appearance = Card("Appearance", "These preferences apply to every project on this computer.")
        layout = form()
        self.theme = combo([("Match the system", "system"), ("Light", "light"), ("Dark", "dark")])
        add_row(layout, "Theme", self.theme)
        self.text_size = combo(TEXT_SIZES)
        add_row(layout, "Text size", self.text_size)
        self.advanced = check("Show advanced options on every page")
        add_row(layout, "Detail", self.advanced, "Advanced options include request pacing, index options and every operation.")
        appearance.add(layout)
        self.add(appearance)

        activity = Card("Activity updates")
        layout = form()
        self.update_rate = combo([("Every update", "every"), ("Twice a second", "0.5"), ("Every second", "1"),
                                  ("Every 5 seconds", "5")])
        add_row(layout, "Download progress", self.update_rate,
                "How often download counters refresh on screen. The engine's work is not affected.")
        self.show_errors = check("Show retry and error messages in Activity",
                                 "Hidden messages are still recorded in the project database and reports.")
        add_row(layout, "Problems", self.show_errors)
        activity.add(layout)
        self.add(activity)

        for widget in (self.theme, self.text_size, self.update_rate):
            widget.currentIndexChanged.connect(self._preferences_changed)
        for widget in (self.advanced, self.show_errors):
            widget.toggled.connect(self._preferences_changed)

        self.connection = Card("Connection (saved with this project)",
                               "The defaults suit most projects. Change them only when Errors & Diagnostics shows a reason.")
        layout = form()
        self.backend = combo([(value, value) for value in ("auto", "httpx", "urllib3", "curl")])
        add_row(layout, "Connection method", self.backend)
        self.endpoint = combo([(value, value) for value in ("auto", "cdx", "timemap")])
        add_row(layout, "Index service", self.endpoint)
        self.strategy = combo([("auto (resumable first)", "auto"), ("paged", "paged"), ("resume", "resume")])
        add_row(layout, "Index strategy", self.strategy)
        self.cdx_workers = spin(1, 64, 10)
        add_row(layout, "Parallel index requests", self.cdx_workers)
        self.page_blocks = spin(0, 1000, 0)
        add_row(layout, "Page blocks (paged strategy)", self.page_blocks)
        self.memory = spin(16, 65536, 512, " MiB")
        add_row(layout, "Paged index memory budget", self.memory)
        self.trust_env = check("Use the system proxy and certificate settings")
        add_row(layout, "Proxy", self.trust_env)
        self.persistent = check("Keep retrying through recoverable Internet Archive outages")
        add_row(layout, "Outages", self.persistent)
        self.gate = check("Experimental: coordinate recovery after confirmed connection failures")
        layout.addRow("", self.gate)
        self.awake = check("Keep the computer awake while preserving pages (Windows)")
        add_row(layout, "Sleep", self.awake)
        self.retry_base = dspin(0, 3600, 5, step=1, suffix=" s")
        add_row(layout, "First retry wait", self.retry_base)
        self.retry_max = dspin(0, 86400, 120, step=10, suffix=" s")
        add_row(layout, "Longest retry wait", self.retry_max)
        self.failure_limit = spin(1, 1000, 8)
        add_row(layout, "Failures before shared recovery", self.failure_limit)
        body = QWidget()
        body.setLayout(layout)
        self.connection_section = Collapsible("Show connection options", body)
        self.connection.add(self.connection_section)
        self.add(self.connection)
        self.watch(self.backend, self.endpoint, self.strategy, self.cdx_workers, self.page_blocks, self.memory,
                   self.trust_env, self.persistent, self.gate, self.awake, self.retry_base, self.retry_max, self.failure_limit)
        self._network = NetworkConfig()

        about = Card(f"About {APP_NAME}")
        folder = getattr(self.ctx, "preferences_dir", None) or app_support_dir()
        about.add(label(f"{APP_NAME} {VERSION}. Preferences are stored in {queries.display_path(folder)}.",
                        "muted", selectable=True))
        about.add(label("The interface uses Qt for Python (PySide6), available under the GNU LGPL version 3. "
                        "Archive Scout itself is MIT licensed.", "muted"))
        about.add(label(retired_summary(), "muted"))
        self.add(about)

    # ------------------------------------------------------------ preferences
    def load_preferences(self, preferences) -> None:
        with self.loading():
            set_combo_data(self.theme, preferences.theme)
            index = min(range(len(TEXT_SIZES)), key=lambda i: abs(TEXT_SIZES[i][1] - preferences.font_scale))
            self.text_size.setCurrentIndex(index)
            self.advanced.setChecked(preferences.interface_mode == "advanced")
            set_combo_data(self.update_rate, preferences.acquisition_update)
            self.show_errors.setChecked(preferences.show_error_activity)

    def _preferences_changed(self, *_args) -> None:
        if self._loading:
            return
        self.ctx.update_preferences(theme=self.theme.currentData(), font_scale=float(self.text_size.currentData()),
                                    interface_mode="advanced" if self.advanced.isChecked() else "simple",
                                    acquisition_update=self.update_rate.currentData(),
                                    show_error_activity=self.show_errors.isChecked())

    # ---------------------------------------------------------------- project
    def load_config(self, config: ProjectConfig) -> None:
        network = config.network.normalized()
        self._network = network
        with self.loading():
            set_combo_data(self.backend, network.backend)
            set_combo_data(self.endpoint, network.endpoint_mode)
            set_combo_data(self.strategy, network.index_strategy)
            self.cdx_workers.setValue(int(network.cdx_workers))
            self.page_blocks.setValue(int(network.page_blocks))
            self.memory.setValue(int(network.cdx_memory_budget_mb))
            self.trust_env.setChecked(network.trust_environment)
            self.persistent.setChecked(network.persistent_retries)
            self.gate.setChecked(network.coordinated_connection_recovery)
            self.awake.setChecked(network.keep_system_awake)
            self.retry_base.setValue(float(network.retry_base_seconds))
            self.retry_max.setValue(float(network.retry_max_seconds))
            self.failure_limit.setValue(int(network.failure_pause_threshold))

    def apply_to(self, config: ProjectConfig) -> ProjectConfig:
        network = replace(self._network, backend=self.backend.currentData(), endpoint_mode=self.endpoint.currentData(),
                          index_strategy=self.strategy.currentData(), cdx_workers=int(self.cdx_workers.value()),
                          page_blocks=int(self.page_blocks.value()), cdx_memory_budget_mb=int(self.memory.value()),
                          trust_environment=self.trust_env.isChecked(), persistent_retries=self.persistent.isChecked(),
                          coordinated_connection_recovery=self.gate.isChecked(), keep_system_awake=self.awake.isChecked(),
                          retry_base_seconds=float(self.retry_base.value()), retry_max_seconds=float(self.retry_max.value()),
                          failure_pause_threshold=int(self.failure_limit.value()))
        return replace(config, network=network)

    def set_advanced(self, enabled: bool) -> None:
        self.connection.setVisible(enabled)
