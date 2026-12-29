import logging
from pathlib import Path
from typing import BinaryIO

import pytest

import keymasq.session.hardware as hardware_module
from keymasq.common.model.core import DeviceType
from keymasq.common.model.hardware import (
    AnalogAxisDefinition,
    AnalogInputDefinition,
    ButtonDefinition,
    EvdevDevice,
    HardwareConfig,
)
from keymasq.common.model.motion import MotionAxisDefinition, MotionSensorDefinition
from keymasq.session.hardware import HardwareManager


def _write_minimal_hardware_config(
    path: Path,
    *,
    name: str,
    vendor_id: str = "1234",
    product_id: str = "5678",
) -> None:
    path.write_text(
        f"""
[hardware]
name = "{name}"
vendor_id = "{vendor_id}"
product_id = "{product_id}"

[hardware.evdev]
devices = []

[hardware.layout]
buttons = []
""".strip(),
        encoding="utf-8",
    )


def test_hardware_manager_loads_existing_configs(temp_config_dir) -> None:
    config_path = temp_config_dir / "hardware" / "1234_5678.toml"
    config_path.write_text(
        """
[hardware]
name = "Gaming Mouse"
vendor_id = "1234"
product_id = "5678"
image = "mouse.svg"

[hardware.evdev]

[[hardware.evdev.devices]]
path = "/dev/input/event10"
type = "mouse"
id = "usb0"
phys = "usb-test/input0"
capabilities = ["btn_left"]

[hardware.layout]

[[hardware.layout.buttons]]
id = "btn_left"
label = "Left"
evdev = "btn_left"
source = "evdev"
zone = "main"
row = 1
col = 2
type = "button"
""".strip(),
        encoding="utf-8",
    )

    manager = HardwareManager()
    config = manager.get_hardware("1234:5678")

    assert config is not None
    assert config.name == "Gaming Mouse"
    assert config.image == "mouse.svg"
    assert config.evdev_devices == [
        EvdevDevice(
            path="/dev/input/event10",
            device_type=DeviceType.MOUSE,
            id="usb0",
            phys="usb-test/input0",
            capabilities=["btn_left"],
        )
    ]
    assert config.buttons == [
        ButtonDefinition(
            id="btn_left",
            label="Left",
            evdev="btn_left",
            source="evdev",
            zone="main",
            row=1,
            col=2,
            type="button",
        )
    ]
    assert manager.list_hardware_ids() == ["1234:5678"]


def test_hardware_manager_migrates_legacy_nintendo_motion_axes(temp_config_dir) -> None:
    config_path = temp_config_dir / "hardware" / "057e_2009.toml"
    config_path.write_text(
        """
[hardware]
name = "Pro Controller"
vendor_id = "057e"
product_id = "2009"

[hardware.evdev]
devices = []

[hardware.layout]
buttons = []

[[hardware.layout.motion_sensors]]
id = "motion_1"
label = "Nintendo Motion Sensor"
driver = "hid-nintendo"
calibration_version = 1
gyro_axes = [
  { role = "x", evdev = "abs_rx", invert = true },
  { role = "y", evdev = "abs_ry" },
  { role = "z", evdev = "abs_rz" },
]
accelerometer_axes = [
  { role = "x", evdev = "abs_x" },
  { role = "y", evdev = "abs_y" },
  { role = "z", evdev = "abs_z" },
]
""".strip(),
        encoding="utf-8",
    )

    config = HardwareManager().get_hardware("057e:2009")

    assert config is not None
    sensor = config.motion_sensors[0]
    assert sensor.calibration_version == 3
    assert {axis.evdev: (axis.role, axis.invert) for axis in sensor.gyro_axes} == {
        "abs_rx": ("roll", False),
        "abs_ry": ("pitch", True),
        "abs_rz": ("yaw", False),
    }
    assert {axis.evdev: (axis.role, axis.invert) for axis in sensor.accelerometer_axes} == {
        "abs_x": ("y", False),
        "abs_y": ("x", True),
        "abs_z": ("z", False),
    }


def test_nintendo_v2_accelerometer_migration_preserves_calibration() -> None:
    axes = [
        MotionAxisDefinition(
            role="z",
            evdev="abs_x",
            evdev_code=0,
            offset=12.0,
            scale=0.25,
            invert=True,
            noise=0.5,
        ),
        MotionAxisDefinition(role="x", evdev="abs_y", invert=False),
        MotionAxisDefinition(role="y", evdev="abs_z", invert=False),
    ]

    migrated = HardwareManager._migrate_motion_axes(
        axes,
        "nintendo",
        "accelerometer",
        source_version=2,
    )

    assert [(axis.evdev, axis.role, axis.invert) for axis in migrated] == [
        ("abs_x", "y", False),
        ("abs_y", "x", False),
        ("abs_z", "z", False),
    ]
    assert migrated[0].evdev_code == 0
    assert migrated[0].offset == 12.0
    assert migrated[0].scale == 0.25
    assert migrated[0].noise == 0.5


def test_hardware_manager_skips_invalid_files(
    temp_config_dir, caplog: pytest.LogCaptureFixture
) -> None:
    (temp_config_dir / "hardware" / "broken.toml").write_text("not = [valid", encoding="utf-8")

    with caplog.at_level(logging.ERROR):
        manager = HardwareManager()

    assert manager.list_hardware() == []
    assert "Failed to load" in caplog.text


def test_hardware_manager_reload_removes_deleted_configs(temp_config_dir) -> None:
    config_path = temp_config_dir / "hardware" / "1234_5678.toml"
    config_path.write_text(
        """
[hardware]
name = "Gaming Mouse"
vendor_id = "1234"
product_id = "5678"

[hardware.evdev]
devices = []

[hardware.layout]
buttons = []
""".strip(),
        encoding="utf-8",
    )

    manager = HardwareManager()
    assert manager.get_hardware("1234:5678") is not None

    config_path.unlink()
    manager.reload()

    assert manager.get_hardware("1234:5678") is None
    assert manager.list_hardware_ids() == []


def test_hardware_manager_masking_associations_survive_reload(
    temp_config_dir,
    sample_hardware_config,
) -> None:
    sample_hardware_config.masking_devices = ["a" * 24, "b" * 24]
    manager = HardwareManager()
    manager.save_hardware(sample_hardware_config)
    manager.reload()
    loaded = manager.get_hardware(sample_hardware_config.hardware_id)
    assert loaded is not None
    assert loaded.masking_devices == ["a" * 24, "b" * 24]


def test_hardware_manager_save_load_and_delete_round_trip(temp_config_dir) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="1111",
        product_id="2222",
        name="Test Mouse",
        evdev_devices=[
            EvdevDevice(
                path="/dev/input/event99",
                device_type=DeviceType.MOUSE,
                id="mouse0",
                phys="usb-test/input0",
                capabilities=["btn_left", "rel_x"],
            )
        ],
        buttons=[
            ButtonDefinition(
                id="btn_left",
                label="Left Click",
                evdev="btn_left",
                source="evdev",
                zone="main",
                row=0,
                col=0,
                type="button",
            )
        ],
        analog_inputs=[
            AnalogInputDefinition(
                id="left_stick",
                label="Left Stick",
                type="stick",
                source="joystick",
                axes=[
                    AnalogAxisDefinition(role="x", evdev="abs_x", evdev_code=0),
                    AnalogAxisDefinition(role="y", evdev="abs_y", evdev_code=1),
                ],
            ),
            AnalogInputDefinition(
                id="left_trigger",
                label="Left Trigger",
                type="axis",
                source="joystick",
                axes=[
                    AnalogAxisDefinition(role="x", evdev="abs_z", evdev_code=2),
                ],
            ),
        ],
        motion_sensors=[
            MotionSensorDefinition(
                id="motion_1",
                label="PlayStation Motion Sensor",
                source="motion",
                driver="hid-playstation",
                gyro_axes=[
                    MotionAxisDefinition(
                        role="pitch",
                        evdev="abs_rx",
                        evdev_code=3,
                        offset=12.5,
                        scale=0.001,
                        invert=True,
                        noise=0.002,
                    )
                ],
                accelerometer_axes=[
                    MotionAxisDefinition(
                        role="z",
                        evdev="abs_z",
                        evdev_code=2,
                        scale=0.01,
                    )
                ],
                calibrated_at="2026-08-31T12:00:00+02:00",
                calibration_samples=500,
            )
        ],
        image="mouse.png",
    )

    manager.save_hardware(config)

    saved_path = temp_config_dir / "hardware" / "1111_2222.toml"
    text = saved_path.read_text(encoding="utf-8")
    assert 'type = "mouse"' in text
    assert 'phys = "usb-test/input0"' in text
    assert 'image = "mouse.png"' in text
    assert 'source = "evdev"' in text
    assert 'id = "left_stick"' in text
    assert 'id = "left_trigger"' in text
    assert 'type = "axis"' in text
    assert 'evdev = "abs_x"' in text
    assert 'evdev = "abs_z"' in text
    assert 'zone = "main"' in text
    assert 'driver = "hid-playstation"' in text
    assert "gyro_axes" in text

    reloaded = HardwareManager().get_hardware("1111:2222")
    assert reloaded == config

    assert manager.delete_hardware("1111:2222") is True
    assert saved_path.exists() is False
    assert manager.delete_hardware("1111:2222") is False


def test_hardware_manager_delete_uses_loaded_noncanonical_path(temp_config_dir) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")

    manager = HardwareManager()

    assert manager.delete_hardware("1234:5678") is True
    assert not custom_path.exists()
    assert HardwareManager().get_hardware("1234:5678") is None


def test_hardware_manager_save_updates_loaded_noncanonical_path(
    temp_config_dir,
) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    canonical_path = hardware_dir / "1234_5678.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")
    manager = HardwareManager()
    updated = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="Updated Mouse",
        evdev_devices=[],
        buttons=[],
    )

    manager.save_hardware(updated)

    assert custom_path.exists()
    assert not canonical_path.exists()
    assert 'name = "Updated Mouse"' in custom_path.read_text(encoding="utf-8")
    assert sorted(path.name for path in hardware_dir.glob("*.toml")) == ["custom.toml"]
    assert HardwareManager().get_hardware("1234:5678") == updated


def test_hardware_manager_save_ignores_stale_cached_path(
    temp_config_dir,
) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    canonical_path = hardware_dir / "1234_5678.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")
    manager = HardwareManager()
    _write_minimal_hardware_config(
        custom_path,
        name="Other Device",
        vendor_id="9999",
        product_id="0001",
    )
    updated = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="Updated Mouse",
        evdev_devices=[],
        buttons=[],
    )

    manager.save_hardware(updated)

    assert 'name = "Other Device"' in custom_path.read_text(encoding="utf-8")
    assert 'name = "Updated Mouse"' in canonical_path.read_text(encoding="utf-8")
    assert HardwareManager().get_hardware("1234:5678") == updated
    assert HardwareManager().get_hardware("9999:0001") is not None


def test_hardware_manager_delete_ignores_stale_cached_path(
    temp_config_dir,
) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")
    manager = HardwareManager()
    _write_minimal_hardware_config(
        custom_path,
        name="Other Device",
        vendor_id="9999",
        product_id="0001",
    )

    assert manager.delete_hardware("1234:5678") is False
    assert custom_path.exists()
    assert manager.get_hardware("1234:5678") is None
    assert HardwareManager().get_hardware("9999:0001") is not None


def test_hardware_manager_delete_re_resolves_missing_cached_path(
    temp_config_dir,
) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    canonical_path = hardware_dir / "1234_5678.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")
    manager = HardwareManager()
    custom_path.unlink()
    _write_minimal_hardware_config(canonical_path, name="Canonical Mouse")

    assert manager.delete_hardware("1234:5678") is True
    assert not canonical_path.exists()
    assert HardwareManager().get_hardware("1234:5678") is None


def test_hardware_manager_delete_returns_false_for_only_stale_cached_path(
    temp_config_dir,
) -> None:
    hardware_dir = temp_config_dir / "hardware"
    custom_path = hardware_dir / "custom.toml"
    _write_minimal_hardware_config(custom_path, name="Custom Mouse")
    manager = HardwareManager()
    custom_path.unlink()

    assert manager.delete_hardware("1234:5678") is False
    assert manager.get_hardware("1234:5678") is None


def test_hardware_manager_storage_path_match_logs_unexpected_load_errors(
    temp_config_dir,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = HardwareManager()
    path = temp_config_dir / "hardware" / "1234_5678.toml"

    def _raise_loader_bug(_path: Path) -> HardwareConfig:
        raise RuntimeError("loader bug")

    monkeypatch.setattr(manager, "_load_config", _raise_loader_bug)

    with caplog.at_level(logging.ERROR, logger="keymasq-session.hardware"):
        assert manager._storage_path_matches_hardware_id(path, "1234:5678") is False

    assert f"Unexpected error while checking hardware storage path {path}" in caplog.text
    assert "loader bug" in caplog.text


def test_hardware_manager_delete_logs_unexpected_unlink_errors(
    temp_config_dir,
    sample_hardware_config: HardwareConfig,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = HardwareManager()
    manager.save_hardware(sample_hardware_config)
    path = temp_config_dir / "hardware" / "1234_5678.toml"
    path_type = type(path)
    original_unlink = path_type.unlink

    def _raise_unlink_bug(self: Path, missing_ok: bool = False) -> None:
        if self == path:
            raise RuntimeError("unlink bug")
        original_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(path_type, "unlink", _raise_unlink_bug)

    with caplog.at_level(logging.ERROR, logger="keymasq-session.hardware"):
        assert manager.delete_hardware(sample_hardware_config.hardware_id) is False

    assert f"Unexpected error deleting hardware config {path}" in caplog.text
    assert "unlink bug" in caplog.text


def test_hardware_manager_preserves_keymasq_logical_path(temp_config_dir) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="2dc8",
        product_id="3106",
        name="Bluetooth Pad",
        evdev_devices=[
            EvdevDevice(
                path="keymasq:2dc8:3106",
                device_type=DeviceType.GAMEPAD,
                id="gamepad",
                capabilities=["btn_south", "abs_x"],
            ),
            EvdevDevice(
                path="/dev/input/by-path/pci-test-event-joystick",
                device_type=DeviceType.GAMEPAD,
                id="manual_path",
            ),
        ],
        buttons=[],
    )

    manager.save_hardware(config)

    text = (temp_config_dir / "hardware" / "2dc8_3106.toml").read_text(encoding="utf-8")
    assert 'path = "keymasq:2dc8:3106"' in text
    assert 'path = "/dev/input/by-path/pci-test-event-joystick"' in text
    assert HardwareManager().get_hardware("2dc8:3106") == config


def test_hardware_manager_preserves_explicit_hardware_id(temp_config_dir) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="045e",
        product_id="02a1",
        name="Xbox Receiver Player 2",
        evdev_devices=[
            EvdevDevice(
                path="/dev/input/by-id/xbox-if02-event-joystick",
                device_type=DeviceType.GAMEPAD,
                id="if02_joystick",
            )
        ],
        buttons=[],
        id="045e:02a1@2",
    )

    manager.save_hardware(config)

    saved_files = list((temp_config_dir / "hardware").glob("*.toml"))
    assert len(saved_files) == 1
    assert saved_files[0].name == "045e_02a1_2.toml"
    assert manager.get_hardware(config.hardware_id) == config
    assert manager.get_hardware("045e:02a1") is None

    reloaded = HardwareManager().get_hardware(config.hardware_id)
    assert reloaded == config


def test_hardware_manager_lists_instances_in_natural_order(temp_config_dir) -> None:
    manager = HardwareManager()
    configs = [
        HardwareConfig(
            vendor_id="28de",
            product_id="11ff",
            name=name,
            evdev_devices=[],
            buttons=[],
            id=hardware_id,
        )
        for name, hardware_id in (
            ("Pad 10", "28de:11ff@10"),
            ("Named interface", "28de:11ff@gamepad"),
            ("Pad 2", "28de:11ff@2"),
            ("Pad 0", None),
        )
    ]
    for config in configs:
        manager.save_hardware(config)

    assert manager.list_hardware_ids() == [
        "28de:11ff",
        "28de:11ff@2",
        "28de:11ff@10",
        "28de:11ff@gamepad",
    ]
    assert [config.name for config in manager.list_hardware()] == [
        "Pad 0",
        "Pad 2",
        "Pad 10",
        "Named interface",
    ]


def test_hardware_manager_suffixes_colliding_sanitized_hardware_ids(temp_config_dir) -> None:
    manager = HardwareManager()
    first = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="USB Path",
        evdev_devices=[],
        buttons=[],
        id="1234:5678@usb/foo",
    )
    second = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="USB Underscore",
        evdev_devices=[],
        buttons=[],
        id="1234:5678@usb_foo",
    )

    manager.save_hardware(first)
    manager.save_hardware(second)

    saved_names = sorted(path.name for path in (temp_config_dir / "hardware").glob("*.toml"))
    assert saved_names == ["1234_5678_usb_foo.toml", "1234_5678_usb_foo_2.toml"]

    reloaded = HardwareManager()
    assert reloaded.get_hardware(first.hardware_id) == first
    assert reloaded.get_hardware(second.hardware_id) == second

    assert reloaded.delete_hardware(second.hardware_id) is True
    assert sorted(path.name for path in (temp_config_dir / "hardware").glob("*.toml")) == [
        "1234_5678_usb_foo.toml"
    ]
    assert HardwareManager().get_hardware(first.hardware_id) == first


def test_hardware_manager_cleans_reserved_path_when_save_fails(
    temp_config_dir,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="Broken Save",
        evdev_devices=[],
        buttons=[],
    )

    def fail_dump(_data: object, _file: BinaryIO) -> None:
        raise RuntimeError("dump failed")

    monkeypatch.setattr(hardware_module.tomli_w, "dump", fail_dump)

    with pytest.raises(RuntimeError, match="dump failed"):
        manager.save_hardware(config)

    assert not (temp_config_dir / "hardware" / "1234_5678.toml").exists()


def test_hardware_manager_failed_overwrite_preserves_existing_file_and_state(
    temp_config_dir,
    sample_hardware_config: HardwareConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = HardwareManager()
    manager.save_hardware(sample_hardware_config)
    path = temp_config_dir / "hardware" / "1234_5678.toml"
    original_content = path.read_bytes()
    updated_config = HardwareConfig(
        vendor_id="1234",
        product_id="5678",
        name="Updated Mouse",
        evdev_devices=[],
        buttons=[],
    )

    def fail_dump(_data: object, config_file: BinaryIO) -> None:
        config_file.write(b'[hardware]\nname = "partial"\n')
        raise OSError("disk full")

    monkeypatch.setattr(hardware_module.tomli_w, "dump", fail_dump)

    with pytest.raises(OSError, match="disk full"):
        manager.save_hardware(updated_config)

    assert path.read_bytes() == original_content
    assert manager.get_hardware("1234:5678") == sample_hardware_config
    assert sorted(item.name for item in (temp_config_dir / "hardware").iterdir()) == [
        "1234_5678.toml"
    ]


def test_hardware_manager_rejects_mismatched_explicit_hardware_id(
    temp_config_dir,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (temp_config_dir / "hardware" / "bad_id.toml").write_text(
        """
[hardware]
name = "Bad Hardware"
vendor_id = "045e"
product_id = "02a1"
hardware_id = "1234:5678@2"

[hardware.evdev]
devices = []

[hardware.layout]
buttons = []
""".strip(),
        encoding="utf-8",
    )

    with caplog.at_level(logging.ERROR):
        manager = HardwareManager()

    assert manager.list_hardware() == []
    assert "hardware_id '1234:5678@2' does not match vendor/product '045e:02a1'" in caplog.text


def test_hardware_manager_save_keyboard_layout_appends_helper_comments(temp_config_dir) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="aaaa",
        product_id="bbbb",
        name="Compact Keyboard",
        evdev_devices=[EvdevDevice(path="/dev/input/event42", device_type=DeviceType.KEYBOARD)],
        buttons=[
            ButtonDefinition(id=f"key_{index}", label=f"Key {index}", evdev=f"key_{index}")
            for index in range(40)
        ],
    )

    manager.save_hardware(config)

    text = (temp_config_dir / "hardware" / "aaaa_bbbb.toml").read_text(encoding="utf-8")
    assert 'type = "keyboard"' in text
    assert "# Optional special keys" in text
    assert 'id = "key_volumeup"' in text


def test_hardware_manager_saves_gamepad_layout_type(temp_config_dir) -> None:
    manager = HardwareManager()
    config = HardwareConfig(
        vendor_id="9999",
        product_id="0001",
        name="Test Gamepad",
        evdev_devices=[EvdevDevice(path="/dev/input/event50", device_type=DeviceType.GAMEPAD)],
        buttons=[
            ButtonDefinition(
                id="btn_south",
                label="A",
                evdev="btn_south",
                evdev_code=304,
                source="joystick",
            ),
            ButtonDefinition(
                id="btn_east",
                label="B",
                evdev="btn_east",
                evdev_code=305,
                source="joystick",
            ),
        ],
    )

    manager.save_hardware(config)

    text = (temp_config_dir / "hardware" / "9999_0001.toml").read_text(encoding="utf-8")
    assert 'type = "gamepad"' in text
    assert "evdev_code = 304" in text
    assert HardwareManager().get_hardware("9999:0001") == config


@pytest.mark.parametrize("field", ["vendor_id", "product_id"])
@pytest.mark.parametrize("value", ["", "not-hex", "-1", "10000"])
def test_invalid_hardware_identifiers_are_not_cached(temp_config_dir, field, value):
    config_path = temp_config_dir / "hardware" / "invalid-id.toml"
    identifiers = {"vendor_id": "1234", "product_id": "5678", field: value}
    _write_minimal_hardware_config(config_path, name="Invalid", **identifiers)
    manager = HardwareManager()
    assert manager.list_hardware() == []
    with pytest.raises(ValueError, match=f"{field} must contain"):
        manager._load_config(config_path)


def test_connection_macros_are_only_stored_when_used(temp_config_dir) -> None:
    path = temp_config_dir / "hardware" / "1234_5678.toml"
    _write_minimal_hardware_config(path, name="Pad")
    manager = HardwareManager()
    config = manager.get_hardware("1234:5678")
    assert config is not None

    manager.save_hardware(config)
    saved = path.read_text(encoding="utf-8")
    assert "connect" not in saved

    config.connect_macro_name = "pad_on"
    config.disconnect_macro_name = "pad_off"
    config.disconnect_delay_s = 30
    config.disconnect_macro_at_start = False
    manager.save_hardware(config)

    assert HardwareManager().get_hardware("1234:5678") == config


@pytest.mark.parametrize(("value", "expected"), [("-5", 0), ("99999", 3600), ('"soon"', 10)])
def test_disconnect_delay_is_limited_to_its_range(temp_config_dir, value, expected) -> None:
    path = temp_config_dir / "hardware" / "1234_5678.toml"
    _write_minimal_hardware_config(path, name="Pad")
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "[hardware]", f"[hardware]\ndisconnect_delay_s = {value}", 1
        ),
        encoding="utf-8",
    )

    config = HardwareManager().get_hardware("1234:5678")

    assert config is not None
    assert config.disconnect_delay_s == expected
