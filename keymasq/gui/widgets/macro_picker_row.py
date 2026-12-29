"""Settings row that picks a saved macro from the searchable Macro Library."""

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # pyright: ignore[reportAttributeAccessIssue]

from keymasq.common.model.actions import MappingAction
from keymasq.common.model.core import ActionType


class MacroPickerRow(Adw.ActionRow):
    def __init__(
        self,
        title: str,
        tooltip: str,
        on_changed: Callable[[str | None], None],
    ) -> None:
        super().__init__(title=title, use_markup=False, subtitle_lines=0, activatable=True)
        self.set_tooltip_text(tooltip)
        self.macro_name: str | None = None
        self._on_changed = on_changed

        self._clear_button = Gtk.Button(icon_name="edit-clear-symbolic")
        self._clear_button.add_css_class("flat")
        self._clear_button.set_valign(Gtk.Align.CENTER)
        self._clear_button.set_tooltip_text("Clear macro")
        self._clear_button.connect("clicked", self._on_clear_clicked)
        self.add_suffix(self._clear_button)
        self.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.connect("activated", self._on_activated)
        self.show_macro(None)

    def show_macro(self, name: str | None) -> None:
        """Display a macro without reporting it as a change."""
        self.macro_name = name or None
        self.set_subtitle(self.macro_name or "None")
        self._clear_button.set_visible(self.macro_name is not None)

    def _choose(self, name: str | None) -> None:
        if name != self.macro_name:
            self.show_macro(name)
            self._on_changed(self.macro_name)

    def _on_clear_clicked(self, _button: Gtk.Button) -> None:
        self._choose(None)

    def _on_activated(self, _row: Adw.ActionRow) -> None:
        from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog

        dialog = KeySelectorDialog(
            self,
            self.get_title(),
            MappingAction(action_type=ActionType.MACRO, macro_name=self.macro_name)
            if self.macro_name
            else None,
            allow_passthrough=False,
            allow_clear_mapping=False,
            allow_suppress=False,
            allow_superkey=False,
            allow_repeat=False,
            allow_rapidfire=False,
            allow_tap=False,
            allow_macro_options=False,
            allowed_tabs={"macro"},
            initial_tab="macro",
            macro_library_only=True,
            dialog_title=f"Choose {self.get_title()}",
        )
        dialog.connect("key-selected", self._on_macro_selected)
        dialog.present(self)

    def _on_macro_selected(self, _dialog: Gtk.Widget, action: MappingAction | None) -> None:
        if action is not None and action.action_type == ActionType.MACRO and action.macro_name:
            self._choose(action.macro_name)
