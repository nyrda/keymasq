"""Macros that play when a hardware device connects or disconnects."""

from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # pyright: ignore[reportAttributeAccessIssue]

from keymasq.common.model.hardware import (
    DEFAULT_DISCONNECT_DELAY_S,
    MAX_DISCONNECT_DELAY_S,
    HardwareConfig,
)
from keymasq.gui.session_client import session_request_async
from keymasq.gui.widgets.profile_tab.state import LifecycleMacroOptions

DELAY_SAVE_DEBOUNCE_MS = 500


@dataclass(frozen=True, slots=True)
class ConnectionMacroSettings:
    connect_macro_name: str | None = None
    disconnect_macro_name: str | None = None
    disconnect_delay_s: int = DEFAULT_DISCONNECT_DELAY_S

    @classmethod
    def from_hardware(cls, config: HardwareConfig) -> "ConnectionMacroSettings":
        return cls(
            config.connect_macro_name, config.disconnect_macro_name, config.disconnect_delay_s
        )

    def apply_to(self, config: HardwareConfig) -> None:
        config.connect_macro_name = self.connect_macro_name
        config.disconnect_macro_name = self.disconnect_macro_name
        config.disconnect_delay_s = self.disconnect_delay_s


class ConnectionMacrosGroup(Adw.PreferencesGroup):
    def __init__(
        self,
        settings: ConnectionMacroSettings,
        on_changed: Callable[[ConnectionMacroSettings], None],
    ) -> None:
        super().__init__(title="Connection macros")
        self._settings = settings
        self._on_changed = on_changed
        self._available = LifecycleMacroOptions()
        self._choices: tuple[str, ...] = ("",)
        self._updating = False
        self._save_source_id = 0

        self.connect_row = Adw.ComboRow(title="Connect Macro")
        self.connect_row.set_tooltip_text(
            "Macro to play once when this device connects, or when the Keymasq session "
            "starts while it is connected."
        )
        self.disconnect_row = Adw.ComboRow(title="Disconnect Macro")
        self.disconnect_row.set_tooltip_text(
            "Macro to play once when this device has been gone for the disconnect delay."
        )
        self.delay_row = Adw.SpinRow(
            title="Disconnect Delay",
            subtitle="Seconds. If the device returns sooner, neither macro plays.",
            adjustment=Gtk.Adjustment(
                lower=0, upper=MAX_DISCONNECT_DELAY_S, step_increment=1, page_increment=10
            ),
        )
        for row in (self.connect_row, self.disconnect_row, self.delay_row):
            self.add(row)
        self.show_settings(settings)
        self.connect_row.connect("notify::selected", self._on_row_changed)
        self.disconnect_row.connect("notify::selected", self._on_row_changed)
        self.delay_row.connect("notify::value", self._on_delay_changed)
        session_request_async({"command": "list_macros"}, self._on_macros_loaded)

    def show_settings(self, settings: ConnectionMacroSettings) -> None:
        self._settings = settings
        self._choices = self._available.choices(
            settings.connect_macro_name, settings.disconnect_macro_name
        )
        self._updating = True
        try:
            for row, name in (
                (self.connect_row, settings.connect_macro_name),
                (self.disconnect_row, settings.disconnect_macro_name),
            ):
                row.set_model(Gtk.StringList.new([choice or "None" for choice in self._choices]))
                row.set_selected(LifecycleMacroOptions.index(self._choices, name))
            self.delay_row.set_value(settings.disconnect_delay_s)
        finally:
            self._updating = False

    def flush(self, *_args: object) -> None:
        """Save a delay that is still being typed or waiting for more changes."""
        self.delay_row.update()
        if self._save_source_id:
            GLib.source_remove(self._save_source_id)
            self._save_changes()

    def _on_macros_loaded(self, result: dict | None) -> bool:
        if isinstance(result, dict) and result.get("status") == "ok":
            self._available = LifecycleMacroOptions.from_payload(result)
            self.show_settings(self._current())
        return False

    def _current(self) -> ConnectionMacroSettings:
        return ConnectionMacroSettings(
            LifecycleMacroOptions.selected_name(self._choices, self.connect_row.get_selected()),
            LifecycleMacroOptions.selected_name(self._choices, self.disconnect_row.get_selected()),
            int(self.delay_row.get_value()),
        )

    def _on_row_changed(self, _row: Adw.ComboRow, _param: object) -> None:
        if not self._updating:
            self._save_changes()

    def _on_delay_changed(self, _row: Adw.SpinRow, _param: object) -> None:
        if self._updating:
            return
        if self._save_source_id:
            GLib.source_remove(self._save_source_id)
        self._save_source_id = GLib.timeout_add(DELAY_SAVE_DEBOUNCE_MS, self._on_delay_settled)

    def _on_delay_settled(self) -> bool:
        self._save_changes()
        return GLib.SOURCE_REMOVE

    def _save_changes(self) -> None:
        self._save_source_id = 0
        settings = self._current()
        if settings != self._settings:
            self._settings = settings
            self._on_changed(settings)
