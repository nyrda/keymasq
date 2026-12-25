import asyncio
import errno
import os
import socket
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import evdev
import pytest
from evdev.uinput import UInputError

from keymasq.common.model.core import DeviceType
from keymasq.keymasqd.device_manager import DeviceManager
from keymasq.keymasqd.output_helpers import resolve_output_code
from keymasq.keymasqd.permission_hints import UINPUT_PERMISSION_HINT
from keymasq.keymasqd.runtime import adapters
from keymasq.keymasqd.runtime.grabbed_device import device as grabbed_device
from keymasq.keymasqd.runtime.grabbed_device import outputs, repeat
from keymasq.keymasqd.runtime.grabbed_device.device import GrabbedDevice
from keymasq.keymasqd.runtime.grabbed_device.event import pipeline
from keymasq.keymasqd.runtime.grabbed_device.types import InputAccessMode
from tests.keymasqd.device_manager_support import (
    FakeUInput,
    grabbed_event_processing_deps,
    make_grabbed_device,
)


async def _wait_for_uinput_events(
    uinput: evdev.UInput,
    expected: set[tuple[int, int, int]],
    *,
    timeout_s: float = 1.0,
) -> set[tuple[int, int, int]]:
    seen: set[tuple[int, int, int]] = set()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        try:
            seen.update(
                (int(event.type), int(event.code), int(event.value)) for event in uinput.read()
            )
        except BlockingIOError:
            pass
        if expected <= seen:
            return seen
        await asyncio.sleep(0.01)
    raise AssertionError(f"Timed out waiting for uinput events {sorted(expected - seen)}")


@pytest.mark.asyncio
@pytest.mark.parametrize("ids", [(0x9999, 0x6012), (0x2DC8, 0x310B)])
@pytest.mark.parametrize("access", [InputAccessMode.EXCLUSIVE, InputAccessMode.OBSERVE])
async def test_final_open_rejects_wrong_model_without_grabbing_or_starting_outputs(
    monkeypatch, ids, access
):
    physical = MagicMock()
    physical.info = SimpleNamespace(vendor=ids[0], product=ids[1])
    monkeypatch.setattr(grabbed_device, "_device_input", lambda _path: physical)
    device = GrabbedDevice(
        path="/dev/input/by-id/shared-controller",
        hardware_id="2dc8:6012@2",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=AsyncMock(),
        access_mode=access,
        device_type=DeviceType.MOTION if access is InputAccessMode.OBSERVE else DeviceType.GAMEPAD,
    )
    with pytest.raises(OSError) as error:
        await device.grab()
    assert error.value.errno == errno.ENODEV
    physical.close.assert_called_once()
    physical.grab.assert_not_called()
    assert device.device is None and device.uinput is None
    assert not device.running


@pytest.mark.asyncio
async def test_release_ungrabs_and_closes_after_optional_cleanup_failures(monkeypatch):
    """Same guarantee without uinput: a fake handle stands in for evdev."""
    from keymasq.keymasqd.runtime.grabbed_device.types import InputAccessMode

    grabbed = GrabbedDevice(
        path="/dev/input/event99",
        hardware_id="test:device",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=AsyncMock(),
    )
    handle = SimpleNamespace(ungrab=MagicMock(), close=MagicMock())
    grabbed.device = handle  # type: ignore[assignment]
    grabbed.access_mode = InputAccessMode.EXCLUSIVE
    monkeypatch.setattr(
        grabbed,
        "_stop_output_feedback_proxy",
        AsyncMock(side_effect=OSError("feedback proxy died")),
    )
    monkeypatch.setattr(
        grabbed, "reset_analog_controls", AsyncMock(side_effect=RuntimeError("analog"))
    )
    monkeypatch.setattr(grabbed, "reset_superkeys", AsyncMock(side_effect=OSError("keys")))
    await grabbed.release()  # must not raise
    handle.ungrab.assert_called_once()
    handle.close.assert_called_once()
    assert grabbed.device is None


@pytest.mark.skipif(not os.access("/dev/uinput", os.W_OK), reason="No uinput access")
class TestGrabbedDevice:
    @pytest.fixture
    def event_callback(self):
        return AsyncMock()

    @pytest.fixture
    def mapping_getter(self):
        return lambda: {}

    @pytest.mark.asyncio
    async def test_grab_device(self, virtual_mouse, event_callback, mapping_getter):
        device_path = virtual_mouse.device.path

        grabbed = GrabbedDevice(
            path=device_path,
            hardware_id="test:device",
            button_map={"btn_left": "btn_left"},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )

        await grabbed.grab()
        try:
            assert grabbed.device is not None
            assert grabbed.uinput is not None
            assert grabbed.running is True
        finally:
            await grabbed.release()

    @pytest.mark.asyncio
    async def test_release_closes_the_handle_when_optional_cleanup_fails(
        self, virtual_mouse, event_callback, mapping_getter, monkeypatch
    ):
        device_path = virtual_mouse.device.path
        grabbed = GrabbedDevice(
            path=device_path,
            hardware_id="test:device",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )
        await grabbed.grab()
        monkeypatch.setattr(
            grabbed,
            "_stop_output_feedback_proxy",
            AsyncMock(side_effect=OSError("feedback proxy died")),
        )
        monkeypatch.setattr(
            grabbed, "reset_analog_controls", AsyncMock(side_effect=RuntimeError("analog"))
        )
        await grabbed.release()  # must not raise
        assert grabbed.running is False
        assert grabbed.device is None
        assert grabbed.uinput is None

    @pytest.mark.asyncio
    async def test_release_device(self, virtual_mouse, event_callback, mapping_getter):
        device_path = virtual_mouse.device.path

        grabbed = GrabbedDevice(
            path=device_path,
            hardware_id="test:device",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )

        await grabbed.grab()
        await grabbed.release()

        assert grabbed.running is False

    @pytest.mark.asyncio
    async def test_event_callback_called(self, virtual_mouse, event_callback, mapping_getter):
        device_path = virtual_mouse.device.path

        grabbed = GrabbedDevice(
            path=device_path,
            hardware_id="test:device",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )

        await grabbed.grab()
        try:
            virtual_mouse.write(evdev.ecodes.EV_KEY, evdev.ecodes.BTN_LEFT, 1)
            virtual_mouse.syn()

            await asyncio.sleep(0.2)
        finally:
            await grabbed.release()

        assert event_callback.call_count >= 1

    @pytest.mark.asyncio
    async def test_passthrough_led_and_sound_feedback_reaches_source(
        self,
        virtual_feedback_keyboard,
        event_callback,
        mapping_getter,
    ) -> None:
        grabbed = GrabbedDevice(
            path=virtual_feedback_keyboard.device.path,
            hardware_id="test:feedback-keyboard",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )

        await grabbed.grab()
        try:
            assert grabbed.uinput is not None
            assert grabbed.output_feedback_proxy is not None
            passthrough_caps = grabbed.uinput.capabilities()
            assert evdev.ecodes.LED_CAPSL in passthrough_caps[evdev.ecodes.EV_LED]
            assert evdev.ecodes.SND_BELL in passthrough_caps[evdev.ecodes.EV_SND]

            grabbed.uinput.device.write(
                evdev.ecodes.EV_LED,
                evdev.ecodes.LED_CAPSL,
                1,
            )
            grabbed.uinput.device.write(
                evdev.ecodes.EV_SND,
                evdev.ecodes.SND_BELL,
                1,
            )
            await _wait_for_uinput_events(
                virtual_feedback_keyboard,
                {
                    (evdev.ecodes.EV_LED, evdev.ecodes.LED_CAPSL, 1),
                    (evdev.ecodes.EV_SND, evdev.ecodes.SND_BELL, 1),
                },
            )
        finally:
            await grabbed.release()

    @pytest.mark.asyncio
    async def test_synthetic_outputs_do_not_advertise_output_feedback(
        self,
        virtual_feedback_keyboard,
        event_callback,
        mapping_getter,
    ) -> None:
        grabbed = GrabbedDevice(
            path=virtual_feedback_keyboard.device.path,
            hardware_id="test:global-feedback-keyboard",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
        )
        manager = DeviceManager()

        await grabbed.grab()
        manager.grabbed_devices[grabbed.hardware_id] = [grabbed]
        manager.initialize_output_devices()
        try:
            keyboard = manager.output_state.keyboard_uinput
            mouse = manager.output_state.mouse_uinput
            gamepad = manager.output_state.gamepad_uinput
            assert keyboard is not None
            assert mouse is not None
            assert gamepad is not None

            for output in (keyboard, mouse, gamepad):
                assert evdev.ecodes.EV_FF not in output.capabilities()
            assert evdev.ecodes.EV_LED not in keyboard.capabilities()
            assert evdev.ecodes.EV_SND not in keyboard.capabilities()
        finally:
            manager.shutdown_output_devices()
            manager.grabbed_devices.clear()
            await grabbed.release()

    @pytest.mark.asyncio
    async def test_passthrough_force_feedback_capabilities_and_gain_reach_source(
        self,
        virtual_force_feedback_device,
        event_callback,
        mapping_getter,
    ) -> None:
        grabbed = GrabbedDevice(
            path=virtual_force_feedback_device.device.path,
            hardware_id="test:force-feedback",
            button_map={},
            mapping_getter=mapping_getter,
            event_callback=event_callback,
            device_type=DeviceType.OTHER,
            device_types=[DeviceType.OTHER.value],
        )

        await grabbed.grab()
        try:
            assert grabbed.uinput is not None
            assert grabbed.output_feedback_proxy is not None
            source_caps = virtual_force_feedback_device.capabilities()
            passthrough_caps = grabbed.uinput.capabilities()
            assert set(passthrough_caps[evdev.ecodes.EV_FF]) == set(source_caps[evdev.ecodes.EV_FF])
            assert grabbed.uinput.device.ff_effects_count == (
                virtual_force_feedback_device.device.ff_effects_count
            )

            grabbed.uinput.device.write(
                evdev.ecodes.EV_FF,
                evdev.ecodes.FF_GAIN,
                37,
            )
            await _wait_for_uinput_events(
                virtual_force_feedback_device,
                {(evdev.ecodes.EV_FF, evdev.ecodes.FF_GAIN, 37)},
            )
        finally:
            await grabbed.release()


@pytest.mark.asyncio
async def test_grab_failure_closes_opened_input_device(monkeypatch):
    fake_device = SimpleNamespace(
        name="fake input",
        info=SimpleNamespace(vendor=None, product=None, version=None, bustype=None),
        capabilities=MagicMock(
            return_value={
                evdev.ecodes.EV_SYN: [],
                evdev.ecodes.EV_KEY: [evdev.ecodes.BTN_LEFT],
            }
        ),
        close=MagicMock(),
        grab=MagicMock(),
    )
    passthrough_uinput = MagicMock()

    async def fail_wait(*args, **kwargs):
        raise RuntimeError("grab preflight failed")

    monkeypatch.setattr(grabbed_device, "_device_input", lambda path: fake_device)
    monkeypatch.setattr(grabbed_device.evdev, "UInput", lambda **kwargs: passthrough_uinput)
    monkeypatch.setattr(grabbed_device.grab, "wait_for_active_keys_to_clear", fail_wait)

    grabbed = GrabbedDevice(
        path="/dev/input/event-test",
        hardware_id="test:device",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="grab preflight failed"):
        await grabbed.grab()

    fake_device.close.assert_called_once_with()
    passthrough_uinput.close.assert_called_once_with()
    assert grabbed.device is None
    assert grabbed.uinput is None


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["create", "rollback", "release"])
async def test_mouse_events_continue_during_controller_uinput_io(monkeypatch, phase):
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    finish = threading.Event()
    stalled = []

    def slow_kernel_operation():
        loop.call_soon_threadsafe(started.set)
        if not finish.wait(2):
            stalled.append(True)

    output = MagicMock()
    if phase != "create":
        output.close.side_effect = slow_kernel_operation

    def create_output(**kwargs):
        if phase == "create":
            slow_kernel_operation()
        return output

    source = SimpleNamespace(
        name="controller",
        info=SimpleNamespace(vendor=0x2DC8, product=0x6012, version=None, bustype=None),
        capabilities=lambda: {evdev.ecodes.EV_KEY: [evdev.ecodes.BTN_SOUTH]},
        close=MagicMock(),
        grab=MagicMock(),
        ungrab=MagicMock(),
    )
    monkeypatch.setattr(grabbed_device, "_device_input", lambda path: source)
    monkeypatch.setattr(grabbed_device.evdev, "UInput", create_output)
    preflight = AsyncMock()
    if phase == "rollback":
        preflight.side_effect = PermissionError("controller unavailable")
    monkeypatch.setattr(grabbed_device.grab, "wait_for_active_keys_to_clear", preflight)

    async def idle_event_loop(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "event_loop", idle_event_loop)
    controller = make_grabbed_device(monkeypatch, hardware_id="2dc8:6012")
    mouse_output = FakeUInput()
    mouse = make_grabbed_device(
        monkeypatch,
        hardware_id="test:mouse",
        device_type=DeviceType.MOUSE,
        passthrough_uinput=mouse_output,
        running=True,
    )
    if phase == "release":
        await controller.grab()
    operation = asyncio.create_task(
        controller.release() if phase == "release" else controller.grab()
    )
    try:
        await asyncio.wait_for(started.wait(), 3)
        await pipeline.process_event(
            mouse,
            evdev.InputEvent(0, 0, evdev.ecodes.EV_REL, evdev.ecodes.REL_X, 7),
            deps=grabbed_event_processing_deps(),
        )
        assert mouse_output.writes == [(evdev.ecodes.EV_REL, evdev.ecodes.REL_X, 7)]
        assert not stalled, "controller I/O blocked mouse processing"
        assert not operation.done()
    finally:
        finish.set()
        if phase == "rollback":
            with pytest.raises(PermissionError, match="controller unavailable"):
                await operation
        else:
            await operation
        await controller.release()


class _SharedKeyboard:
    """A keyboard another process reads too, with the kernel's grab semantics."""

    name = "keyboard"
    info = SimpleNamespace(vendor=0x1234, product=0x5678, version=None, bustype=None)

    def __init__(self) -> None:
        self.down: set[int] = set()
        self.other_reader_down: set[int] = set()
        self.grabbed = False
        self.press_after_idle_query: int | None = None
        self._rx, self._tx = socket.socketpair()
        self._rx.setblocking(False)

    def key(self, code: int, value: int) -> None:
        readers = [self.down] if self.grabbed else [self.down, self.other_reader_down]
        for held in readers:
            (held.add if value else held.discard)(code)
        self._tx.send(b"x")

    def capabilities(self) -> dict[int, list[int]]:
        return {evdev.ecodes.EV_KEY: [evdev.ecodes.KEY_E]}

    def fileno(self) -> int:
        return self._rx.fileno()

    def read_one(self) -> None:
        self._rx.recv(4096)

    def active_keys(self) -> list[int]:
        active = sorted(self.down)
        if not active and self.press_after_idle_query is not None:
            code, self.press_after_idle_query = self.press_after_idle_query, None
            self.key(code, 1)
        return active

    def grab(self) -> None:
        self.grabbed = True

    def ungrab(self) -> None:
        self.grabbed = False

    def close(self) -> None:
        self._rx.close()
        self._tx.close()


@pytest.mark.asyncio
async def test_key_pressed_just_before_the_grab_is_not_left_down_for_other_readers(monkeypatch):
    keyboard = _SharedKeyboard()
    keyboard.key(evdev.ecodes.KEY_E, 1)
    keyboard.press_after_idle_query = evdev.ecodes.KEY_E
    monkeypatch.setattr(grabbed_device, "_device_input", lambda _path: keyboard)
    monkeypatch.setattr(grabbed_device.evdev, "UInput", FakeUInput)

    async def idle_event_loop(*_args, **_kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "event_loop", idle_event_loop)
    statuses: list[tuple[str, bool, bool]] = []

    async def record_status(_command, data):
        statuses.append((data["state"], keyboard.grabbed, device.running))

    device = make_grabbed_device(
        monkeypatch, device_type=DeviceType.KEYBOARD, broadcast_callback=record_status
    )

    grabbing = asyncio.create_task(device.grab())
    try:
        for _ in range(2):
            await asyncio.wait({grabbing}, timeout=0.1)
            assert keyboard.other_reader_down == {evdev.ecodes.KEY_E}
            keyboard.key(evdev.ecodes.KEY_E, 0)
        await asyncio.wait_for(grabbing, 3)

        assert keyboard.other_reader_down == set()
        assert keyboard.grabbed
        assert statuses == [("waiting", False, False), ("ready", True, True)]
    finally:
        grabbing.cancel()
        await device.release()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancellations", [1, 2, 3])
async def test_cancelled_passthrough_creation_closes_worker_result(monkeypatch, cancellations):
    started = asyncio.Event()
    finish = threading.Event()
    loop = asyncio.get_running_loop()
    output = MagicMock()

    def create():
        loop.call_soon_threadsafe(started.set)
        assert finish.wait(2)
        return output

    task = asyncio.create_task(grabbed_device._create_passthrough_uinput(create))
    try:
        await asyncio.wait_for(started.wait(), 1)
        for _ in range(cancellations):
            task.cancel()
            await asyncio.sleep(0)
    finally:
        finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    output.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_grab_failure_closes_input_device_when_passthrough_creation_fails(
    monkeypatch,
):
    fake_device = SimpleNamespace(
        name="fake input",
        info=SimpleNamespace(vendor=None, product=None, version=None, bustype=None),
        capabilities=MagicMock(
            return_value={
                evdev.ecodes.EV_SYN: [],
                evdev.ecodes.EV_KEY: [evdev.ecodes.BTN_LEFT],
            }
        ),
        close=MagicMock(),
        grab=MagicMock(),
    )
    wait_for_active_keys_to_clear = AsyncMock()

    def fail_uinput_creation(**kwargs):
        raise RuntimeError("passthrough creation failed")

    monkeypatch.setattr(grabbed_device, "_device_input", lambda path: fake_device)
    monkeypatch.setattr(grabbed_device.evdev, "UInput", fail_uinput_creation)
    monkeypatch.setattr(
        grabbed_device.grab,
        "wait_for_active_keys_to_clear",
        wait_for_active_keys_to_clear,
    )

    grabbed = GrabbedDevice(
        path="/dev/input/event-test",
        hardware_id="test:device",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=AsyncMock(),
    )

    with pytest.raises(RuntimeError, match="passthrough creation failed"):
        await grabbed.grab()

    fake_device.close.assert_called_once_with()
    fake_device.grab.assert_not_called()
    wait_for_active_keys_to_clear.assert_not_awaited()
    assert grabbed.device is None
    assert grabbed.uinput is None


@pytest.mark.asyncio
async def test_grab_uinput_error_mentions_uinput_when_passthrough_creation_fails(
    monkeypatch,
):
    fake_device = SimpleNamespace(
        name="fake input",
        info=SimpleNamespace(vendor=None, product=None, version=None, bustype=None),
        capabilities=MagicMock(
            return_value={
                evdev.ecodes.EV_SYN: [],
                evdev.ecodes.EV_KEY: [evdev.ecodes.BTN_LEFT],
            }
        ),
        close=MagicMock(),
        grab=MagicMock(),
    )

    def fail_uinput_creation(**kwargs):
        raise UInputError('"/dev/uinput" cannot be opened for writing')

    monkeypatch.setattr(grabbed_device, "_device_input", lambda path: fake_device)
    monkeypatch.setattr(grabbed_device.evdev, "UInput", fail_uinput_creation)

    grabbed = GrabbedDevice(
        path="/dev/input/event-test",
        hardware_id="test:device",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=AsyncMock(),
    )

    with pytest.raises(PermissionError) as excinfo:
        await grabbed.grab()

    message = str(excinfo.value)
    assert "passthrough uinput device" in message
    assert UINPUT_PERMISSION_HINT in message
    fake_device.close.assert_called_once_with()
    fake_device.grab.assert_not_called()
    assert grabbed.device is None
    assert grabbed.uinput is None


class TestActionExecution:
    def test_resolve_code_btn_left(self):
        code = resolve_output_code("btn_left")
        assert code == evdev.ecodes.BTN_LEFT

    def test_resolve_code_key_a(self):
        code = resolve_output_code("key_a")
        assert code == evdev.ecodes.KEY_A

    def test_resolve_code_unknown(self):
        code = resolve_output_code("unknown_key_xyz")
        assert code is None

    @pytest.mark.asyncio
    async def test_tap_key(self):
        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
        )

        grabbed.uinput = MagicMock()
        grabbed.uinput.write = MagicMock()
        grabbed.uinput.syn = MagicMock()
        grabbed.keyboard_uinput = grabbed.uinput

        await repeat.tap_key(
            grabbed,
            evdev.ecodes.KEY_A,
            hold_ms=1,
            event_name="test_key",
            uinput_dev=grabbed.uinput,
            asyncio_mod=adapters.ASYNCIO_RUNTIME,
        )

        assert grabbed.uinput.write.call_count == 2
        assert grabbed.uinput.syn.call_count == 2

    @pytest.mark.asyncio
    async def test_tap_key_output_failure_propagates_and_cleans_state(self):
        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
        )
        grabbed.uinput = MagicMock()
        grabbed.uinput.write.side_effect = RuntimeError("write failed")
        grabbed.keyboard_uinput = grabbed.uinput
        grabbed.state.tap_active["test_key"] = True
        started = asyncio.Event()

        with pytest.raises(RuntimeError, match="write failed"):
            await repeat.tap_key(
                grabbed,
                evdev.ecodes.KEY_A,
                hold_ms=1,
                event_name="test_key",
                uinput_dev=grabbed.uinput,
                asyncio_mod=adapters.ASYNCIO_RUNTIME,
                started=started,
            )

        assert "test_key" not in grabbed.state.tap_active
        assert started.is_set()

    @pytest.mark.asyncio
    async def test_rapidfire_key_output_failure_propagates_and_cleans_state(self):
        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
        )
        grabbed.uinput = MagicMock()
        grabbed.uinput.write.side_effect = RuntimeError("write failed")
        grabbed.keyboard_uinput = grabbed.uinput
        grabbed.running = True
        event_name = "test_key"
        grabbed.state.rapidfire_active[event_name] = True
        grabbed.state.rapidfire_tasks[event_name] = asyncio.current_task()
        grabbed.state.rapidfire_outputs[event_name] = repeat.RapidfireOutputState(
            kind="key",
            code=evdev.ecodes.KEY_A,
            uinput=grabbed.uinput,
        )
        started = asyncio.Event()

        with pytest.raises(RuntimeError, match="write failed"):
            await repeat.rapidfire_key(
                grabbed,
                evdev.ecodes.KEY_A,
                hold_ms=1,
                wait_ms=1,
                event_name=event_name,
                uinput_dev=grabbed.uinput,
                asyncio_mod=adapters.ASYNCIO_RUNTIME,
                started=started,
            )

        assert event_name not in grabbed.state.rapidfire_active
        assert event_name not in grabbed.state.rapidfire_tasks
        assert event_name not in grabbed.state.rapidfire_outputs
        assert started.is_set()


def test_release_all_keys_resets_abs_only_dynamic_gamepad_output():
    pad2_uinput = MagicMock()
    resolver = MagicMock(return_value=SimpleNamespace(uinput=pad2_uinput))

    grabbed = GrabbedDevice(
        path="/dev/input/event0",
        hardware_id="test",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=lambda *args: None,
        gamepad_output_resolver=resolver,
    )
    grabbed.state.held_output_abs["gamepad:pad2"] = {evdev.ecodes.ABS_X}

    outputs.release_all_keys(
        grabbed,
        evdev_mod=evdev,
        uinput_writer=lambda device: device,
    )

    resolver.assert_called_once_with("pad2", "release tracked gamepad:pad2")
    pad2_uinput.write.assert_called_once_with(
        evdev.ecodes.EV_ABS,
        evdev.ecodes.ABS_X,
        0,
    )
    pad2_uinput.syn.assert_called_once_with()
    assert grabbed.state.held_output_abs["gamepad:pad2"] == set()


class TestPassthrough:
    def test_relative_mouse_movement_is_suppressed_when_filter_active(self):
        passthrough = MagicMock()

        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
            suppress_rel_getter=lambda: True,
        )
        grabbed.uinput = passthrough

        event = evdev.InputEvent(
            10,
            100,
            evdev.ecodes.EV_REL,
            evdev.ecodes.REL_X,
            10,
        )

        outputs.passthrough(grabbed, event, evdev_mod=evdev, uinput_writer=lambda device: device)
        passthrough.write.assert_not_called()

    def test_relative_mouse_movement_is_not_suppressed_without_filter(self):
        passthrough = MagicMock()

        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
            suppress_rel_getter=lambda: False,
        )
        grabbed.uinput = passthrough

        event = evdev.InputEvent(
            10,
            101,
            evdev.ecodes.EV_REL,
            evdev.ecodes.REL_X,
            12,
        )

        outputs.passthrough(grabbed, event, evdev_mod=evdev, uinput_writer=lambda device: device)
        passthrough.write.assert_called_once_with(evdev.ecodes.EV_REL, evdev.ecodes.REL_X, 12)

    def test_keyboard_block_withholds_new_key_presses_until_their_release(self):
        passthrough = MagicMock()
        blocked = False
        grabbed = GrabbedDevice(
            path="/dev/input/event0",
            hardware_id="test",
            button_map={},
            mapping_getter=lambda: {},
            event_callback=lambda *args: None,
            keyboard_block_getter=lambda: blocked,
        )
        grabbed.uinput = passthrough

        def send(code: int, value: int) -> None:
            event = evdev.InputEvent(10, 100, evdev.ecodes.EV_KEY, code, value)
            outputs.passthrough(
                grabbed, event, evdev_mod=evdev, uinput_writer=lambda device: device
            )

        send(evdev.ecodes.KEY_A, 1)
        blocked = True
        send(evdev.ecodes.KEY_A, 0)
        send(evdev.ecodes.KEY_B, 1)
        send(evdev.ecodes.BTN_LEFT, 1)
        send(evdev.ecodes.BTN_LEFT, 0)
        blocked = False
        send(evdev.ecodes.KEY_B, 2)
        send(evdev.ecodes.KEY_B, 0)
        send(evdev.ecodes.KEY_B, 1)

        assert [call.args for call in passthrough.write.call_args_list] == [
            (evdev.ecodes.EV_KEY, evdev.ecodes.KEY_A, 1),
            (evdev.ecodes.EV_KEY, evdev.ecodes.KEY_A, 0),
            (evdev.ecodes.EV_KEY, evdev.ecodes.BTN_LEFT, 1),
            (evdev.ecodes.EV_KEY, evdev.ecodes.BTN_LEFT, 0),
            (evdev.ecodes.EV_KEY, evdev.ecodes.KEY_B, 1),
        ]


@pytest.mark.parametrize("code", [evdev.ecodes.KEY_A, evdev.ecodes.KEY_KBD_LAYOUT_NEXT])
def test_keyboard_block_drops_one_release_per_withheld_press(code: int):
    keyboard = MagicMock()
    blocked = True
    grabbed = GrabbedDevice(
        path="/dev/input/event0",
        hardware_id="test",
        button_map={},
        mapping_getter=lambda: {},
        event_callback=lambda *args: None,
        keyboard_uinput=keyboard,
        keyboard_block_getter=lambda: blocked,
    )

    def write(value: int) -> None:
        outputs.write_key(
            grabbed,
            keyboard,
            code,
            value,
            evdev_mod=evdev,
            uinput_writer=lambda device: device,
        )

    write(1)
    write(1)
    write(0)
    blocked = False
    write(2)
    write(0)
    write(1)

    assert [call.args for call in keyboard.write.call_args_list] == [(evdev.ecodes.EV_KEY, code, 1)]
