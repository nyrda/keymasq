import pytest

pytest.importorskip("gi")

from keymasq.common.model.actions import MappingAction  # noqa: E402
from keymasq.common.model.core import ActionType, DeviceType  # noqa: E402
from keymasq.common.model.hardware import (  # noqa: E402
    ButtonDefinition,
    EvdevDevice,
    HardwareConfig,
)
from keymasq.common.model.profiles import DeviceProfileLayer, ProfileConfig  # noqa: E402
from keymasq.common.model.superkeys import SuperkeyConfig  # noqa: E402

HARDWARE_ID = "1234:5678"


class _HardwareManager:
    def save_hardware(self, _device):
        return None


@pytest.fixture
def device_tab(temp_config_dir, monkeypatch):
    from keymasq.gui.widgets.device_tab.tab import DeviceTab
    from keymasq.session.profile.manager import ProfileManager
    from keymasq.session.superkeys import SuperkeyManager

    SuperkeyManager().save_superkey(SuperkeyConfig(name="Volume"))
    profile_manager = ProfileManager()
    for priority, name in enumerate(("Desktop", "Gaming")):
        profile_manager.save_profile(
            ProfileConfig(
                name=name,
                enabled=True,
                priority=priority,
                device_layers={
                    HARDWARE_ID: DeviceProfileLayer(
                        hardware_id=HARDWARE_ID,
                        mappings={
                            "btn_back": MappingAction(
                                action_type=ActionType.SUPERKEY, superkey_name="Volume"
                            ),
                            "btn_forward": MappingAction(
                                action_type=ActionType.KEYBOARD, target="key_b"
                            ),
                        },
                    )
                },
            )
        )
    vendor_id, product_id = HARDWARE_ID.split(":")
    tab = DeviceTab(
        device=HardwareConfig(
            vendor_id=vendor_id,
            product_id=product_id,
            name="Mouse",
            evdev_devices=[
                EvdevDevice(path="/dev/input/event0", device_type=DeviceType.MOUSE, id="mouse")
            ],
            buttons=[
                ButtonDefinition(id="btn_back", label="Back", evdev="btn_side"),
                ButtonDefinition(id="btn_forward", label="Forward", evdev="btn_extra"),
            ],
        ),
        profile_manager=profile_manager,
        hardware_manager=_HardwareManager(),
    )
    monkeypatch.setattr(tab, "_request_session_async", lambda _payload, _callback: None)
    monkeypatch.setattr(tab, "_notify_session_reload_async", lambda: None)
    tab.refresh_profiles(preferred_profile_name="Gaming", publish_selection=False)
    return tab


def _action_text(tab, button_id):
    return tab._button_widgets[button_id]._action_label.get_text()


@pytest.mark.parametrize(
    "handler", ["_on_superkey_manager_changed", "_on_motion_control_manager_changed"]
)
def test_saving_a_control_updates_mappings_without_rebuilding(device_tab, handler):
    widgets = dict(device_tab._button_widgets)
    grid = device_tab.get_last_child()
    assert "Volume" in _action_text(device_tab, "btn_back")

    profile = device_tab.profile_manager.get_profile("Gaming")
    profile.config.device_layers[HARDWARE_ID].mappings["btn_back"].superkey_name = "Loudness"
    device_tab.profile_manager.save_profile(profile.config)
    getattr(device_tab, handler)(None, "Loudness")

    assert device_tab.get_last_child() is grid
    assert device_tab._button_widgets == widgets
    assert "Loudness" in _action_text(device_tab, "btn_back")
    assert device_tab.selected_profile_name() == "Gaming"


def test_added_and_deleted_buttons_replace_only_the_grid(device_tab):
    from gi.repository import Adw

    from keymasq.gui.widgets.device_tab.add_inputs_flow import AddInputsResult

    dropdown = device_tab.profile_dropdown
    settings = device_tab.settings_frame
    grid = device_tab.get_last_child()
    added = ButtonDefinition(id="btn_task", label="Task", evdev="btn_task")

    device_tab._on_add_inputs_complete(AddInputsResult(buttons=[added], evdev_devices=[]))

    controls = {"btn_back", "btn_forward", "btn_task", "pointer"}
    assert set(device_tab._button_widgets) == controls
    assert device_tab.get_last_child() is not grid
    assert grid.get_parent() is None
    assert "key_b" in _action_text(device_tab, "btn_forward")

    device_tab._delete_button(device_tab.device.buttons[0], Adw.Dialog())

    assert set(device_tab._button_widgets) == controls - {"btn_back"}
    assert "key_b" in _action_text(device_tab, "btn_forward")
    assert "1 mapping" in device_tab._header_caption_label.get_text()
    assert device_tab.profile_dropdown is dropdown
    assert device_tab.settings_frame is settings
    assert device_tab.selected_profile_name() == "Gaming"
    assert device_tab._profile_names[dropdown.get_selected()] == "Gaming"


def test_header_icon_follows_the_device_kind(device_tab, monkeypatch):
    from keymasq.gui.icons import device_icon_names, resolve_icon_name

    monkeypatch.setattr(device_tab, "device_layout_kind", lambda: "gamepad")

    device_tab._rebuild_controls()

    assert device_tab._header_icon.get_icon_name() == resolve_icon_name(
        *device_icon_names(device_kind="gamepad")
    )
