from __future__ import annotations

import pytest

from tests.gui.support import collect_widgets

MACROS = ["Browser scroll", "RGB & fans", "Virtual gamepad off", "Virtual gamepad on"]


@pytest.fixture
def pickers(monkeypatch: pytest.MonkeyPatch) -> list:
    from keymasq.gui.widgets.key_selector import macro_tab
    from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog

    opened: list[KeySelectorDialog] = []
    monkeypatch.setattr(KeySelectorDialog, "present", lambda self, _parent: opened.append(self))
    monkeypatch.setattr(KeySelectorDialog, "close", lambda self: True)
    monkeypatch.setattr(
        macro_tab,
        "session_request_async",
        lambda _payload, callback: callback(
            {"status": "ok", "macros": [{"name": name} for name in MACROS]}
        ),
    )
    return opened


def open_picker(row, pickers: list):
    row.emit("activated")
    picker = pickers[-1]
    picker._load_macro_list()
    return picker


def visible_macros(picker) -> list[str]:
    from gi.repository import Gtk

    from keymasq.gui.widgets.fuzzy_search import fuzzy_query_matches

    query = picker._macro_search_entry.get_text()
    return [
        row._macro_name
        for row in collect_widgets(picker._macro_listbox, Gtk.ListBoxRow)
        if fuzzy_query_matches(query, row._search_text)
    ]


def pick(picker, name: str) -> None:
    index = [macro["name"] for macro in picker._macro_list].index(name)
    picker._macro_listbox.select_row(picker._macro_listbox.get_row_at_index(index))
    picker.map_btn.emit("clicked")


def test_row_picks_a_macro_from_the_fuzzy_macro_library(pickers: list) -> None:
    from keymasq.gui.widgets.macro_picker_row import MacroPickerRow

    changes: list[str | None] = []
    row = MacroPickerRow("Connect Macro", "", changes.append)
    assert row.get_subtitle() == "None"

    picker = open_picker(row, pickers)
    assert picker.get_title() == "Choose Connect Macro"
    assert not picker.map_btn.get_sensitive()
    picker._macro_search_entry.set_text("vgon")
    assert visible_macros(picker) == ["Virtual gamepad on"]
    pick(picker, "Virtual gamepad on")

    assert changes == ["Virtual gamepad on"]
    assert row.get_subtitle() == "Virtual gamepad on"
    assert open_picker(row, pickers)._selected_macro == "Virtual gamepad on"


def test_row_shows_markup_characters_and_missing_macros_and_can_be_cleared(pickers: list) -> None:
    from keymasq.gui.widgets.macro_picker_row import MacroPickerRow

    changes: list[str | None] = []
    row = MacroPickerRow("Connect Macro", "", changes.append)
    row.show_macro("deleted <macro>")
    assert row.get_subtitle() == "deleted <macro>"
    assert not row.get_use_markup()
    assert changes == []

    pick(open_picker(row, pickers), "RGB & fans")
    row._clear_button.emit("clicked")

    assert changes == ["RGB & fans", None]
    assert row.get_subtitle() == "None"
    assert not row._clear_button.get_visible()


def test_profile_settings_save_macros_from_the_picker(temp_config_dir, pickers: list) -> None:
    from keymasq.common.model.hardware import HardwareConfig
    from keymasq.common.model.profiles import ProfileConfig
    from keymasq.gui.widgets.device_tab.tab import DeviceTab
    from keymasq.session.profile.manager import ProfileManager

    profiles = ProfileManager()
    profiles.save_profile(
        ProfileConfig(
            name="Gaming", enabled=True, is_permanent=True, activation_macro_name="RGB & fans"
        )
    )
    device = HardwareConfig(
        vendor_id="1234", product_id="5678", name="Mouse", evdev_devices=[], buttons=[]
    )
    tab = DeviceTab(device=device, profile_manager=profiles, demo_mode=False)
    tab.refresh_profiles(preferred_profile_name="Gaming", publish_selection=False)
    assert tab.activation_macro_row.macro_name == "RGB & fans"

    pick(open_picker(tab.deactivation_macro_row, pickers), "Browser scroll")
    tab.activation_macro_row._clear_button.emit("clicked")

    saved = ProfileManager().get_profile("Gaming")
    assert saved is not None
    assert saved.config.activation_macro_name is None
    assert saved.config.deactivation_macro_name == "Browser scroll"
