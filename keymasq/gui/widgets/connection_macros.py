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
from keymasq.gui.widgets.macro_picker_row import MacroPickerRow

DELAY_SAVE_DEBOUNCE_MS = 500


@dataclass(frozen=True, slots=True)
class ConnectionMacroSettings:
    connect_macro_name: str | None = None
    disconnect_macro_name: str | None = None
    disconnect_delay_s: int = DEFAULT_DISCONNECT_DELAY_S
    disconnect_macro_at_start: bool = True

    @classmethod
    def from_hardware(cls, config: HardwareConfig) -> "ConnectionMacroSettings":
        return cls(
            config.connect_macro_name,
            config.disconnect_macro_name,
            config.disconnect_delay_s,
            config.disconnect_macro_at_start,
        )

    def apply_to(self, config: HardwareConfig) -> None:
        config.connect_macro_name = self.connect_macro_name
        config.disconnect_macro_name = self.disconnect_macro_name
        config.disconnect_delay_s = self.disconnect_delay_s
        config.disconnect_macro_at_start = self.disconnect_macro_at_start


class ConnectionMacrosGroup(Adw.PreferencesGroup):
    def __init__(
        self,
        settings: ConnectionMacroSettings,
        on_changed: Callable[[ConnectionMacroSettings], None],
    ) -> None:
        super().__init__(title="Connection macros")
        self._settings = settings
        self._on_changed = on_changed
        self._updating = False
        self._save_source_id = 0

        self.connect_row = MacroPickerRow(
            "Connect Macro",
            "Macro to play once when this device connects, or when the Keymasq session "
            "starts while it is connected.",
            self._on_macro_changed,
        )
        self.disconnect_row = MacroPickerRow(
            "Disconnect Macro",
            "Macro to play once when this device has been gone for the disconnect delay.",
            self._on_macro_changed,
        )
        self.delay_row = Adw.SpinRow(
            title="Disconnect Delay",
            subtitle="Seconds. If the device returns sooner, neither macro plays.",
            adjustment=Gtk.Adjustment(
                lower=0, upper=MAX_DISCONNECT_DELAY_S, step_increment=1, page_increment=10
            ),
        )
        self.at_start_row = Adw.SwitchRow(
            title="Play Disconnect Macro at Startup",
            subtitle="If this device is absent when the Keymasq session starts.",
        )
        for row in (self.connect_row, self.disconnect_row, self.delay_row, self.at_start_row):
            self.add(row)
        self.show_settings(settings)
        self.delay_row.connect("notify::value", self._on_delay_changed)
        self.at_start_row.connect("notify::active", self._on_at_start_changed)

    def show_settings(self, settings: ConnectionMacroSettings) -> None:
        self._settings = settings
        self.connect_row.show_macro(settings.connect_macro_name)
        self.disconnect_row.show_macro(settings.disconnect_macro_name)
        self._updating = True
        try:
            self.delay_row.set_value(settings.disconnect_delay_s)
            self.at_start_row.set_active(settings.disconnect_macro_at_start)
        finally:
            self._updating = False

    def flush(self, *_args: object) -> None:
        """Save a delay that is still being typed or waiting for more changes."""
        self.delay_row.update()
        if self._save_source_id:
            GLib.source_remove(self._save_source_id)
            self._save_changes()

    def _current(self) -> ConnectionMacroSettings:
        return ConnectionMacroSettings(
            self.connect_row.macro_name,
            self.disconnect_row.macro_name,
            int(self.delay_row.get_value()),
            self.at_start_row.get_active(),
        )

    def _on_macro_changed(self, _name: str | None) -> None:
        self._save_changes()

    def _on_at_start_changed(self, _row: Adw.SwitchRow, _param: object) -> None:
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
