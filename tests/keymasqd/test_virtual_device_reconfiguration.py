import asyncio
import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import evdev
import pytest

from keymasq.common.model.actions import MappingAction
from keymasq.common.model.analog import AnalogControlConfig, AnalogGamepadOutputConfig
from keymasq.common.model.core import ActionType, DeviceType, SuperkeyMode
from keymasq.common.virtual_device_templates import (
    LOGITECH_EXTREME_3D_TEMPLATE,
    XBOX_360_TEMPLATE,
    VirtualDeviceConfig,
    VirtualDeviceInstance,
    config_to_json,
    resolve_virtual_devices,
)
from keymasq.keymasqd.device_manager import DeviceManager
from keymasq.keymasqd.runtime import outputs
from keymasq.keymasqd.runtime.analog.gamepad import emit_gamepad_output
from keymasq.keymasqd.runtime.default_controller_route import DefaultControllerRoute
from keymasq.keymasqd.runtime.grabbed_device import grab
from keymasq.keymasqd.runtime.grabbed_device.event.pipeline import (
    build_action_execution_deps,
    process_event,
)
from keymasq.keymasqd.runtime.virtual_gamepads import GamepadOutputRouter
from keymasq.keymasqd.superkey_state import SuperkeyActionData, SuperkeyConfig
from tests.keymasqd.device_manager_support import (
    grabbed_event_processing_deps,
    make_grabbed_device,
)

E = evdev.ecodes
PRESS = (E.EV_KEY, E.BTN_SOUTH, 1)
RELEASE = (E.EV_KEY, E.BTN_SOUTH, 0)


def test_failed_replacement_preserves_all_existing_outputs(monkeypatch):
    original_config = VirtualDeviceConfig(
        devices=(
            VirtualDeviceInstance("flight", LOGITECH_EXTREME_3D_TEMPLATE.id),
            VirtualDeviceInstance("removed", LOGITECH_EXTREME_3D_TEMPLATE.id),
        )
    )
    specs = {item.output_id: item for item in resolve_virtual_devices(0, original_config)}
    old, removed, prepared = Mock(), Mock(), Mock()
    state = outputs.OutputRuntimeState(
        virtual_gamepad_count=0,
        virtual_gamepad_uinputs={"flight": old, "removed": removed},
        virtual_device_config=original_config,
        virtual_device_specs=dict(specs),
    )
    changed = VirtualDeviceConfig(
        devices=(
            replace(original_config.devices[0], name="Changed"),
            VirtualDeviceInstance("new", LOGITECH_EXTREME_3D_TEMPLATE.id),
        )
    )
    create = Mock(side_effect=[prepared, OSError("device creation failed")])
    monkeypatch.setattr(outputs, "create_virtual_device", create)
    manager: Any = SimpleNamespace(output_state=state)
    with pytest.raises(OSError, match="device creation failed"):
        outputs.replace_virtual_gamepads(
            manager,
            0,
            config=changed,
            evdev_mod=Mock(),
            log=logging.getLogger(__name__),
            uinput_writer=lambda device: device,
        )
    old.close.assert_not_called()
    removed.close.assert_not_called()
    prepared.close.assert_called_once_with()
    assert state.virtual_gamepad_uinputs == {"flight": old, "removed": removed}
    assert state.virtual_device_specs == specs
    assert state.virtual_device_config == original_config

    replacement, added = Mock(), Mock()
    create.side_effect = [replacement, added]
    retired = outputs.replace_virtual_gamepads(
        manager,
        0,
        config=changed,
        evdev_mod=Mock(),
        log=logging.getLogger(__name__),
        uinput_writer=lambda device: device,
    )
    assert retired == {"flight": old, "removed": removed}
    assert state.virtual_gamepad_uinputs == {"flight": replacement, "new": added}
    assert state.virtual_device_config == changed


def test_failed_axis_initialization_closes_new_device(monkeypatch):
    device = Mock()
    device.write.side_effect = OSError("initial write failed")
    monkeypatch.setattr(outputs, "_create_synthetic_uinput", Mock(return_value=device))
    spec = resolve_virtual_devices(1, VirtualDeviceConfig())[0]
    evdev_mod: Any = SimpleNamespace(ecodes=evdev.ecodes, AbsInfo=evdev.AbsInfo)
    with pytest.raises(OSError, match="initial write failed"):
        outputs.create_virtual_device(spec, evdev_mod, lambda output: output)
    device.close.assert_called_once_with()


def test_switching_an_output_off_and_on_leaves_other_outputs_connected(monkeypatch):
    kept, first, second = Mock(), Mock(), Mock()
    monkeypatch.setattr(
        outputs, "create_virtual_device", Mock(side_effect=[kept, first, second])
    )
    manager: Any = SimpleNamespace(output_state=outputs.OutputRuntimeState())

    def configure(enabled):
        retired = outputs.replace_virtual_gamepads(
            manager,
            0,
            config=VirtualDeviceConfig(
                devices=(
                    VirtualDeviceInstance("kept", LOGITECH_EXTREME_3D_TEMPLATE.id),
                    VirtualDeviceInstance(
                        "switched", LOGITECH_EXTREME_3D_TEMPLATE.id, enabled=enabled
                    ),
                )
            ),
            evdev_mod=Mock(),
            log=logging.getLogger(__name__),
            uinput_writer=lambda device: device,
        )
        return retired, manager.output_state.virtual_gamepad_uinputs

    assert configure(True) == ({}, {"kept": kept, "switched": first})
    assert configure(False) == ({"switched": first}, {"kept": kept})
    assert configure(True) == ({}, {"kept": kept, "switched": second})


def test_only_unconfigured_outputs_warn_about_dropped_output(caplog):
    state = outputs.OutputRuntimeState(
        virtual_device_config=VirtualDeviceConfig(
            devices=(
                VirtualDeviceInstance("off", LOGITECH_EXTREME_3D_TEMPLATE.id, enabled=False),
            )
        )
    )
    router = GamepadOutputRouter(logging.getLogger(__name__))
    with caplog.at_level(logging.WARNING):
        assert router.resolve(state, {}, "off") is None
        assert not caplog.records
        assert router.resolve(state, {}, "missing") is None
        assert "missing" in caplog.text


@pytest.mark.asyncio
async def test_overlapping_off_and_on_requests_end_with_the_output_present(monkeypatch):
    manager = DeviceManager()
    manager.output_state.initialized = True
    monkeypatch.setattr(outputs, "create_virtual_device", Mock(side_effect=lambda *_: Mock()))

    def request(enabled):
        config = VirtualDeviceConfig(
            devices=(
                VirtualDeviceInstance("pad", LOGITECH_EXTREME_3D_TEMPLATE.id, enabled=enabled),
            )
        )
        return manager.set_virtual_gamepads(0, config_to_json(config))

    await request(True)
    async with manager._op_lock:
        off = asyncio.create_task(request(False))
        on = asyncio.create_task(request(True))
        await asyncio.sleep(0)
    await asyncio.gather(off, on)

    assert set(manager.output_state.virtual_gamepad_uinputs) == {"pad"}


class ClosableOutput:
    def __init__(self, **_kwargs):
        self.writes = []
        self.closed = False
        self.used_after_close = False

    def write(self, *event):
        self.syn()
        self.writes.append(event)

    def syn(self):
        if self.closed:
            self.used_after_close = True
            raise ValueError("file descriptor cannot be a negative integer (-1)")

    def close(self):
        self.closed = True


@pytest.fixture
def live_manager(monkeypatch):
    monkeypatch.setattr(evdev, "UInput", ClosableOutput)
    manager = DeviceManager()
    manager.initialize_output_devices()
    return manager


def add_device(monkeypatch, manager, hardware_id, mapping, **kwargs):
    state = manager.output_state
    device = make_grabbed_device(
        monkeypatch,
        hardware_id=hardware_id,
        button_map={name: name for name in mapping},
        mapping=mapping,
        keyboard_uinput=state.keyboard_uinput,
        mouse_uinput=state.mouse_uinput,
        gamepad_uinput=state.gamepad_uinput,
        gamepad_output_resolver=lambda output_id, context: manager.resolve_gamepad_output(
            output_id, context=context
        ),
        running=True,
        **kwargs,
    )
    manager.grabbed_devices[hardware_id] = [device]
    return device


async def send(device, event_type, code, value):
    await process_event(
        device,
        evdev.InputEvent(0, 0, event_type, code, value),
        deps=grabbed_event_processing_deps(),
    )


def pad_config(name, template=XBOX_360_TEMPLATE):
    return config_to_json(
        VirtualDeviceConfig(devices=(VirtualDeviceInstance("pad", template.id, name),))
    )


def south(**kwargs):
    return MappingAction(action_type=ActionType.GAMEPAD, target="btn_south", **kwargs)


def superkey(**config):
    return MappingAction(
        action_type=ActionType.SUPERKEY,
        superkey_config=SuperkeyConfig(name="superkey", **config),
    )


def south_superkey(**kwargs):
    return superkey(mode=SuperkeyMode.OVERLOAD, overload_actions=[south(**kwargs)])


def errors(caplog):
    return [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.asyncio
async def test_grabbed_device_follows_recreated_default_gamepad(monkeypatch, live_manager, caplog):
    manager = live_manager
    device = add_device(monkeypatch, manager, "1234:5678", {"key_a": south()})
    for count in (0, 1):
        await manager.set_virtual_gamepads(count)
        device.release_tracked_outputs()
    pad = manager.output_state.gamepad_uinput
    pad.writes.clear()

    device.device = Mock(active_keys=Mock(return_value=[E.KEY_A]))
    grab.seed_startup_held_actions(device)

    assert pad.writes == [RELEASE]
    assert not errors(caplog)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action",
    [
        south(output_id="pad"),
        south(output_id="pad", tap_enabled=True, tap_hold_ms=20),
        south(output_id="pad", rapidfire_enabled=True),
        south_superkey(output_id="pad"),
    ],
    ids=["button", "tap", "rapidfire", "superkey"],
)
async def test_press_during_a_change_ends_with_the_old_gamepad(
    monkeypatch, live_manager, caplog, action
):
    manager = live_manager
    await manager.set_virtual_gamepads(1, pad_config("Old"))
    old = manager.output_state.virtual_gamepad_uinputs["pad"]
    device = add_device(monkeypatch, manager, "1234:5678", {"key_a": action})
    # Stopping the rapidfire key makes the change wait, which lets the press in.
    rapidfire = MappingAction(
        action_type=ActionType.KEYBOARD, target="key_f13", rapidfire_enabled=True
    )
    turbo = add_device(monkeypatch, manager, "9999:0001", {"key_t": rapidfire})
    await send(turbo, E.EV_KEY, E.KEY_T, 1)
    await asyncio.sleep(0)

    await asyncio.gather(
        manager.set_virtual_gamepads(1, pad_config("New")), send(device, E.EV_KEY, E.KEY_A, 1)
    )
    assert old.closed
    assert old.writes.count(PRESS) == 1
    assert RELEASE in old.writes[old.writes.index(PRESS) :]

    replacement = manager.output_state.virtual_gamepad_uinputs["pad"]
    await send(device, E.EV_KEY, E.KEY_A, 0)
    replacement.writes.clear()
    await send(device, E.EV_KEY, E.KEY_A, 1)
    await asyncio.sleep(0.001)
    assert replacement.writes == [PRESS]
    await send(device, E.EV_KEY, E.KEY_A, 0)
    await asyncio.sleep(0.03)
    assert replacement.writes[-1] == RELEASE
    assert not old.used_after_close
    assert not errors(caplog)


@pytest.mark.asyncio
async def test_gamepad_can_close_inside_a_routed_controller_report(monkeypatch, live_manager):
    manager = live_manager
    device = add_device(monkeypatch, manager, "1234:5678", {}, device_type=DeviceType.GAMEPAD)
    device.default_route = DefaultControllerRoute("virtual-gamepad-1", {E.ABS_X: (0, 255)})
    await send(device, E.EV_ABS, E.ABS_X, 255)

    await manager.set_virtual_gamepads(0)
    await send(device, E.EV_SYN, E.SYN_REPORT, 0)
    await manager.set_virtual_gamepads(1)

    await send(device, E.EV_KEY, E.BTN_SOUTH, 1)
    assert manager.output_state.gamepad_uinput.writes[-1] == PRESS


@pytest.mark.asyncio
async def test_running_tap_ends_before_its_gamepad_closes(monkeypatch, live_manager, caplog):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    tap = south(tap_enabled=True, tap_hold_ms=20)
    device = add_device(monkeypatch, manager, "1234:5678", {"key_a": tap})
    await send(device, E.EV_KEY, E.KEY_A, 1)
    await asyncio.sleep(0.005)
    assert old.writes[-1] == PRESS

    await manager.set_virtual_gamepads(0)
    await asyncio.sleep(0.03)

    assert old.closed
    assert [write for write in old.writes if write[0] == E.EV_KEY][-1] == RELEASE
    assert not old.used_after_close
    assert not errors(caplog)


@pytest.mark.asyncio
@pytest.mark.parametrize("repeated", [False, True])
async def test_rapidfire_superkey_ends_with_its_removed_gamepad(
    monkeypatch, live_manager, repeated
):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    rapidfire = SuperkeyActionData(
        action_type="gamepad", target="btn_south", rapidfire_enabled=True, rapidfire_hold_ms=30
    )
    mapping = {
        "key_a": superkey(hold_threshold_ms=1, hold_actions=[rapidfire]),
        "key_b": south_superkey(),
        "key_r": MappingAction(action_type=ActionType.REPEAT),
    }
    device = add_device(monkeypatch, manager, "1234:5678", mapping)
    await send(device, E.EV_KEY, E.KEY_A, 1)
    await asyncio.sleep(0.005)
    repeat = None
    if repeated:
        await send(device, E.EV_KEY, E.KEY_A, 0)
        old.writes.clear()
        repeat = asyncio.create_task(send(device, E.EV_KEY, E.KEY_R, 1))
        await asyncio.sleep(0.005)
    assert old.writes[-1] == PRESS

    for count in (0, 1):
        await manager.set_virtual_gamepads(count)
    pad = manager.output_state.gamepad_uinput
    await send(device, E.EV_KEY, E.KEY_B, 1)
    await asyncio.sleep(0.04)
    assert PRESS in pad.writes
    await send(device, E.EV_KEY, E.KEY_B, 0)
    if repeat is not None:
        await repeat

    assert pad.writes[-1] == RELEASE
    assert not old.used_after_close


@pytest.mark.asyncio
async def test_change_does_not_strand_input_that_is_starting_a_superkey(
    monkeypatch, live_manager
):
    manager = live_manager
    rapidfire = SuperkeyActionData(
        action_type="gamepad", target="btn_south", rapidfire_enabled=True
    )
    mapping = {"key_a": superkey(tap_actions=[rapidfire])}
    device = add_device(monkeypatch, manager, "1234:5678", mapping)
    await send(device, E.EV_KEY, E.KEY_A, 1)

    released = asyncio.create_task(send(device, E.EV_KEY, E.KEY_A, 0))
    change = asyncio.create_task(manager.set_virtual_gamepads(0))

    await asyncio.wait_for(asyncio.gather(released, change), timeout=1)


@pytest.mark.asyncio
async def test_failed_change_leaves_no_task_on_the_kept_gamepad(monkeypatch, live_manager):
    manager = live_manager
    pad = manager.output_state.gamepad_uinput
    mapping = {"key_a": south(tap_enabled=True, tap_hold_ms=20), "key_b": south()}
    device = add_device(monkeypatch, manager, "1234:5678", mapping)
    await send(device, E.EV_KEY, E.KEY_A, 1)
    await asyncio.sleep(0.005)
    assert pad.writes[-1] == PRESS

    monkeypatch.setattr(evdev, "UInput", Mock(side_effect=OSError("no uinput")))
    with pytest.raises(OSError, match="no uinput"):
        await manager.set_virtual_gamepads(2)
    await send(device, E.EV_KEY, E.KEY_B, 1)
    await asyncio.sleep(0.03)

    assert not pad.closed
    assert pad.writes[-1] == PRESS


@pytest.mark.asyncio
async def test_analog_position_is_not_reset_on_a_gamepad_with_another_template(
    monkeypatch, live_manager
):
    manager = live_manager
    await manager.set_virtual_gamepads(1, pad_config("Old", LOGITECH_EXTREME_3D_TEMPLATE))
    device = add_device(monkeypatch, manager, "1234:5678", {})
    device.analog_axis_output_codes = {
        ("left_stick", "x"): E.ABS_X,
        ("left_stick", "y"): E.ABS_Y,
    }
    device.state.analog_axis_values["stick"] = {"x": 1.0, "y": 0.0}
    emit_gamepad_output(
        device,
        "stick",
        "left_stick",
        AnalogControlConfig(
            name="Stick",
            gamepad_output=AnalogGamepadOutputConfig(enabled=True, output_id="pad"),
        ),
        deps=build_action_execution_deps(),
    )
    old = manager.output_state.virtual_gamepad_uinputs["pad"]
    assert (E.EV_ABS, E.ABS_X, 1023) in old.writes

    await manager.set_virtual_gamepads(1, pad_config("New"))

    assert (E.EV_ABS, E.ABS_X, 511) in old.writes[old.writes.index((E.EV_ABS, E.ABS_X, 1023)) :]
    replacement = manager.output_state.virtual_gamepad_uinputs["pad"]
    assert not [write for write in replacement.writes if write[2]]


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [False, True])
async def test_macro_hold_ends_with_its_gamepad(live_manager, cancelled):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    await manager.play_macro(
        macro_events=[
            {"type": kind, "code": code, "value": value, "device_type": "gamepad", "t_us": t_us}
            for t_us, value in ((0, 1), (40_000, 0))
            for kind, code in ((E.EV_KEY, E.BTN_SOUTH), (E.EV_ABS, E.ABS_X))
        ],
        macro_name="hold",
    )
    await asyncio.sleep(0.01)
    assert old.writes[-2:] == [PRESS, (E.EV_ABS, E.ABS_X, 1)]

    await manager.set_virtual_gamepads(0)
    await manager.set_virtual_gamepads(1)
    pad = manager.output_state.gamepad_uinput
    pad.writes.clear()
    if cancelled:
        await manager.cancel_macro_playback()
    else:
        await asyncio.gather(*manager.macro_state.tasks.values())

    assert pad.writes == []
