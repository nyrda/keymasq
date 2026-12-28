# ruff: noqa: E402, I001

import subprocess
import sys

import pytest

pytest.importorskip("gi")

from keymasq.common.model.hardware import ButtonDefinition, HardwareConfig
from keymasq.common.model.profiles import ProfileConfig
from keymasq.gui import preferences
from keymasq.gui.widgets.profile_managed_tab import ProfileManagedTab
from keymasq.gui.window import device_tabs, tab_layout
from keymasq.gui.window.core import MainWindow
from keymasq.session.profile.manager import ProfileManager


def _mouse(product_id: str) -> HardwareConfig:
    return HardwareConfig(
        vendor_id="1234",
        product_id=product_id,
        name=f"Mouse {product_id}",
        evdev_devices=[],
        buttons=[ButtonDefinition(id="btn_back", label="Back", evdev="btn_side")],
    )


def test_gui_does_not_import_session_listeners_or_the_daemon() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, keymasq.gui.application; print('\\n'.join(sys.modules))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    packages = ("keymasq.keymasqd", "keymasq.session.listeners", "Xlib", "dbus_next")
    assert "keymasq.gui.application" in result.stdout.splitlines()
    assert [
        name
        for name in result.stdout.splitlines()
        if any(name == package or name.startswith(f"{package}.") for package in packages)
    ] == []


def test_adding_a_device_tab_does_not_refresh_other_tabs(temp_config_dir, monkeypatch) -> None:
    ProfileManager().save_profile(ProfileConfig(name="Gaming", enabled=True, is_permanent=True))
    preferences.save_selected_profile("Gaming")
    window = MainWindow(demo_mode=True)
    device_tabs._add_device_tab(window, _mouse("0001"))
    refreshed: list[ProfileManagedTab] = []
    refresh_profiles = ProfileManagedTab.refresh_profiles

    def record_refresh(tab, *args, **kwargs) -> None:
        refreshed.append(tab)
        refresh_profiles(tab, *args, **kwargs)

    monkeypatch.setattr(ProfileManagedTab, "refresh_profiles", record_refresh)

    second = _mouse("0002")
    device_tabs._add_device_tab(window, second)

    tab = tab_layout._child_for_hardware_id(window, second.hardware_id)
    assert refreshed == [tab]
    assert tab.selected_profile_name() == "Gaming"


def test_first_device_tab_publishes_its_profile_when_combos_are_hidden(temp_config_dir) -> None:
    ProfileManager().save_profile(ProfileConfig(name="Alpha", enabled=True, is_permanent=True))
    preferences.save_tab_layout([], {tab_layout._COMBO_TAB_ID})
    window = MainWindow(demo_mode=True)

    device_tabs._add_device_tab(window, _mouse("0001"))

    assert window.combo_tab is None
    assert window._selected_profile_name == "Alpha"
    assert preferences.load_selected_profile() == "Alpha"


def test_unchanged_preferences_are_not_written_again(temp_config_dir, monkeypatch) -> None:
    preferences.save_selected_profile("Gaming")
    writes: list[dict[str, object]] = []
    monkeypatch.setattr(
        preferences, "write_toml_atomically", lambda _path, data: writes.append(data)
    )

    preferences.save_selected_profile("Gaming")
    preferences.save_selected_profile("Desktop")

    assert writes == [{"selected_profile": "Desktop"}]
