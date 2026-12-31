import asyncio
import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import evdev
import pytest

from keymasq.common.model.actions import MappingAction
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
from keymasq.keymasqd.runtime.default_controller_route import DefaultControllerRoute
from keymasq.keymasqd.runtime.grabbed_device import grab
from keymasq.keymasqd.runtime.grabbed_device.event.pipeline import process_event
from keymasq.keymasqd.runtime.virtual_gamepads import GamepadOutputRouter
from keymasq.keymasqd.superkey_state import SuperkeyConfig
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
        outputs.configure_virtual_gamepads(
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
    outputs.configure_virtual_gamepads(
        manager,
        0,
        config=changed,
        evdev_mod=Mock(),
        log=logging.getLogger(__name__),
        uinput_writer=lambda device: device,
    )
    old.close.assert_called_once_with()
    removed.close.assert_called_once_with()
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
        outputs.configure_virtual_gamepads(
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
        return manager.output_state.virtual_gamepad_uinputs

    assert configure(True) == {"kept": kept, "switched": first}
    assert configure(False) == {"kept": kept}
    first.close.assert_called_once_with()
    assert configure(True) == {"kept": kept, "switched": second}
    kept.close.assert_not_called()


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

    def write(self, *event):
        self.syn()
        self.writes.append(event)

    def syn(self):
        if self.closed:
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


def pad_config(name):
    return config_to_json(
        VirtualDeviceConfig(devices=(VirtualDeviceInstance("pad", XBOX_360_TEMPLATE.id, name),))
    )


def south(**kwargs):
    return MappingAction(action_type=ActionType.GAMEPAD, target="btn_south", **kwargs)


def south_superkey(name):
    return MappingAction(
        action_type=ActionType.SUPERKEY,
        superkey_config=SuperkeyConfig(
            name=name,
            mode=SuperkeyMode.OVERLOAD,
            overload_actions=[south(output_id="pad")],
        ),
    )


async def input_during(monkeypatch, manager, reconfigure, handle_input):
    """Handle input while the reconfiguration waits for a rapidfire key to stop."""
    rapidfire = MappingAction(
        action_type=ActionType.KEYBOARD, target="key_f13", rapidfire_enabled=True
    )
    turbo = add_device(monkeypatch, manager, "9999:0001", {"key_t": rapidfire})
    await send(turbo, E.EV_KEY, E.KEY_T, 1)
    await asyncio.sleep(0)
    await asyncio.gather(reconfigure, handle_input)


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
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.asyncio
async def test_press_on_replaced_gamepad_does_not_count_as_held_on_the_new_one(
    monkeypatch, live_manager
):
    manager = live_manager
    await manager.set_virtual_gamepads(1, pad_config("Old"))
    old = manager.output_state.virtual_gamepad_uinputs["pad"]
    mapping = {"key_a": south_superkey("first"), "key_b": south_superkey("second")}
    device = add_device(monkeypatch, manager, "1234:5678", mapping)

    await input_during(
        monkeypatch,
        manager,
        manager.set_virtual_gamepads(1, pad_config("New")),
        send(device, E.EV_KEY, E.KEY_A, 1),
    )
    assert old.closed
    assert old.writes[-1] == PRESS
    replacement = manager.output_state.virtual_gamepad_uinputs["pad"]
    replacement.writes.clear()

    await send(device, E.EV_KEY, E.KEY_B, 1)

    assert replacement.writes == [PRESS]


@pytest.mark.asyncio
async def test_gamepad_can_close_inside_a_routed_controller_report(monkeypatch, live_manager):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    device = add_device(monkeypatch, manager, "1234:5678", {}, device_type=DeviceType.GAMEPAD)
    device.default_route = DefaultControllerRoute("virtual-gamepad-1", {E.ABS_X: (0, 255)})

    await input_during(
        monkeypatch,
        manager,
        manager.set_virtual_gamepads(0),
        send(device, E.EV_ABS, E.ABS_X, 255),
    )
    assert old.closed
    assert old.writes[-1] == (E.EV_ABS, E.ABS_X, 32767)
    await send(device, E.EV_SYN, E.SYN_REPORT, 0)
    device.release_tracked_outputs()

    await manager.set_virtual_gamepads(1)
    pad = manager.output_state.gamepad_uinput
    await send(device, E.EV_KEY, E.BTN_SOUTH, 1)
    assert pad.writes[-1] == PRESS


@pytest.mark.asyncio
@pytest.mark.parametrize("during_reset", [False, True])
async def test_running_tap_ends_before_its_gamepad_closes(
    monkeypatch, live_manager, caplog, during_reset
):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    tap = south(tap_enabled=True, tap_hold_ms=20)
    device = add_device(monkeypatch, manager, "1234:5678", {"key_a": tap})
    pressed = send(device, E.EV_KEY, E.KEY_A, 1)

    if during_reset:
        await input_during(monkeypatch, manager, manager.set_virtual_gamepads(0), pressed)
    else:
        await pressed
        await asyncio.sleep(0)
        await manager.set_virtual_gamepads(0)

    assert old.closed
    await asyncio.sleep(0.05)
    assert PRESS in old.writes
    assert [write for write in old.writes if write[0] == E.EV_KEY][-1] == RELEASE
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.asyncio
async def test_macro_hold_ends_with_its_gamepad(live_manager):
    manager = live_manager
    old = manager.output_state.gamepad_uinput
    await manager.play_macro(
        macro_events=[
            {"type": kind, "code": code, "value": value, "device_type": "gamepad", "t_us": t_us}
            for t_us, value in ((0, 1), (60_000_000, 0))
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
    await manager.cancel_macro_playback()

    assert pad.writes == []
