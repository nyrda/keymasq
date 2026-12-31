from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
from keymasq.session.hardware import HardwareManager

gi = pytest.importorskip("gi")


def _configured_hardware_manager(*configs: HardwareConfig) -> HardwareManager:
    manager = HardwareManager()
    for config in configs:
        manager.save_hardware(config)
    return manager


class TestHardwareSetupDialog:
    @pytest.mark.parametrize("show_raw", [False, True])
    def test_shared_path_with_different_model_can_be_configured_separately(
        self, monkeypatch, show_raw
    ):
        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup import discovery

        path = "/dev/input/by-id/usb-Controller_Serial-event-joystick"
        first = HardwareConfig(
            vendor_id="1234",
            product_id="1001",
            name="First mode",
            evdev_devices=[EvdevDevice(path=path, device_type=DeviceType.GAMEPAD)],
            buttons=[],
        )
        second = HardwareConfig(
            vendor_id="1234",
            product_id="1002",
            name="Second mode",
            evdev_devices=[EvdevDevice(path=path, device_type=DeviceType.GAMEPAD)],
            buttons=[],
        )
        manager = _configured_hardware_manager(first)
        monkeypatch.setattr(
            discovery,
            "session_request",
            lambda *_args, **_kwargs: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event21",
                        "stable_path": path,
                        "name": "Controller",
                        "vendor_id": "1234",
                        "product_id": "1002",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    }
                ],
            },
        )
        detected = {}
        assert discovery.detect_devices_via_session(
            detected,
            hardware_manager=manager,
            show_raw_evdev_devices=show_raw,
        )
        assert len(detected) == 1
        assert all(not row.get("configured_hardware_id") for row in detected.values())
        manager.save_hardware(second)
        assert set(manager.list_hardware_ids()) == {"1234:1001", "1234:1002"}
        detected.clear()
        discovery.detect_devices_via_session(
            detected,
            hardware_manager=manager,
            show_raw_evdev_devices=show_raw,
        )
        if show_raw:
            assert all(
                interface["configured_hardware_id"] == "1234:1002"
                for row in detected.values()
                for interface in row["interfaces"]
            )
        else:
            assert not detected

    def test_hardware_setup_uses_inline_adw_dialog(self, monkeypatch):
        gi.require_version("Adw", "1")
        gi.require_version("Gtk", "4.0")
        from gi.repository import Adw, Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())

        assert isinstance(dialog, Adw.Dialog)
        assert not isinstance(dialog, Gtk.Window)

    def test_hardware_setup_escape_closes_dialog(self, monkeypatch):
        gi.require_version("Gdk", "4.0")
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gdk, Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        closed: list[bool] = []
        dialog.close = lambda: closed.append(True)  # type: ignore[method-assign]

        handled = dialog._on_key_pressed(
            Gtk.EventControllerKey.new(),
            Gdk.KEY_Escape,
            0,
            Gdk.ModifierType(0),
        )

        assert handled is True
        assert closed == [True]

    def test_uinput_identity_groups_same_model_over_unstable_event_path(self):
        from keymasq.gui.wizards.hardware_setup.identity import logical_hardware_identity_key

        first_key = logical_hardware_identity_key(
            model_id="1234:1001",
            device_types=["gamepad"],
            stable_path="/dev/input/event30",
            phys="py-evdev-uinput",
        )
        second_key = logical_hardware_identity_key(
            model_id="1234:1001",
            device_types=["keyboard"],
            stable_path="/dev/input/event7",
            phys="py-evdev-uinput",
        )
        other_model_key = logical_hardware_identity_key(
            model_id="046d:c24f",
            device_types=["gamepad"],
            stable_path="/dev/input/event29",
            phys="py-evdev-uinput",
        )

        assert first_key == second_key
        assert first_key == "uinput-model:1234:1001"
        assert other_model_key == "uinput-model:046d:c24f"

    def test_keymasq_gamepad_identity_uses_event_path_when_no_stable_path(self):
        from keymasq.gui.wizards.hardware_setup.identity import logical_hardware_identity_key

        first_key = logical_hardware_identity_key(
            model_id="045e:02a1",
            device_types=["gamepad"],
            stable_path="/dev/input/event20",
            phys="usb-0000:0e:00.3-1.2/input0",
            path="/dev/input/event20",
            config_path="keymasq:045e:02a1",
        )
        second_key = logical_hardware_identity_key(
            model_id="045e:02a1",
            device_types=["gamepad"],
            stable_path="/dev/input/event21",
            phys="usb-0000:0e:00.3-1.2/input0",
            path="/dev/input/event21",
            config_path="keymasq:045e:02a1",
        )

        assert first_key == "path:/dev/input/event20"
        assert second_key == "path:/dev/input/event21"

    def test_identity_prefers_by_id_config_path_over_event_stable_path(self):
        from keymasq.gui.wizards.hardware_setup.identity import logical_hardware_identity_key

        keyboard_key = logical_hardware_identity_key(
            model_id="1234:5678",
            device_types=["keyboard"],
            stable_path="/dev/input/event20",
            phys="usb-0000:0e:00.3-1.2/input0",
            path="/dev/input/event20",
            config_path="/dev/input/by-id/usb-Test-if03-event-kbd",
        )
        gamepad_key = logical_hardware_identity_key(
            model_id="1234:5678",
            device_types=["gamepad"],
            stable_path="/dev/input/event21",
            phys="usb-0000:0e:00.3-1.2/input0",
            path="/dev/input/event21",
            config_path="/dev/input/by-id/usb-Test-if04-event-joystick",
        )

        assert keyboard_key == "by-id:usb-Test"
        assert gamepad_key == "path:/dev/input/by-id/usb-Test-if04-event-joystick"

    def test_interface_id_for_config_uses_type_without_by_id(self):
        from keymasq.gui.wizards.hardware_setup.identity import interface_id_for_config

        used_ids: set[str] = set()

        first = interface_id_for_config(
            {
                "stable_path": "/dev/input/event7",
                "config_path": "keymasq:2dc8:3106",
                "device_types": ["gamepad"],
            },
            used_ids,
        )
        second = interface_id_for_config(
            {
                "stable_path": "/dev/input/event8",
                "config_path": "keymasq:2dc8:3106",
                "device_types": ["gamepad"],
            },
            used_ids,
        )

        assert first == "gamepad"
        assert second == "gamepad_2"

    def test_interface_id_for_config_uses_by_id_suffix(self):
        from keymasq.gui.wizards.hardware_setup.identity import interface_id_for_config

        iface_id = interface_id_for_config(
            {
                "stable_path": "/dev/input/by-id/usb-Test-if02-event-joystick",
                "config_path": "/dev/input/by-id/usb-Test-if02-event-joystick",
                "device_types": ["gamepad"],
            },
            set(),
        )

        assert iface_id == "if02_joystick"

    def test_interface_id_for_config_prefers_by_id_config_path(self):
        from keymasq.gui.wizards.hardware_setup.identity import interface_id_for_config

        iface_id = interface_id_for_config(
            {
                "stable_path": "/dev/input/event20",
                "config_path": "/dev/input/by-id/usb-Test-if03-event-kbd",
                "device_types": ["keyboard"],
            },
            set(),
        )

        assert iface_id == "if03_kbd"

    def test_raw_evdev_mode_requests_other_devices_and_disables_grouping(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        requests: list[dict] = []

        def fake_session_request(payload, timeout=3.0):
            requests.append(dict(payload))
            return {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/event20",
                        "name": "Virtgaming Generic Joystick",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "1234",
                        "product_id": "1002",
                        "device_type": "other",
                        "device_types": ["other"],
                    },
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/event21",
                        "name": "Virtgaming Generic Joystick Keyboard",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "1234",
                        "product_id": "1002",
                        "device_type": "keyboard",
                        "device_types": ["keyboard"],
                    },
                ],
            }

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(hardware_setup_mod, "session_request", fake_session_request)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.show_raw = True
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert requests == [
            {
                "command": "list_devices_for_recording",
                "include_other": True,
                "include_motion": True,
            }
        ]
        assert set(detected_devices) == {"raw:/dev/input/event20", "raw:/dev/input/event21"}
        assert detected_devices["raw:/dev/input/event20"]["paths"] == ["/dev/input/event20"]
        assert detected_devices["raw:/dev/input/event21"]["paths"] == ["/dev/input/event21"]

    def test_raw_evdev_toggle_is_disabled_during_detection(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        original_detect = HardwareSetupDialog._detect_devices
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", original_detect)

        scheduled: list[tuple[object, object, object]] = []
        monkeypatch.setattr(
            hardware_setup_mod,
            "run_gui_task",
            lambda worker, callback, on_done=None: scheduled.append((worker, callback, on_done)),
        )

        assert dialog.raw_evdev_check.get_sensitive() is True

        dialog._detect_devices()

        assert dialog.raw_evdev_check.get_sensitive() is False
        assert len(scheduled) == 1

        dialog._on_detected_devices_done()

        assert dialog.raw_evdev_check.get_sensitive() is True

    def test_refresh_invalidates_pending_interface_discovery(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        original_detect = HardwareSetupDialog._detect_devices
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", original_detect)
        dialog._discovery_state.detected_devices = {
            "1234:5678": {
                "vendor_id": "1234",
                "product_id": "5678",
                "hardware_id": "1234:5678",
                "name": "Pending Device",
                "interfaces": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/event20",
                        "name": "Pending Device",
                        "device_types": ["mouse"],
                    }
                ],
            }
        }
        row = Gtk.ListBoxRow()
        row.hardware_id = "1234:5678"
        dialog.device_list.append(row)
        scheduled: list[
            tuple[Callable[[], Any], Callable[[Any], Any], Callable[[], Any] | None]
        ] = []
        monkeypatch.setattr(
            hardware_setup_mod,
            "run_gui_task",
            lambda worker, callback, on_done=None: scheduled.append((worker, callback, on_done)),
        )
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_discover_interfaces",
            lambda _self, _selected: {
                "mouse": {
                    "id": "mouse",
                    "path": "/dev/input/event20",
                    "stable_path": "/dev/input/event20",
                    "name": "Pending Device",
                    "device_types": ["mouse"],
                }
            },
        )
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_collect_detected_devices",
            lambda _self: {},
        )

        dialog._on_device_selected(dialog.device_list, row)

        assert len(scheduled) == 1
        discover_worker, discover_callback, discover_done = scheduled[0]
        stale_request_id = dialog._discovery_state.request_id

        dialog._detect_devices()

        assert dialog._discovery_state.selected_device is None
        assert dialog.next_btn.get_sensitive() is False
        assert dialog._discovery_state.request_id > stale_request_id
        assert len(scheduled) == 2

        discover_callback(hardware_setup_mod.GuiTaskResult(value=discover_worker()))
        if discover_done:
            discover_done()

        assert dialog._discovery_state.selected_device is None
        assert dialog._discovery_state.discovered_interfaces == {}
        assert dialog.next_btn.get_sensitive() is False

    def test_select_evdev_only_emits_raw_evdev_devices_without_saving(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def save_hardware(self, config) -> None:
                raise AssertionError("select mode must not save hardware")

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(
            Gtk.Window(),
            _HardwareManager(),
            raw_evdev_only=True,
            select_evdev_only=True,
        )
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "5678",
            "name": "Raw Device",
        }
        dialog._discovery_state.discovered_interfaces = {
            "event20": {
                "id": "event20",
                "stable_path": "/dev/input/by-id/usb-Test-event-kbd",
                "config_path": "/dev/input/by-id/usb-Test-event-kbd",
                "path": "/dev/input/event20",
                "name": "Raw Device",
                "device_type": DeviceType.KEYBOARD,
                "device_types": ["keyboard"],
                "capabilities": ["key_a"],
            }
        }
        selected = []
        closed: list[bool] = []
        dialog.connect(
            "evdev-devices-selected",
            lambda _dialog, devices: selected.extend(devices),
        )
        dialog.close = lambda: closed.append(True)  # type: ignore[method-assign]

        dialog._on_next(Gtk.Button())

        assert dialog.raw_evdev_check.get_active() is True
        assert dialog.raw_evdev_check.get_sensitive() is False
        assert dialog.next_btn.get_label() == "Add"
        assert [device.path for device in selected] == ["/dev/input/by-id/usb-Test-event-kbd"]
        assert selected[0].id == "event20"
        assert selected[0].device_type == DeviceType.KEYBOARD
        assert closed == [True]

    def test_select_evdev_only_keeps_discovered_motion_layout(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        import evdev
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog
        from keymasq.gui.wizards.hardware_setup.types import EvdevDeviceSelection

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(
            Gtk.Window(),
            SimpleNamespace(),
            raw_evdev_only=True,
            select_evdev_only=True,
        )
        dialog._discovery_state.selected_device = {
            "vendor_id": "054c",
            "product_id": "0ce6",
            "name": "DualSense Motion Sensors",
        }
        dialog._discovery_state.discovered_interfaces = {
            "motion": {
                "id": "motion",
                "stable_path": "/dev/input/by-id/usb-DualSense-event-if03",
                "path": "/dev/input/event20",
                "name": "DualSense Motion Sensors",
                "device_type": DeviceType.MOTION,
                "device_types": ["motion"],
                "driver": "hid-playstation",
                "raw_capabilities": {
                    evdev.ecodes.EV_ABS: [
                        (
                            code,
                            evdev.AbsInfo(0, -32768, 32768, 0, 0, 16),
                        )
                        for code in (
                            evdev.ecodes.ABS_RX,
                            evdev.ecodes.ABS_RY,
                            evdev.ecodes.ABS_RZ,
                        )
                    ]
                },
            }
        }
        selected: list[EvdevDeviceSelection] = []
        dialog.connect(
            "evdev-devices-selected",
            lambda _dialog, devices: selected.append(devices),
        )
        dialog.close = lambda: None  # type: ignore[method-assign]

        dialog._on_next(Gtk.Button())

        assert len(selected) == 1
        assert isinstance(selected[0], EvdevDeviceSelection)
        assert selected[0][0].device_type == DeviceType.MOTION
        assert selected[0].motion_sensors[0].source == "motion"
        assert [axis.role for axis in selected[0].motion_sensors[0].gyro_axes] == [
            "pitch",
            "yaw",
            "roll",
        ]

    def test_raw_evdev_mode_keeps_configured_event_nodes_visible(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/event20",
                        "name": "Virtgaming Generic Joystick",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "1234",
                        "product_id": "1002",
                        "device_type": "other",
                        "device_types": ["other"],
                    },
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/event21",
                        "name": "Virtgaming Generic Joystick Keyboard",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "1234",
                        "product_id": "1002",
                        "device_type": "keyboard",
                        "device_types": ["keyboard"],
                    },
                ],
            },
        )

        configured = HardwareConfig(
            vendor_id="1234",
            product_id="1002",
            name="Virtgaming Generic Joystick",
            evdev_devices=[EvdevDevice(path="/dev/input/event20", device_type=DeviceType.OTHER)],
            buttons=[],
        )
        hardware_manager = _configured_hardware_manager(configured)
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.show_raw = True
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True
        assert set(detected_devices) == {
            "1234:1002#/dev/input/event20",
            "raw:/dev/input/event21",
        }
        assert detected_devices["1234:1002#/dev/input/event20"]["paths"] == ["/dev/input/event20"]
        assert (
            detected_devices["1234:1002#/dev/input/event20"]["interfaces"][0][
                "configured_hardware_id"
            ]
            == "1234:1002"
        )
        assert detected_devices["raw:/dev/input/event21"]["paths"] == ["/dev/input/event21"]

    def test_raw_evdev_mode_keeps_grabbed_rows_without_consuming_duplicate_id(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/event20",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                        "grabbed_by_keymasq": True,
                        "source_hardware_id": "045e:02a1",
                        "source_interface_id": "gamepad",
                    },
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/event21",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.3/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                ],
            },
        )

        hardware_manager = _configured_hardware_manager(
            HardwareConfig(
                vendor_id="045e", product_id="02a1", name="Xbox", evdev_devices=[], buttons=[]
            )
        )
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.show_raw = True
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {
            "045e:02a1#/dev/input/event20",
            "raw:/dev/input/event21",
        }
        assert detected_devices["045e:02a1#/dev/input/event20"]["hardware_id"] == "045e:02a1"
        assert (
            detected_devices["045e:02a1#/dev/input/event20"]["interfaces"][0]["grabbed_by_keymasq"]
            is True
        )
        assert detected_devices["raw:/dev/input/event21"]["paths"] == ["/dev/input/event21"]

    def test_raw_unknown_device_uses_custom_empty_profile_mode(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def __init__(self) -> None:
                super().__init__()
                self.saved = []

            def save_hardware(self, config) -> None:
                self.saved.append(config)

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        hardware_manager = _HardwareManager()
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.show_raw = True
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "1002",
            "name": "Raw Device",
            "interfaces": [
                {
                    "device_type": DeviceType.OTHER,
                    "device_types": ["other"],
                }
            ],
        }
        dialog._discovery_state.discovered_interfaces = {
            "event20": {
                "id": "event20",
                "stable_path": "/dev/input/event20",
                "path": "/dev/input/event20",
                "name": "Raw Device",
                "device_type": DeviceType.OTHER,
                "device_types": ["other"],
            }
        }
        emitted = []
        dialog.emit = lambda signal, config: emitted.append((signal, config))
        dialog.close = lambda: None

        dialog._refresh_configure_modes()
        dialog._save_custom_config()

        assert dialog._template_state.values == ["custom"]
        assert dialog._template_state.current == "custom"
        assert dialog.describe_subtitle.get_label() == "Create an empty profile for this raw device"
        saved = hardware_manager.saved[0]
        assert saved.evdev_devices[0].device_type == DeviceType.OTHER
        assert saved.buttons == []
        assert emitted == [("device-created", saved)]

    def test_raw_evdev_discovery_uses_logical_config_path_without_by_id(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_read_interface_capabilities",
            lambda self, _path: ([], {}),
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.show_raw = True
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "1002",
            "interfaces": [
                {
                    "path": "/dev/input/event20",
                    "stable_path": "/dev/input/event20",
                    "name": "Raw Device",
                    "device_type": DeviceType.OTHER,
                    "device_types": ["other"],
                }
            ],
        }

        dialog._discovery_state.discovered_interfaces = dialog._discover_interfaces(
            dialog._discovery_state.selected_device
        )

        raw_iface = next(iter(dialog._discovery_state.discovered_interfaces.values()))
        assert raw_iface.get("config_path") == "keymasq:1234:1002"

        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "1002",
            "interfaces": [],
        }
        monkeypatch.setattr(
            hardware_setup_mod,
            "find_all_interfaces",
            lambda _vid, _pid: [
                {
                    "path": "/dev/input/event21",
                    "stable_path": "/dev/input/event21",
                    "name": "Raw Device Keyboard",
                }
            ],
        )

        dialog._discovery_state.discovered_interfaces = dialog._discover_interfaces(
            dialog._discovery_state.selected_device
        )

        fallback_iface = next(iter(dialog._discovery_state.discovered_interfaces.values()))
        assert fallback_iface.get("config_path") == "keymasq:1234:1002"

    def test_build_evdev_devices_preserves_product_detection_path_without_by_id(self):
        from keymasq.gui.wizards.hardware_setup import templates

        devices = templates.build_evdev_devices(
            [
                {
                    "id": "mouse",
                    "path": "/dev/input/event20",
                    "stable_path": "/dev/input/event20",
                    "config_path": "keymasq:1234:1002",
                    "device_types": ["mouse"],
                }
            ]
        )

        assert devices[0].path == "keymasq:1234:1002"

    def test_configured_identity_skips_phys_probe_for_by_id_path(self, monkeypatch):
        from keymasq.common.model.core import DeviceType
        from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
        from keymasq.gui.wizards.hardware_setup import inventory

        stable_path = "/dev/input/by-id/usb-Test_Mouse-event-mouse"
        configured = HardwareConfig(
            vendor_id="1234",
            product_id="5678",
            name="Test Mouse",
            evdev_devices=[
                EvdevDevice(path=stable_path, device_type=DeviceType.MOUSE),
            ],
            buttons=[],
        )
        monkeypatch.setattr(
            inventory,
            "configured_device_phys",
            lambda _device: pytest.fail("by-id identities must not probe phys"),
        )

        keys = inventory.configured_identity_hardware_ids(_configured_hardware_manager(configured))

        assert keys[("1234:5678", "by-id:usb-Test_Mouse")] == "1234:5678"

    def test_interface_expander_is_shown_for_normal_rows_only(self):
        from keymasq.gui.wizards.hardware_setup import rows

        assert rows.should_show_interface_expander(False, [{}]) is True
        assert rows.should_show_interface_expander(False, [{}, {}]) is True
        assert rows.should_show_interface_expander(True, [{}]) is False
        assert rows.should_show_interface_expander(True, [{}, {}]) is False

    @pytest.mark.parametrize("reserved", [False, True])
    def test_selecting_owned_raw_row_allows_unconfigured_reservation(self, monkeypatch, reserved):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup import rows
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.show_raw = True
        dialog._discovery_state.detected_devices = {
            "045e:02a1#/dev/input/event20": {
                "vendor_id": "045e",
                "product_id": "02a1",
                "name": "Xbox 360 Wireless Receiver",
                "interfaces": [
                    {
                        "path": "/dev/input/event20",
                        "grabbed_by_keymasq": True,
                        "reserved_for_masking": reserved,
                        "source_hardware_id": "045e:02a1",
                        "source_interface_id": "gamepad",
                    }
                ],
            }
        }
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_discover_interfaces",
            lambda _self, _selected: {
                "gamepad": {
                    "id": "gamepad",
                    "path": "/dev/input/event20",
                    "stable_path": "/dev/input/event20",
                    "name": "Xbox 360 Wireless Receiver",
                    "device_types": ["gamepad"],
                }
            },
        )
        scheduled: list[
            tuple[Callable[[], Any], Callable[[Any], Any], Callable[[], Any] | None]
        ] = []
        monkeypatch.setattr(
            hardware_setup_mod,
            "run_gui_task",
            lambda worker, callback, on_done=None: scheduled.append((worker, callback, on_done)),
        )
        row = Gtk.ListBoxRow()
        row.hardware_id = "045e:02a1#/dev/input/event20"
        dialog.device_list.append(row)
        dialog.next_btn.set_sensitive(True)

        dialog._on_device_selected(None, row)

        assert (
            dialog._discovery_state.selected_device
            is dialog._discovery_state.detected_devices[row.hardware_id]
        )
        assert dialog.next_btn.get_sensitive() is False

        worker, callback, on_done = scheduled[0]
        callback(hardware_setup_mod.GuiTaskResult(value=worker()))
        if on_done:
            on_done()

        assert dialog.next_btn.get_sensitive() is reserved
        assert dialog._template_state.values == ["gamepad"]
        assert rows.device_in_use_summary(dialog._discovery_state.selected_device) == (
            "Masked · Available to add" if reserved else "In use by 045e:02a1 (gamepad)"
        )

    def test_device_in_use_summary_ignores_non_dict_interfaces(self):
        from keymasq.gui.wizards.hardware_setup import rows

        summary = rows.device_in_use_summary(
            {
                "interfaces": [
                    "invalid",
                    {"configured_hardware_id": "045e:02a1"},
                ]
            },
        )

        assert summary == "Configured as 045e:02a1"

    def test_selecting_row_without_expander_still_enables_next(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.detected_devices = {
            "1234:1002": {
                "vendor_id": "1234",
                "product_id": "1002",
                "hardware_id": "1234:1002",
                "interfaces": [],
            }
        }
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_discover_interfaces",
            lambda _self, _selected: {
                "input": {
                    "id": "input",
                    "stable_path": "/dev/input/event20",
                    "path": "/dev/input/event20",
                    "name": "Test Input",
                    "device_types": ["mouse"],
                    "capabilities": [],
                }
            },
        )
        monkeypatch.setattr(
            hardware_setup_mod,
            "run_gui_task",
            lambda worker, callback, on_done=None: (
                callback(hardware_setup_mod.GuiTaskResult(value=worker())),
                on_done() if on_done else None,
            ),
        )
        row = Gtk.ListBoxRow()
        row.hardware_id = "1234:1002"

        dialog._on_device_selected(dialog.device_list, row)

        assert (
            dialog._discovery_state.selected_device
            is dialog._discovery_state.detected_devices["1234:1002"]
        )
        assert dialog.next_btn.get_sensitive() is True

    def test_selecting_row_defers_interface_discovery_to_gui_task(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import dialog as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.detected_devices = {
            "1234:1002": {
                "vendor_id": "1234",
                "product_id": "1002",
                "hardware_id": "1234:1002",
                "interfaces": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/event20",
                        "name": "Test Input",
                        "device_types": ["mouse"],
                    }
                ],
            }
        }
        scheduled: list[
            tuple[Callable[[], Any], Callable[[Any], Any], Callable[[], Any] | None]
        ] = []
        probes: list[str] = []
        monkeypatch.setattr(
            hardware_setup_mod,
            "run_gui_task",
            lambda worker, callback, on_done=None: scheduled.append((worker, callback, on_done)),
        )
        monkeypatch.setattr(
            HardwareSetupDialog,
            "_read_interface_capabilities",
            lambda _self, path: probes.append(path) or ([], {}),
        )
        row = Gtk.ListBoxRow()
        row.hardware_id = "1234:1002"

        dialog._on_device_selected(dialog.device_list, row)

        assert len(scheduled) == 1
        assert probes == []
        assert dialog.next_btn.get_sensitive() is False

        worker, callback, on_done = scheduled[0]
        callback(hardware_setup_mod.GuiTaskResult(value=worker()))
        if on_done:
            on_done()

        assert probes == ["/dev/input/event20"]
        assert dialog._discovery_state.discovered_interfaces
        assert dialog.next_btn.get_sensitive() is True

    def test_refresh_configure_modes_offers_gamepad_first(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.selected_device = {
            "interfaces": [
                {
                    "device_type": "gamepad",
                    "device_types": ["gamepad"],
                },
                {
                    "device_type": "keyboard",
                    "device_types": ["keyboard"],
                },
            ]
        }

        dialog._refresh_configure_modes()

        assert dialog._template_state.values == ["gamepad", "keyboard"]
        assert dialog._template_state.current == "gamepad"
        assert dialog.describe_subtitle.get_label() == "Review the detected controller controls"

    def test_refresh_configure_modes_prefers_mouse_keyboard_template(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.selected_device = {
            "interfaces": [
                {
                    "device_type": "mouse",
                    "device_types": ["mouse"],
                },
                {
                    "device_type": "keyboard",
                    "device_types": ["keyboard"],
                },
            ]
        }

        dialog._refresh_configure_modes()

        assert dialog._template_state.values == ["mouse_keyboard", "mouse", "keyboard"]
        assert dialog._template_state.current == "mouse_keyboard"
        assert (
            dialog.describe_subtitle.get_label() == "Create a standard keyboard and mouse profile"
        )

    def test_refresh_configure_modes_prefers_discovered_interfaces(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        dialog._discovery_state.selected_device = {
            "interfaces": [
                {
                    "device_type": "keyboard",
                    "device_types": ["keyboard"],
                }
            ]
        }
        dialog._discovery_state.discovered_interfaces = {
            "mouse": {
                "id": "mouse",
                "path": "/dev/input/event20",
                "stable_path": "/dev/input/event20",
                "name": "Fallback Mouse",
                "device_types": ["mouse"],
            }
        }

        dialog._refresh_configure_modes()

        assert dialog._template_state.values == ["mouse"]
        assert dialog._template_state.current == "mouse"

    def test_selected_config_id_only_stores_numbered_ids(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())

        assert (
            dialog._selected_config_id(
                {
                    "vendor_id": "045e",
                    "product_id": "02a1",
                    "hardware_id": "045e:02a1",
                }
            )
            is None
        )
        assert (
            dialog._selected_config_id(
                {
                    "vendor_id": "045e",
                    "product_id": "02a1",
                    "hardware_id": "045e:02a1@2",
                }
            )
            == "045e:02a1@2"
        )

    def test_raw_selected_config_id_allocates_lowest_free_id(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(
            Gtk.Window(),
            _configured_hardware_manager(
                HardwareConfig(
                    vendor_id="045e", product_id="02a1", name="Xbox", evdev_devices=[], buttons=[]
                )
            ),
        )
        dialog._discovery_state.show_raw = True

        assert (
            dialog._selected_config_id(
                {
                    "vendor_id": "045e",
                    "product_id": "02a1",
                    "hardware_id": "045e:02a1",
                    "interfaces": [{"path": "/dev/input/event28"}],
                }
            )
            == "045e:02a1@2"
        )

    def test_model_path_gamepad_selected_config_id_allocates_lowest_free_id(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(
            Gtk.Window(),
            _configured_hardware_manager(
                *[
                    HardwareConfig(
                        vendor_id="045e",
                        product_id="02a1",
                        name="Xbox",
                        evdev_devices=[],
                        buttons=[],
                        id=hardware_id,
                    )
                    for hardware_id in ["045e:02a1", "045e:02a1@3", "045e:02a1@5"]
                ]
            ),
        )

        assert (
            dialog._selected_config_id(
                {
                    "vendor_id": "045e",
                    "product_id": "02a1",
                    "hardware_id": "045e:02a1@7",
                    "interfaces": [
                        {
                            "path": "/dev/input/event28",
                            "stable_path": "/dev/input/event28",
                            "device_types": ["gamepad"],
                        }
                    ],
                }
            )
            == "045e:02a1@2"
        )

    def test_detect_devices_via_session_skips_keymasq_virtual_uinput_devices(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup import inventory as hardware_setup_inventory
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(hardware_setup_inventory, "resolve_stable_path", lambda path: path)
        session_devices = [
            {
                "path": "/dev/input/event22",
                "name": "keymasq-gamepad",
                "phys": "keymasq/virtual-gamepad-1",
                "vendor_id": "045e",
                "product_id": "028e",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
            },
            {
                "path": "/dev/input/event23",
                "name": "Xbox 360 Controller",
                "phys": "keymasq/virtual-gamepad-2",
                "vendor_id": "045e",
                "product_id": "028e",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
                "recording_kind": "keymasq_output",
            },
            {
                "path": "/dev/input/event24",
                "name": "Logitech G920 Driving Force Racing Wheel for Xbox One",
                "phys": "keymasq/passthrough/046d:c262/joystick",
                "vendor_id": "046d",
                "product_id": "c262",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
                "recording_kind": "keymasq_passthrough",
                "source_hardware_id": "046d:c262",
            },
            {
                "path": "/dev/input/event25",
                "name": "8BitDo Pro 2",
                "phys": "keymasq/passthrough/2dc8:6012/joystick",
                "vendor_id": "2dc8",
                "product_id": "6012",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
            },
            {
                "path": "/dev/input/event10",
                "name": "Real USB Mouse",
                "phys": "usb-0000:00:14.0-1/input0",
                "vendor_id": "1234",
                "product_id": "5678",
                "device_type": "mouse",
                "device_types": ["mouse"],
            },
            {
                "path": "/dev/input/event28",
                "name": "Logitech G920 Driving Force Racing Wheel for Xbox One",
                "phys": "py-evdev-uinput",
                "vendor_id": "046d",
                "product_id": "c262",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
            },
            {
                "path": "/dev/input/event11",
                "name": "Configured Keyboard",
                "phys": "usb-0000:00:14.0-2/input0",
                "vendor_id": "9999",
                "product_id": "0001",
                "device_type": "keyboard",
                "device_types": ["keyboard"],
            },
        ]
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": list(session_devices),
            },
        )

        hardware_manager = _configured_hardware_manager(
            HardwareConfig(
                vendor_id="9999",
                product_id="0001",
                name="Configured Keyboard",
                evdev_devices=[
                    EvdevDevice(
                        path="/dev/input/event11",
                        device_type=DeviceType.KEYBOARD,
                        phys="usb-0000:00:14.0-2/input0",
                    )
                ],
                buttons=[],
            )
        )
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True
        assert detected_devices == {
            "1234:5678": {
                "name": "Real USB Mouse",
                "display_name": "Real USB Mouse",
                "hardware_id": "1234:5678",
                "model_id": "1234:5678",
                "vendor_id": "1234",
                "product_id": "5678",
                "paths": ["/dev/input/event10"],
                "interfaces": [
                    {
                        "path": "/dev/input/event10",
                        "stable_path": "/dev/input/event10",
                        "name": "Real USB Mouse",
                        "phys": "usb-0000:00:14.0-1/input0",
                        "device_type": DeviceType.MOUSE,
                        "device_types": ["mouse"],
                    }
                ],
            },
            "046d:c262": {
                "name": "Logitech G920 Driving Force Racing Wheel for Xbox One",
                "display_name": "Logitech G920 Driving Force Racing Wheel for Xbox One",
                "hardware_id": "046d:c262",
                "model_id": "046d:c262",
                "vendor_id": "046d",
                "product_id": "c262",
                "paths": ["/dev/input/event28"],
                "interfaces": [
                    {
                        "path": "/dev/input/event28",
                        "stable_path": "/dev/input/event28",
                        "name": "Logitech G920 Driving Force Racing Wheel for Xbox One",
                        "phys": "py-evdev-uinput",
                        "device_type": DeviceType.GAMEPAD,
                        "device_types": ["gamepad"],
                    }
                ],
            },
        }

    def test_detect_devices_via_session_skips_touchpads_but_keeps_other_interfaces(
        self, monkeypatch
    ):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        session_devices = [
            {
                "path": "/dev/input/event20",
                "name": "Integrated Touchpad",
                "phys": "i2c-ELAN1200:00",
                "vendor_id": "1234",
                "product_id": "5678",
                "device_type": "other",
                "device_types": ["touchpad"],
            },
            {
                "path": "/dev/input/event21",
                "name": "Integrated Keyboard",
                "phys": "isa0060/serio0/input0",
                "vendor_id": "1234",
                "product_id": "5678",
                "device_type": "keyboard",
                "device_types": ["keyboard"],
            },
            {
                "path": "/dev/input/event22",
                "name": "Standalone Touchpad",
                "phys": "i2c-SYNA2393:00",
                "vendor_id": "9999",
                "product_id": "0001",
                "device_type": "other",
                "device_types": ["touchpad"],
            },
        ]
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": list(session_devices),
            },
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True
        assert detected_devices == {
            "1234:5678": {
                "name": "Integrated Keyboard",
                "display_name": "Integrated Keyboard",
                "hardware_id": "1234:5678",
                "model_id": "1234:5678",
                "vendor_id": "1234",
                "product_id": "5678",
                "paths": ["/dev/input/event21"],
                "interfaces": [
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/event21",
                        "name": "Integrated Keyboard",
                        "phys": "isa0060/serio0/input0",
                        "device_type": DeviceType.KEYBOARD,
                        "device_types": ["keyboard"],
                    }
                ],
            }
        }

    def test_detect_devices_via_session_skips_configured_non_usb_phys(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup import inventory as hardware_setup_inventory
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(hardware_setup_inventory, "resolve_stable_path", lambda path: path)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/event21",
                        "name": "Integrated Keyboard",
                        "phys": "isa0060/serio0/input0",
                        "vendor_id": "1234",
                        "product_id": "5678",
                        "device_type": "keyboard",
                        "device_types": ["keyboard"],
                    }
                ],
            },
        )
        monkeypatch.setattr(
            hardware_setup_inventory.evdev,
            "InputDevice",
            lambda _path: SimpleNamespace(
                phys="isa0060/serio0/input0",
                close=lambda: None,
            ),
        )
        configured = HardwareConfig(
            vendor_id="1234",
            product_id="5678",
            name="Integrated Keyboard",
            evdev_devices=[EvdevDevice(path="/dev/input/event21", device_type=DeviceType.KEYBOARD)],
            buttons=[],
        )
        hardware_manager = _configured_hardware_manager(configured)
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is False
        assert detected_devices == {}

    def test_detect_devices_via_session_numbers_gamepads_before_motion_siblings(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event22",
                        "stable_path": "/dev/input/by-id/00-controller-one-motion",
                        "name": "Controller Motion Sensors",
                        "phys": "usb-0000:00:14.0-1/input1",
                        "vendor_id": "054c",
                        "product_id": "0ce6",
                        "device_type": "motion",
                        "device_types": ["motion"],
                    },
                    {
                        "path": "/dev/input/event23",
                        "stable_path": "/dev/input/by-id/01-controller-two-motion",
                        "name": "Controller Motion Sensors",
                        "phys": "usb-0000:00:14.0-2/input1",
                        "vendor_id": "054c",
                        "product_id": "0ce6",
                        "device_type": "motion",
                        "device_types": ["motion"],
                    },
                    {
                        "path": "/dev/input/event20",
                        "stable_path": "/dev/input/by-id/10-controller-one-gamepad",
                        "name": "Controller",
                        "phys": "usb-0000:00:14.0-1/input0",
                        "vendor_id": "054c",
                        "product_id": "0ce6",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event21",
                        "stable_path": "/dev/input/by-id/11-controller-two-gamepad",
                        "name": "Controller",
                        "phys": "usb-0000:00:14.0-2/input0",
                        "vendor_id": "054c",
                        "product_id": "0ce6",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                ],
            },
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {"054c:0ce6", "054c:0ce6@2"}
        assert detected_devices["054c:0ce6"]["name"] == "Controller"
        assert detected_devices["054c:0ce6"]["paths"] == [
            "/dev/input/event20",
            "/dev/input/event22",
        ]
        assert detected_devices["054c:0ce6@2"]["name"] == "Controller"
        assert detected_devices["054c:0ce6@2"]["paths"] == [
            "/dev/input/event21",
            "/dev/input/event23",
        ]

    def test_detect_devices_via_session_keeps_duplicate_gamepad_slots(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        session_devices = [
            {
                "path": "/dev/input/event20",
                "stable_path": "/dev/input/by-id/receiver-event-joystick",
                "name": "Xbox 360 Wireless Receiver",
                "phys": "usb-0000:0e:00.3-1.2/input0",
                "vendor_id": "045e",
                "product_id": "02a1",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
            },
            {
                "path": "/dev/input/event21",
                "stable_path": "/dev/input/by-id/receiver-if02-event-joystick",
                "name": "Xbox 360 Wireless Receiver",
                "phys": "usb-0000:0e:00.3-1.2/input0",
                "vendor_id": "045e",
                "product_id": "02a1",
                "device_type": "gamepad",
                "device_types": ["gamepad"],
            },
        ]
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": list(session_devices),
            },
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {
            "045e:02a1",
            "045e:02a1@2",
        }
        assert [len(device["interfaces"]) for device in detected_devices.values()] == [1, 1]
        assert {device["interfaces"][0]["device_type"] for device in detected_devices.values()} == {
            DeviceType.GAMEPAD
        }

    def test_detect_devices_via_session_keeps_uinput_gamepads_with_shared_phys_separate(
        self, monkeypatch
    ):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event29",
                        "stable_path": "/dev/input/event29",
                        "name": "Logitech G29 Driving Force Racing Wheel",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "046d",
                        "product_id": "c24f",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event30",
                        "stable_path": "/dev/input/event30",
                        "name": "Virtgaming Xbox-Style Gamepad",
                        "phys": "py-evdev-uinput",
                        "vendor_id": "1234",
                        "product_id": "1001",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                ],
            },
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {"046d:c24f", "1234:1001"}
        assert detected_devices["046d:c24f"]["name"] == "Logitech G29 Driving Force Racing Wheel"
        assert detected_devices["046d:c24f"]["paths"] == ["/dev/input/event29"]
        assert detected_devices["1234:1001"]["name"] == "Virtgaming Xbox-Style Gamepad"
        assert detected_devices["1234:1001"]["paths"] == ["/dev/input/event30"]

    def test_detect_devices_via_session_numbers_next_duplicate_gamepad_slot(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        first_slot_path = "/dev/input/by-id/receiver-event-joystick"
        second_slot_path = "/dev/input/by-id/receiver-if02-event-joystick"
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event20",
                        "stable_path": first_slot_path,
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event21",
                        "stable_path": second_slot_path,
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                ],
            },
        )
        configured = HardwareConfig(
            vendor_id="045e",
            product_id="02a1",
            name="Xbox 360 1",
            evdev_devices=[EvdevDevice(path=first_slot_path, device_type=DeviceType.GAMEPAD)],
            buttons=[],
        )
        hardware_manager = _configured_hardware_manager(configured)
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {"045e:02a1@2"}
        assert detected_devices["045e:02a1@2"]["interfaces"][0]["stable_path"] == second_slot_path

    def test_detect_devices_via_session_skips_configured_by_path_alias(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup import inventory as hardware_setup_inventory
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        configured_path = "/dev/input/by-path/pci-0000:00:14.0-usb-0:1-event-mouse"
        event_path = "/dev/input/event20"
        stable_path = "/dev/input/by-id/usb-Test_Mouse-event-mouse"
        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": event_path,
                        "stable_path": stable_path,
                        "name": "Test Mouse",
                        "phys": "usb-0000:00:14.0-1/input0",
                        "vendor_id": "1234",
                        "product_id": "5678",
                        "device_type": "mouse",
                        "device_types": ["mouse"],
                    },
                ],
            },
        )
        monkeypatch.setattr(
            hardware_setup_inventory.os.path,
            "realpath",
            lambda path: event_path if path == configured_path else path,
        )
        monkeypatch.setattr(
            hardware_setup_inventory,
            "resolve_stable_path",
            lambda path: stable_path if path == event_path else path,
        )
        configured = HardwareConfig(
            vendor_id="1234",
            product_id="5678",
            name="Test Mouse",
            evdev_devices=[EvdevDevice(path=configured_path, device_type=DeviceType.MOUSE)],
            buttons=[],
        )
        hardware_manager = _configured_hardware_manager(configured)
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is False
        assert detected_devices == {}

    def test_detect_devices_via_session_keeps_no_by_id_usb_event_nodes_separate(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event10",
                        "name": "USB Mouse",
                        "phys": "usb-0000:00:14.0-1/input0",
                        "vendor_id": "1234",
                        "product_id": "5678",
                        "device_type": "mouse",
                        "device_types": ["mouse"],
                    },
                    {
                        "path": "/dev/input/event11",
                        "name": "USB Mouse",
                        "phys": "usb-0000:00:14.0-2/input0",
                        "vendor_id": "1234",
                        "product_id": "5678",
                        "device_type": "mouse",
                        "device_types": ["mouse"],
                    },
                ],
            },
        )

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {"1234:5678", "1234:5678@2"}
        assert detected_devices["1234:5678"]["paths"] == ["/dev/input/event10"]
        assert detected_devices["1234:5678@2"]["paths"] == ["/dev/input/event11"]

    def test_detect_devices_via_session_keeps_keymasq_gamepad_slots_with_shared_phys_separate(
        self, monkeypatch
    ):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup import discovery as hardware_setup_mod
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
        monkeypatch.setattr(
            hardware_setup_mod,
            "session_request",
            lambda _payload, timeout=3.0: {
                "status": "ok",
                "devices": [
                    {
                        "path": "/dev/input/event20",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event21",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event22",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                    {
                        "path": "/dev/input/event23",
                        "name": "Xbox 360 Wireless Receiver",
                        "phys": "usb-0000:0e:00.3-1.2/input0",
                        "vendor_id": "045e",
                        "product_id": "02a1",
                        "device_type": "gamepad",
                        "device_types": ["gamepad"],
                    },
                ],
            },
        )
        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        detected_devices: dict[str, dict] = {}

        assert dialog._detect_devices_via_session(detected_devices) is True

        assert set(detected_devices) == {
            "045e:02a1",
            "045e:02a1@2",
            "045e:02a1@3",
            "045e:02a1@4",
        }
        assert [len(device["interfaces"]) for device in detected_devices.values()] == [
            1,
            1,
            1,
            1,
        ]

    def test_save_gamepad_config_builds_buttons_from_capabilities(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        import evdev
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def __init__(self) -> None:
                super().__init__()
                self.saved = []

            def save_hardware(self, config) -> None:
                self.saved.append(config)

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        hardware_manager = _HardwareManager()
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "5678",
            "name": "Test Pad",
        }
        dialog._discovery_state.discovered_interfaces = {
            "joystick": {
                "id": "joystick",
                "stable_path": "/dev/input/by-id/test-pad",
                "path": "/dev/input/event10",
                "name": "Test Pad",
                "device_type": DeviceType.GAMEPAD,
                "device_types": ["gamepad"],
                "capabilities": ["btn_start", "btn_south", "btn_east"],
                "raw_capabilities": {
                    evdev.ecodes.EV_KEY: [
                        evdev.ecodes.BTN_START,
                        evdev.ecodes.BTN_SOUTH,
                        evdev.ecodes.BTN_EAST,
                    ]
                },
            }
        }
        emitted = []
        dialog.emit = lambda signal, config: emitted.append((signal, config))
        dialog.close = lambda: None

        dialog._save_gamepad_config()

        assert len(hardware_manager.saved) == 1
        saved = hardware_manager.saved[0]
        assert saved.id is None
        assert saved.evdev_devices[0].device_type == DeviceType.GAMEPAD
        assert [button.id for button in saved.buttons] == ["btn_start", "btn_east", "btn_south"]
        assert [button.label for button in saved.buttons] == ["Start", "B", "A"]
        assert [button.evdev_code for button in saved.buttons] == [
            evdev.ecodes.BTN_START,
            evdev.ecodes.BTN_EAST,
            evdev.ecodes.BTN_SOUTH,
        ]
        assert all(button.type == "gamepad" for button in saved.buttons)
        assert emitted == [("device-created", saved)]

    def test_save_gamepad_config_builds_sticks_and_triggers_from_abs_capabilities(
        self,
        monkeypatch,
    ):
        gi.require_version("Gtk", "4.0")
        import evdev
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def __init__(self) -> None:
                super().__init__()
                self.saved = []

            def save_hardware(self, config) -> None:
                self.saved.append(config)

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        hardware_manager = _HardwareManager()
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "5678",
            "name": "Test Pad",
        }
        dialog._discovery_state.discovered_interfaces = {
            "joystick": {
                "id": "joystick",
                "stable_path": "/dev/input/by-id/test-pad",
                "path": "/dev/input/event10",
                "name": "Test Pad",
                "device_type": DeviceType.GAMEPAD,
                "device_types": ["gamepad"],
                "capabilities": [],
                "raw_capabilities": {
                    evdev.ecodes.EV_ABS: [
                        evdev.ecodes.ABS_X,
                        evdev.ecodes.ABS_Y,
                        evdev.ecodes.ABS_RX,
                        evdev.ecodes.ABS_RY,
                        evdev.ecodes.ABS_Z,
                        evdev.ecodes.ABS_RZ,
                    ]
                },
            }
        }
        dialog.emit = lambda _signal, _config: None
        dialog.close = lambda: None

        dialog._save_gamepad_config()

        saved = hardware_manager.saved[0]
        analogs = {analog.id: analog for analog in saved.analog_inputs}
        assert set(analogs) == {"left_stick", "right_stick", "left_trigger", "right_trigger"}
        assert analogs["left_trigger"].type == "axis"
        assert analogs["left_trigger"].axes[0].role == "x"
        assert analogs["left_trigger"].axes[0].evdev_code == evdev.ecodes.ABS_Z
        assert analogs["right_trigger"].type == "axis"
        assert analogs["right_trigger"].axes[0].evdev_code == evdev.ecodes.ABS_RZ

    def test_save_mouse_keyboard_config_builds_standard_template(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def __init__(self) -> None:
                super().__init__()
                self.saved = []

            def save_hardware(self, config) -> None:
                self.saved.append(config)

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        hardware_manager = _HardwareManager()
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.selected_device = {
            "vendor_id": "1234",
            "product_id": "5678",
            "name": "Combo Device",
        }
        dialog._discovery_state.discovered_interfaces = {
            "mouse": {
                "id": "mouse",
                "stable_path": "/dev/input/by-id/test-mouse",
                "path": "/dev/input/event10",
                "name": "Combo Mouse",
                "device_type": DeviceType.MOUSE,
                "device_types": ["mouse"],
                "capabilities": [
                    "btn_left",
                    "btn_right",
                    "btn_middle",
                    "btn_side",
                    "btn_extra",
                    "rel_wheel",
                ],
            },
            "kbd": {
                "id": "kbd",
                "stable_path": "/dev/input/by-id/test-kbd",
                "path": "/dev/input/event11",
                "name": "Combo Keyboard",
                "device_type": DeviceType.KEYBOARD,
                "device_types": ["keyboard"],
                "capabilities": ["key_a", "key_b"],
            },
        }
        emitted = []
        dialog.emit = lambda signal, config: emitted.append((signal, config))
        dialog.close = lambda: None

        dialog._save_mouse_keyboard_config()

        assert len(hardware_manager.saved) == 1
        saved = hardware_manager.saved[0]
        assert [device.id for device in saved.evdev_devices] == ["mouse", "kbd"]
        assert [device.device_type for device in saved.evdev_devices] == [
            DeviceType.MOUSE,
            DeviceType.KEYBOARD,
        ]
        assert [button.id for button in saved.buttons[:5]] == [
            "btn_left",
            "btn_right",
            "btn_middle",
            "btn_back",
            "btn_forward",
        ]
        assert [button.evdev for button in saved.buttons[:5]] == [
            "btn_left",
            "btn_right",
            "btn_middle",
            "btn_side",
            "btn_extra",
        ]
        assert all(button.source == "mouse" for button in saved.buttons[:5])
        assert [button.id for button in saved.buttons[5:7]] == ["wheel_up", "wheel_down"]
        assert [button.evdev for button in saved.buttons[5:7]] == ["rel_wheel", "rel_wheel"]
        assert [button.evdev_value for button in saved.buttons[5:7]] == [1, -1]
        assert all(button.source == "mouse" for button in saved.buttons[5:7])
        assert saved.buttons[7].source == "kbd"
        assert saved.buttons[7].id == "key_esc"
        assert emitted == [("device-created", saved)]

    def test_save_mouse_config_keeps_grouped_keyboard_interface(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.common.model.core import DeviceType
        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        class _HardwareManager(HardwareManager):
            def __init__(self) -> None:
                super().__init__()
                self.saved = []

            def save_hardware(self, config) -> None:
                self.saved.append(config)

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        hardware_manager = _HardwareManager()
        dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
        dialog._discovery_state.selected_device = {
            "vendor_id": "1532",
            "product_id": "00b4",
            "name": "Razer Naga",
        }
        dialog._discovery_state.discovered_interfaces = {
            "mouse": {
                "id": "mouse",
                "stable_path": "/dev/input/by-id/usb-Razer_Naga-event-mouse",
                "path": "/dev/input/event5",
                "name": "Razer Naga",
                "device_type": DeviceType.MOUSE,
                "device_types": ["mouse"],
                "capabilities": ["btn_left", "btn_right", "rel_wheel"],
            },
            "kbd": {
                "id": "kbd",
                "stable_path": "/dev/input/by-id/usb-Razer_Naga-if02-event-kbd",
                "path": "/dev/input/event7",
                "name": "Razer Naga",
                "device_type": DeviceType.KEYBOARD,
                "device_types": ["keyboard"],
                "capabilities": ["key_a"],
            },
        }
        dialog.emit = lambda _signal, _config: None
        dialog.close = lambda: None

        dialog._save_mouse_config()

        saved = hardware_manager.saved[0]
        assert [device.id for device in saved.evdev_devices] == ["mouse", "kbd"]
        assert [device.device_type for device in saved.evdev_devices] == [
            DeviceType.MOUSE,
            DeviceType.KEYBOARD,
        ]
        assert [button.source for button in saved.buttons] == ["mouse"] * len(saved.buttons)

    def test_standard_mouse_template_adds_horizontal_wheel_when_supported(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        import evdev
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        buttons = dialog._build_standard_mouse_buttons(
            "mouse",
            include_horizontal=True,
        )

        wheel_buttons = [button for button in buttons if button.type == "wheel"]
        assert [button.id for button in wheel_buttons] == [
            "wheel_up",
            "wheel_down",
            "wheel_left",
            "wheel_right",
        ]
        assert [button.evdev_code for button in wheel_buttons] == [
            evdev.ecodes.REL_WHEEL,
            evdev.ecodes.REL_WHEEL,
            evdev.ecodes.REL_HWHEEL,
            evdev.ecodes.REL_HWHEEL,
        ]
        assert [button.evdev_value for button in wheel_buttons] == [1, -1, -1, 1]

    def test_keyboard_template_excludes_key_102nd(self, monkeypatch):
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

        monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)

        dialog = HardwareSetupDialog(Gtk.Window(), HardwareManager())
        buttons = dialog._build_standard_keyboard_buttons("kbd")

        assert "key_102nd" not in [button.id for button in buttons]


def test_keyboard_device_tab_prepends_extra_buttons_section():
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    from keymasq.common.model.core import DeviceType
    from keymasq.common.model.hardware import ButtonDefinition, EvdevDevice, HardwareConfig
    from keymasq.gui.widgets.device_tab.tab import DeviceTab

    def child_widgets(widget):
        items = []
        child = widget.get_first_child()
        while child is not None:
            items.append(child)
            child = child.get_next_sibling()
        return items

    template_buttons = [
        "key_esc",
        "key_1",
        "key_2",
        "key_3",
        "key_4",
        "key_5",
        "key_6",
        "key_7",
        "key_8",
        "key_9",
        "key_0",
        "key_minus",
        "key_equal",
        "key_backspace",
        "key_tab",
        "key_q",
        "key_w",
        "key_e",
        "key_r",
        "key_t",
        "key_y",
        "key_u",
        "key_i",
        "key_o",
        "key_p",
        "key_leftbrace",
        "key_rightbrace",
        "key_backslash",
        "key_capslock",
        "key_a",
        "key_s",
        "key_d",
        "key_f",
        "key_g",
        "key_h",
        "key_j",
        "key_k",
        "key_l",
        "key_semicolon",
        "key_apostrophe",
        "key_enter",
        "key_leftshift",
        "key_z",
        "key_x",
        "key_c",
        "key_v",
        "key_b",
        "key_n",
        "key_m",
        "key_comma",
        "key_dot",
        "key_slash",
        "key_rightshift",
        "key_leftctrl",
        "key_leftmeta",
        "key_leftalt",
        "key_space",
        "key_rightalt",
        "key_rightctrl",
        "key_rightmeta",
    ]

    buttons = [
        ButtonDefinition(id=key_id, label=key_id.upper(), evdev=key_id, source="kbd")
        for key_id in template_buttons
    ]
    buttons = [
        ButtonDefinition(id="btn_left", label="Left Click", evdev="btn_left", source="mouse"),
        ButtonDefinition(id="btn_back", label="Back", evdev="btn_side", source="mouse"),
        *buttons,
    ]

    tab = DeviceTab(
        HardwareConfig(
            vendor_id="1234",
            product_id="5678",
            name="Combo Device",
            evdev_devices=[
                EvdevDevice(path="/dev/input/event10", device_type=DeviceType.MOUSE, id="mouse"),
                EvdevDevice(path="/dev/input/event11", device_type=DeviceType.KEYBOARD, id="kbd"),
            ],
            buttons=buttons,
        ),
        profile_manager=None,
        demo_mode=True,
    )

    scrolled = child_widgets(tab)[-1]
    content = scrolled.get_child()
    if not isinstance(content, Gtk.Box):
        content = content.get_child()
    first_section = child_widgets(content)[0]

    assert isinstance(first_section, Gtk.Expander)
    assert first_section.get_label() == "Extra Buttons (2)"
    assert first_section.get_expanded() is True


def test_hardware_setup_saves_standard_keyboard_template(monkeypatch):
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    from keymasq.common.model.core import DeviceType
    from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

    class _HardwareManager(HardwareManager):
        def __init__(self) -> None:
            super().__init__()
            self.saved = []

        def save_hardware(self, config) -> None:
            self.saved.append(config)

    monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
    hardware_manager = _HardwareManager()
    dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
    dialog._discovery_state.selected_device = {
        "vendor_id": "1234",
        "product_id": "5678",
        "name": "Keyboard",
    }
    dialog._discovery_state.discovered_interfaces = {
        "kbd": {
            "id": "kbd",
            "stable_path": "/dev/input/by-id/test-kbd",
            "device_types": ["keyboard"],
        }
    }
    emitted = []
    dialog.emit = lambda signal, config: emitted.append((signal, config))
    dialog.close = lambda: None

    dialog._save_keyboard_config()

    saved = hardware_manager.saved[0]
    assert saved.evdev_devices[0].device_type == DeviceType.KEYBOARD
    assert saved.evdev_devices[0].id == "kbd"
    assert saved.buttons[0].id == "key_esc"
    assert saved.buttons[1].id == "key_grave"
    assert saved.buttons[0].source == "kbd"
    assert {button.id for button in saved.buttons} >= {
        "key_grave",
        "key_space",
        "key_leftctrl",
        "key_rightmeta",
        "key_f12",
        "key_kpenter",
    }
    assert emitted == [("device-created", saved)]


def test_hardware_setup_saves_mouse_keyboard_template_with_horizontal_wheel(monkeypatch):
    gi.require_version("Gtk", "4.0")
    import evdev
    from gi.repository import Gtk

    from keymasq.common.model.core import DeviceType
    from keymasq.gui.wizards.hardware_setup.dialog import HardwareSetupDialog

    class _HardwareManager(HardwareManager):
        def __init__(self) -> None:
            super().__init__()
            self.saved = []

        def save_hardware(self, config) -> None:
            self.saved.append(config)

    monkeypatch.setattr(HardwareSetupDialog, "_detect_devices", lambda self: None)
    hardware_manager = _HardwareManager()
    dialog = HardwareSetupDialog(Gtk.Window(), hardware_manager)
    dialog._discovery_state.selected_device = {
        "vendor_id": "1234",
        "product_id": "5678",
        "name": "Combo",
    }
    dialog._discovery_state.discovered_interfaces = {
        "mouse": {
            "id": "mouse",
            "stable_path": "/dev/input/by-id/test-mouse",
            "device_types": ["mouse"],
            "capabilities": ["btn_left"],
            "raw_capabilities": {evdev.ecodes.EV_REL: [evdev.ecodes.REL_HWHEEL]},
        },
        "kbd": {
            "id": "kbd",
            "stable_path": "/dev/input/by-id/test-kbd",
            "device_types": ["keyboard"],
            "capabilities": ["key_a"],
        },
    }
    dialog.emit = lambda _signal, _config: None
    dialog.close = lambda: None

    dialog._save_mouse_keyboard_config()

    saved = hardware_manager.saved[0]
    assert [device.id for device in saved.evdev_devices] == ["mouse", "kbd"]
    assert [device.device_type for device in saved.evdev_devices] == [
        DeviceType.MOUSE,
        DeviceType.KEYBOARD,
    ]
    by_id = {button.id: button for button in saved.buttons}
    assert by_id["btn_left"].source == "mouse"
    assert by_id["wheel_left"].source == "mouse"
    assert by_id["wheel_right"].source == "mouse"
    assert by_id["key_a"].source == "kbd"
