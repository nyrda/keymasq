import asyncio
import errno
import logging
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from types import SimpleNamespace
from typing import NotRequired, TypedDict, cast

import evdev

from keymasq.common.coercion import coerce_float
from keymasq.common.combos import normalize_combo_evdev
from keymasq.common.devices import (
    get_interface_id,
    input_classes_include_gamepad,
    normalize_evdev_binding_value,
    resolve_evdev_code,
    resolve_evdev_event_type,
    resolve_stable_path,
)
from keymasq.common.model.actions import MappingAction
from keymasq.common.model.core import ActionType, DeviceType
from keymasq.common.virtual_devices import keymasq_output_phys
from keymasq.keymasqd.evdev_clock import set_evdev_clock_monotonic
from keymasq.keymasqd.input_sources.discovery import SOURCE_PREFIX
from keymasq.keymasqd.input_sources.evdev_adapter import NativeInputDevice
from keymasq.keymasqd.output_helpers import resolve_output_code
from keymasq.keymasqd.recording import RecordingManager
from keymasq.keymasqd.runtime import adapters, device_path_resolver, force_feedback, source_hiding
from keymasq.keymasqd.runtime.action.sequences import SequenceSource
from keymasq.keymasqd.runtime.adapters import identity_uinput_writer
from keymasq.keymasqd.runtime.analog.binding_state import preserved_analog_state_keys
from keymasq.keymasqd.runtime.analog.reset import reset_analog_controls
from keymasq.keymasqd.runtime.analog.source_fuzz import update_touchpad_fuzz
from keymasq.keymasqd.runtime.analog.thresholds import is_threshold_sequence_key
from keymasq.keymasqd.runtime.default_controller_route import (
    DefaultControllerRoute,
    source_axis_ranges,
)
from keymasq.keymasqd.runtime.feedback_device import EvdevFeedbackDevice, EvdevFeedbackSource
from keymasq.keymasqd.runtime.grabbed_device import grab, outputs
from keymasq.keymasqd.runtime.grabbed_device.event import pipeline
from keymasq.keymasqd.runtime.grabbed_device.event.classification import find_action_for_code
from keymasq.keymasqd.runtime.grabbed_device.event.rollover import (
    recall_rollover_member,
    restore_rollover_member,
)
from keymasq.keymasqd.runtime.grabbed_device.types import (
    BroadcastCallback,
    CursorPositionSetter,
    DeviceEventCallback,
    DeviceInspectorActiveGetter,
    DeviceInspectorEventCallback,
    DeviceInspectorSuppressedIdsGetter,
    DeviceInspectorSuppressionDisabler,
    DeviceInspectorSuppressionGetter,
    EmergencyResetter,
    GrabbedDeviceState,
    InputAccessMode,
    MacroPlayer,
    ManagedInputDevice,
    MappingGetter,
    NaturalMouseMover,
    RolloverGetter,
    RuntimeDisconnectCallback,
)
from keymasq.keymasqd.runtime.input_capture import InputCaptureStream
from keymasq.keymasqd.runtime.motion_controls import initialize_motion_state
from keymasq.keymasqd.runtime.outputs import (
    create_uinput_with_permission_hint,
    uinput_identity,
    uinput_supports_max_effects,
)
from keymasq.keymasqd.runtime.pointer_movement import (
    POINTER_STATE_KEYS,
    release_pointer_movement,
    same_pointer_movement,
)
from keymasq.keymasqd.runtime.repeat import RepeatRuntimeState

log = logging.getLogger("keymasqd.devices")
ACTIVE_KEY_IDLE_LOG_INTERVAL_S = 1.0
ACTIVE_KEY_IDLE_MAX_WAIT_S = 300.0
COMBO_HELD_REARM_MODIFIERS = frozenset({"shift", "ctrl", "alt", "meta"})
DEFAULT_UINPUT_VERSION = 0x0001
DEFAULT_UINPUT_BUSTYPE = 0x0003


class _PassthroughUInputKwargs(TypedDict):
    events: dict[int, Sequence[int]]
    name: str
    phys: str
    vendor: NotRequired[int]
    product: NotRequired[int]
    version: NotRequired[int]
    bustype: NotRequired[int]
    input_props: NotRequired[Sequence[int]]
    max_effects: NotRequired[int]


def _device_input(path: str) -> ManagedInputDevice:
    if path.startswith(SOURCE_PREFIX):
        return cast(ManagedInputDevice, cast(object, NativeInputDevice(path)))
    device = cast(object, evdev.InputDevice(path))
    set_evdev_clock_monotonic(device, device_path=path, logger=log)
    return cast(ManagedInputDevice, device)


def _is_gamepad_passthrough(device_type: DeviceType, device_types: Sequence[str]) -> bool:
    return input_classes_include_gamepad(device_types, device_type)


def _passthrough_name(
    device: ManagedInputDevice,
    hardware_id: str,
    interface_id: str,
    *,
    is_gamepad: bool,
) -> str:
    if not is_gamepad:
        return f"keymasq-{hardware_id}"

    source_name = str(getattr(device, "name", "") or "").strip()
    if source_name:
        return source_name

    suffix = str(interface_id or "").strip() or str(hardware_id or "").strip()
    if suffix:
        return f"Keymasq Gamepad Passthrough ({suffix})"
    return "Keymasq Gamepad Passthrough"


def _passthrough_phys(hardware_id: str, interface_id: str) -> str:
    parts = [part for part in (hardware_id.strip(), interface_id.strip()) if part]
    return keymasq_output_phys("/".join(["passthrough", *parts]))


def _int_u16(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 0)
        except ValueError:
            return None
    else:
        return None
    if 0 <= parsed <= 0xFFFF:
        return parsed
    return None


def _hardware_id_vendor_product(hardware_id: str) -> tuple[int | None, int | None]:
    parts = str(hardware_id or "").split(":", 1)
    if len(parts) != 2:
        return None, None
    try:
        vendor = int(parts[0], 16)
        product = int(parts[1].split("@", 1)[0], 16)
    except ValueError:
        return None, None
    return _int_u16(vendor), _int_u16(product)


def _passthrough_input_id(
    device: ManagedInputDevice,
    hardware_id: str,
) -> tuple[int | None, int | None, int, int]:
    info = getattr(device, "info", None)
    vendor = _int_u16(getattr(info, "vendor", None))
    product = _int_u16(getattr(info, "product", None))
    if vendor is None or product is None:
        vendor, product = _hardware_id_vendor_product(hardware_id)

    version = _int_u16(getattr(info, "version", None))
    bustype = _int_u16(getattr(info, "bustype", None))
    return (
        vendor,
        product,
        DEFAULT_UINPUT_VERSION if version is None else version,
        DEFAULT_UINPUT_BUSTYPE if bustype is None else bustype,
    )


def _passthrough_input_props(device: ManagedInputDevice) -> Sequence[int] | None:
    try:
        converted: list[int] = []
        for value in device.input_props():
            parsed = _int_u16(value)
            if parsed is None:
                return None
            converted.append(parsed)
        return converted
    except OSError as exc:
        log.debug("Failed to read passthrough input props: %s", exc)
        return None
    except Exception:
        log.exception("Unexpected failure reading passthrough input props")
        return None


def _copy_passthrough_capabilities(
    device: ManagedInputDevice,
) -> tuple[dict[int, Sequence[object]], int]:
    caps: dict[int, Sequence[object]] = {
        int(event_type): list(codes) for event_type, codes in device.capabilities().items()
    }
    caps.pop(evdev.ecodes.EV_SYN, None)
    ff_max_effects = force_feedback.passthrough_ff_max_effects(caps, device)
    if ff_max_effects <= 0:
        force_feedback.disable_force_feedback(caps)
    return caps, ff_max_effects


def _passthrough_uinput_kwargs(
    *,
    caps: dict[int, Sequence[object]],
    passthrough_name: str,
    passthrough_phys: str,
    passthrough_vendor: int | None,
    passthrough_product: int | None,
    passthrough_version: int | None,
    passthrough_bustype: int | None,
    passthrough_input_props: Sequence[int] | None,
    ff_max_effects: int,
    supports_max_effects: bool,
) -> _PassthroughUInputKwargs:
    events = {int(event_type): list(codes) for event_type, codes in caps.items()}
    kwargs: _PassthroughUInputKwargs = {
        "events": cast(dict[int, Sequence[int]], events),
        "name": passthrough_name,
        "phys": passthrough_phys,
    }
    if passthrough_vendor is not None and passthrough_product is not None:
        kwargs["vendor"] = passthrough_vendor
        kwargs["product"] = passthrough_product
    if passthrough_version is not None and passthrough_bustype is not None:
        kwargs["version"] = passthrough_version
        kwargs["bustype"] = passthrough_bustype
    if passthrough_input_props is not None:
        kwargs["input_props"] = passthrough_input_props
    if supports_max_effects:
        kwargs["max_effects"] = ff_max_effects
    return kwargs


async def _create_passthrough_uinput(create: Callable[[], evdev.UInput]) -> evdev.UInput:
    # UI_DEV_CREATE and discovery of the resulting event node can wait on the
    # kernel. Keep other grabbed devices running during creation and rollback.
    task = asyncio.create_task(asyncio.to_thread(create))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Cancelling to_thread cannot stop creation. Retain ownership until the
        # worker finishes so an interrupted profile switch cannot leak a device.
        async def settle() -> None:
            try:
                uinput = await task
            except Exception:  # noqa: BLE001 - preserve cancellation if creation failed.
                log.debug("Passthrough creation failed after cancellation", exc_info=True)
            else:
                await asyncio.to_thread(_close_passthrough_uinput, uinput, context="cancelled grab")

        cleanup = asyncio.create_task(settle())
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                # Profile cancellation may be followed by shutdown cancellation.
                # Neither may cancel the worker or discard its eventual result.
                continue
        cleanup.result()
        raise


def _close_passthrough_uinput(
    uinput: object | None,
    *,
    context: str,
    close_error_log_level: int = logging.DEBUG,
) -> None:
    if uinput is None:
        return
    try:
        close = getattr(uinput, "close", None)
        if callable(close):
            close()
    except OSError as exc:
        if close_error_log_level <= logging.DEBUG:
            log.debug("Failed to close passthrough uinput during %s", context, exc_info=True)
        else:
            log.log(
                close_error_log_level,
                "Failed to close passthrough uinput during %s: %s",
                context,
                exc,
            )
    except Exception:
        log.exception("Unexpected failure closing passthrough uinput during %s", context)


class GrabbedDevice:
    def __init__(
        self,
        path: str,
        hardware_id: str,
        button_map: dict[str, str],
        mapping_getter: MappingGetter,
        event_callback: DeviceEventCallback,
        rollover_getter: RolloverGetter | None = None,
        device_type: DeviceType = DeviceType.OTHER,
        device_types: list[str] | None = None,
        verbosity: int = 0,
        keyboard_uinput: evdev.UInput | None = None,
        mouse_uinput: evdev.UInput | None = None,
        gamepad_uinput: evdev.UInput | None = None,
        gamepad_output_resolver: Callable[[str | None, str], object | None] | None = None,
        broadcast_callback: BroadcastCallback | None = None,
        cursor_position_setter: CursorPositionSetter | None = None,
        natural_mouse_mover: NaturalMouseMover | None = None,
        recording_manager: RecordingManager | None = None,
        macro_player: MacroPlayer | None = None,
        emergency_resetter: EmergencyResetter | None = None,
        inspector_event_callback: DeviceInspectorEventCallback | None = None,
        inspector_active_getter: DeviceInspectorActiveGetter | None = None,
        inspector_suppression_getter: DeviceInspectorSuppressionGetter | None = None,
        inspector_suppressed_ids_getter: DeviceInspectorSuppressedIdsGetter | None = None,
        inspector_suppression_disabler: DeviceInspectorSuppressionDisabler | None = None,
        input_paused_getter: Callable[[], bool] | None = None,
        profile_activation_recorder: Callable[[str | None, str | None], None] | None = None,
        profile_activation_trigger_start_observer: Callable[[str | None], None] | None = None,
        profile_activation_trigger_end_observer: Callable[[str | None], None] | None = None,
        suppress_rel_getter: Callable[[], bool] | None = None,
        keyboard_block_getter: Callable[[], bool] | None = None,
        mouse_rel_suppression_start_callback: Callable[[], None] | None = None,
        diagnostics_recorder: Callable[[str, float], None] | None = None,
        runtime_cleanup_callback: Callable[[str, str | None], Awaitable[None]] | None = None,
        runtime_disconnect_callback: RuntimeDisconnectCallback | None = None,
        repeat_state: RepeatRuntimeState | None = None,
        button_codes: dict[str, int] | None = None,
        button_values: dict[str, int] | None = None,
        analog_inputs: dict[str, object] | None = None,
        motion_sensors: dict[str, object] | None = None,
        interface_id: str | None = None,
        access_mode: InputAccessMode | None = None,
        default_output: str | None = None,
        source_reserved: bool = False,
    ) -> None:
        self.source_reserved = source_reserved
        self.path = path
        self.resolved_event_path = os.path.realpath(path)
        self.hardware_id = hardware_id
        self.stable_path = resolve_stable_path(path)
        self.interface_id = str(interface_id or get_interface_id(self.stable_path) or "").lower()
        self.button_map: dict[str, str] = {}
        self.evdev_to_button: dict[str, str] = {}
        self.event_binding_to_button: dict[tuple[int, int, int | None], str] = {}
        self.event_code_to_button: dict[tuple[int, int], str] = {}
        self.device: ManagedInputDevice | None = None
        self.state = GrabbedDeviceState()
        self.uinput: evdev.UInput | None = None
        self.output_feedback_proxy: force_feedback.PassthroughFeedbackProxy | None = None
        self.update_button_map(button_map, button_codes, button_values)
        self.analog_inputs: dict[str, object] = {}
        self.analog_axis_bindings: dict[tuple[int, int], tuple[str, str]] = {}
        self.analog_axis_output_codes: dict[tuple[str, str], int] = {}
        self.analog_axis_ranges: dict[tuple[str, str], tuple[int, int]] = {}
        self.analog_axis_calibrations: dict[tuple[str, str], dict[str, object]] = {}
        self.analog_input_types: dict[str, str] = {}
        self.update_analog_inputs(analog_inputs or {})
        self.motion_sensors: dict[str, object] = {}
        self.motion_axis_bindings: dict[
            tuple[int, int], tuple[str, str, str, float, float, bool, float]
        ] = {}
        self.update_motion_sensors(motion_sensors or {})
        self.mapping_getter = mapping_getter
        self.rollover_getter = rollover_getter
        self.event_callback = event_callback
        self.capture_stream = InputCaptureStream()
        self.device_type = device_type
        self.device_types = device_types or [device_type.value]
        is_motion_device = (
            device_type is DeviceType.MOTION or DeviceType.MOTION.value in self.device_types
        )
        if access_mode is InputAccessMode.OBSERVE and not is_motion_device:
            raise ValueError("observe access is supported only for motion devices")
        self.access_mode = (
            InputAccessMode.OBSERVE
            if is_motion_device
            else access_mode or InputAccessMode.EXCLUSIVE
        )
        self.verbosity = verbosity
        self.keyboard_uinput = keyboard_uinput
        self.mouse_uinput = mouse_uinput
        self.gamepad_uinput = gamepad_uinput
        self._gamepad_output_resolver = gamepad_output_resolver
        self.broadcast_callback = broadcast_callback
        self.cursor_position_setter = cursor_position_setter
        self.natural_mouse_mover = natural_mouse_mover
        self.recording_manager: RecordingManager | None = recording_manager
        self.macro_player = macro_player
        self.emergency_resetter = emergency_resetter
        self.inspector_event_callback = inspector_event_callback
        self.inspector_active_getter = inspector_active_getter
        self.inspector_suppression_getter = inspector_suppression_getter
        self.inspector_suppressed_ids_getter = inspector_suppressed_ids_getter
        self.inspector_suppression_disabler = inspector_suppression_disabler
        self.input_paused_getter = input_paused_getter
        self.profile_activation_recorder = profile_activation_recorder
        self.profile_activation_trigger_start_observer = profile_activation_trigger_start_observer
        self.profile_activation_trigger_end_observer = profile_activation_trigger_end_observer
        self.suppress_rel_getter = suppress_rel_getter
        self.keyboard_block_getter = keyboard_block_getter
        self.mouse_rel_suppression_start_callback = mouse_rel_suppression_start_callback
        self.diagnostics_recorder = diagnostics_recorder
        self.runtime_cleanup_callback = runtime_cleanup_callback
        self.runtime_disconnect_callback = runtime_disconnect_callback
        if repeat_state is None:
            log.warning(
                "GrabbedDevice %s created without shared RepeatRuntimeState; "
                "using isolated test-only repeat state",
                hardware_id,
            )
        self.repeat_state = repeat_state if repeat_state is not None else RepeatRuntimeState()
        self.task: asyncio.Task[None] | None = None
        self.running = False
        self.source_hidden_kernel_names: list[str] = []
        self.source_pending_hidden_kernel_names: list[str] = []
        self.default_output = (
            default_output
            if default_output not in {None, "passthrough"}
            and _is_gamepad_passthrough(self.device_type, self.device_types)
            else None
        )
        self.default_route: DefaultControllerRoute | None = None
        self._default_output_change_pending = False

    def update_button_map(
        self,
        button_map: dict[str, str],
        button_codes: dict[str, int] | None = None,
        button_values: dict[str, int] | None = None,
    ) -> None:
        self.button_map = dict(button_map)
        self.evdev_to_button = {v.lower(): k for k, v in button_map.items()}
        self.event_binding_to_button = {}
        self.event_code_to_button = {}
        resolved_button_values = {
            button_id: int(value) for button_id, value in (button_values or {}).items()
        }
        for button_id, code in (button_codes or {}).items():
            event_type = resolve_evdev_event_type(button_map.get(button_id))
            if event_type is None:
                continue
            normalized_value = normalize_evdev_binding_value(
                event_type,
                resolved_button_values.get(button_id),
            )
            self.event_binding_to_button[(int(event_type), int(code), normalized_value)] = button_id
            if normalized_value is None:
                self.event_code_to_button[(int(event_type), int(code))] = button_id

    def update_analog_inputs(self, analog_inputs: dict[str, object]) -> None:
        self.state.analog_source_axis_values.clear()
        self.analog_inputs = dict(analog_inputs)
        self.analog_axis_bindings = {}
        self.analog_axis_output_codes = {}
        self.analog_axis_ranges = {}
        self.analog_axis_calibrations = {}
        self.analog_input_types = {}
        for analog_id, raw_input in self.analog_inputs.items():
            if not isinstance(raw_input, dict):
                continue
            input_data = cast(dict[str, object], raw_input)
            source = str(input_data.get("source", "") or "").strip().lower()
            if source and source != self.interface_id:
                continue
            self.analog_input_types[str(analog_id)] = str(
                input_data.get("type", "stick") or "stick"
            ).lower()
            raw_axes = input_data.get("axes")
            if not isinstance(raw_axes, list):
                continue
            for raw_axis in cast(list[object], raw_axes):
                if not isinstance(raw_axis, dict):
                    continue
                axis_data = cast(dict[str, object], raw_axis)
                role = str(axis_data.get("role", "") or "").strip().lower()
                if role not in {"x", "y"}:
                    continue
                code = _axis_code(axis_data)
                if code is None:
                    continue
                self.analog_axis_bindings[(int(evdev.ecodes.EV_ABS), int(code))] = (
                    str(analog_id),
                    role,
                )
                self.analog_axis_output_codes[(str(analog_id), role)] = int(code)
                calibration = _axis_calibration(axis_data)
                if calibration:
                    self.analog_axis_calibrations[(str(analog_id), role)] = calibration
        self._refresh_analog_axis_ranges()
        self._refresh_default_route_ranges()

    def update_motion_sensors(self, motion_sensors: dict[str, object]) -> None:
        self.motion_sensors = dict(motion_sensors)
        self.motion_axis_bindings = {}
        for sensor_id, raw_sensor in self.motion_sensors.items():
            if not isinstance(raw_sensor, dict):
                continue
            sensor = cast(dict[str, object], raw_sensor)
            source = str(sensor.get("source", "") or "").strip().lower()
            if source and source != self.interface_id:
                continue
            for kind, key in (("gyro", "gyro_axes"), ("accelerometer", "accelerometer_axes")):
                raw_axes = sensor.get(key)
                if not isinstance(raw_axes, list):
                    continue
                for raw_axis in cast(list[object], raw_axes):
                    if not isinstance(raw_axis, dict):
                        continue
                    axis = cast(dict[str, object], raw_axis)
                    role = str(axis.get("role", "") or "").strip().lower()
                    code = _axis_code(axis)
                    valid_roles = {"pitch", "yaw", "roll"} if kind == "gyro" else {"x", "y", "z"}
                    if role not in valid_roles or code is None:
                        continue
                    self.motion_axis_bindings[(int(evdev.ecodes.EV_ABS), int(code))] = (
                        str(sensor_id),
                        kind,
                        role,
                        coerce_float(axis.get("offset"), 0.0),
                        coerce_float(axis.get("scale"), 1.0),
                        bool(axis.get("invert", False)),
                        coerce_float(axis.get("noise"), 0.0),
                    )

    def _refresh_default_route_ranges(self) -> None:
        route = getattr(self, "default_route", None)
        if route is not None:
            route.axis_ranges = dict(route.device_axis_ranges)
            for binding, bounds in self.analog_axis_ranges.items():
                code = self.analog_axis_output_codes.get(binding)
                if code is not None:
                    route.axis_ranges[code] = bounds

    def restore_default_output_axes(self) -> None:
        route = self.default_route
        if route is None or route.snapshot_boundary is not None:
            return
        if self.input_paused_getter and self.input_paused_getter():
            return
        if self.inspector_suppression_getter and self.inspector_suppression_getter(
            self.hardware_id
        ):
            return
        mapping = self.mapping_getter()
        for code, value in route.source_values.items():
            binding = (int(evdev.ecodes.EV_ABS), code)
            analog = self.analog_axis_bindings.get(binding)
            motion = self.motion_axis_bindings.get(binding)
            control_id = motion[0] if motion else analog[0] if analog else None
            action = mapping.get(control_id) if control_id else None
            if action is not None and action.action_type != ActionType.PASSTHROUGH:
                continue
            route.emit(self, evdev.InputEvent(0, 0, evdev.ecodes.EV_ABS, code, value), sync=False)
        outputs.flush_passthrough_frame(
            self, self.state.passthrough_frame_output, uinput_writer=identity_uinput_writer
        )

    async def update_default_output(self, output_id: str | None) -> None:
        if not _is_gamepad_passthrough(self.device_type, self.device_types):
            return
        output_id = output_id if output_id not in {None, "passthrough"} else None
        if self.default_output == output_id and not self._default_output_change_pending:
            return
        self._default_output_change_pending = True
        if self.source_reserved and self.device is not None:
            await self._replace_reserved_output(output_id)
        else:
            await self.release()
            self.default_output = output_id
            await self.grab()
        self._default_output_change_pending = False

    async def _replace_reserved_output(self, output_id: str | None) -> None:
        # Keep EVIOCGRAB throughout the change. Other processes may still have
        # evdev handles from before the mask, even though new opens are denied.
        await self.stop_event_loop()
        await pipeline.cleanup_runtime_failure(self, log=log)
        self.state.passthrough_frame_output = None
        self.state.analog_source_axis_values.clear()
        self.state.analog_snapshot_boundary = None
        self.state.analog_mouse_area_resyncing = False
        self.state.quarantined_source_keys.clear()
        await self._stop_output_feedback_proxy()
        if self.uinput is not None:
            await asyncio.to_thread(_close_passthrough_uinput, self.uinput, context="route change")
            self.uinput = None
        self.default_output = output_id
        # On failure, keep the grab until MaskRuntime detects the stopped reader
        # and performs coordinated release and helper recovery. Closing it here
        # would expose input before that recovery has begun.
        await self._configure_default_output()
        self.running = True
        self.task = asyncio.create_task(
            pipeline.event_loop(self, asyncio_mod=adapters.ASYNCIO_RUNTIME, log=log)
        )

    async def reset_mapping_runtime_state(
        self,
        previous_mapping: dict[str, MappingAction] | None = None,
    ) -> None:
        for event_name in self.state.combo_passthrough_held:
            self.state.held_source_keys.add(event_name)
            self.state.held_source_actions.setdefault(event_name, None)
        self.state.combo_passthrough_held.clear()
        self.state.combo_recalled_bindings.clear()
        if previous_mapping is None or not same_pointer_movement(
            previous_mapping,
            self.mapping_getter(),
        ):
            release_pointer_movement(self, deps=pipeline.build_action_execution_deps())
        preserve_analog_state_keys = (
            preserved_analog_state_keys(
                previous_mapping,
                self.mapping_getter(),
            )
            if previous_mapping is not None
            else set[str]()
        ) | set(POINTER_STATE_KEYS)
        if self.default_route is not None:
            mapping = self.mapping_getter()
            consumed_axes = {
                code
                for (_, code), (analog_id, _) in self.analog_axis_bindings.items()
                if (action := mapping.get(analog_id)) is not None
                and action.action_type != ActionType.PASSTHROUGH
            }
            self.default_route.release_axes(self, consumed_axes)
        await self.reset_analog_controls(preserve_state_keys=preserve_analog_state_keys)
        self.reset_motion_controls()
        initialize_motion_state(self, self.mapping_getter())
        if previous_mapping is None:
            self.state.action_sequences.cancel_all()
            await self.reset_superkeys()
        else:
            if self.state.action_sequences.keys:
                mapping = self.mapping_getter()
                self.state.action_sequences.cancel_owned_where(
                    lambda key, owner: isinstance(owner, SequenceSource)
                    and not is_threshold_sequence_key(key)
                    and find_action_for_code(
                        self,
                        owner.event_type,
                        owner.event_code,
                        owner.event_value,
                        owner.event_name,
                        mapping,
                    )
                    != owner.action
                )
            for event_name, machine in list(self.state.superkey_machines.items()):

                def forget_machine(name: str = event_name) -> None:
                    self.state.superkey_machines.pop(name, None)

                machine.retire_when_idle(forget_machine)
        grab.request_key_state_reconcile(self)
        await update_touchpad_fuzz(self)

    async def reset_superkeys(self) -> None:
        for machine in list(self.state.superkey_machines.values()):
            await machine.stop()
        self.state.superkey_machines.clear()

    async def reset_analog_controls(
        self,
        preserve_state_keys: set[str] | None = None,
        *,
        state_key_prefix: str | None = None,
    ) -> None:
        await reset_analog_controls(
            self,
            deps=pipeline.build_action_execution_deps(),
            preserve_state_keys=preserve_state_keys,
            state_key_prefix=state_key_prefix,
        )

    def reset_motion_controls(self, *, preserve_tilt_centers: bool = False) -> None:
        self.state.motion_resyncing = False
        self.state.motion_frame_values.clear()
        self.state.motion_adaptive_filters.clear()
        self.state.motion_smoothed_values.clear()
        self.state.motion_last_frame_ns.clear()
        self.state.motion_mouse_accumulators.clear()
        if not preserve_tilt_centers:
            self.state.motion_tilt_centers.clear()

    async def _cleanup_failed_grab(self) -> None:
        await update_touchpad_fuzz(self, releasing=True)
        await self._stop_output_feedback_proxy()
        uinput = self.uinput
        if uinput is not None:
            await asyncio.to_thread(_close_passthrough_uinput, uinput, context="failed grab")
        self.uinput = None

        device = self.device
        if device is not None:
            try:
                device.close()
            except OSError:
                log.debug("Failed to close input device after failed grab", exc_info=True)
            except Exception:
                log.exception("Unexpected failure closing input device after failed grab")
        self.device = None
        self.state.analog_original_fuzz.clear()
        hidden_names = self.source_hidden_kernel_names
        self.source_hidden_kernel_names = []
        self.source_pending_hidden_kernel_names = []
        if hidden_names:
            try:
                await source_hiding.restore_source_by_kernel_names(hidden_names)
            except Exception:
                log.exception("Unexpected failure restoring hidden source after failed grab")

    async def _configure_default_output(self) -> None:
        assert self.device is not None
        is_gamepad_passthrough = _is_gamepad_passthrough(self.device_type, self.device_types)
        if isinstance(self.device, NativeInputDevice):
            # Nothing else receives native inputs, so unmapped ones have no destination.
            self.default_route = None
            return
        if self.default_output is not None:
            self.default_route = DefaultControllerRoute(
                self.default_output, source_axis_ranges(self.device.capabilities())
            )
            self._refresh_default_route_ranges()
        else:
            self.default_route = None
            caps, ff_max_effects = _copy_passthrough_capabilities(self.device)

            passthrough_name, passthrough_vendor, passthrough_product = uinput_identity(
                _passthrough_name(
                    self.device,
                    self.hardware_id,
                    self.interface_id,
                    is_gamepad=is_gamepad_passthrough,
                ),
                "passthrough",
                test_name=f"passthrough-{self.hardware_id}",
            )
            passthrough_phys = _passthrough_phys(self.hardware_id, self.interface_id)
            passthrough_vendor = _int_u16(passthrough_vendor)
            passthrough_product = _int_u16(passthrough_product)
            passthrough_version: int | None = None
            passthrough_bustype: int | None = None
            passthrough_input_props = None
            if is_gamepad_passthrough and (
                passthrough_vendor is None or passthrough_product is None
            ):
                (
                    passthrough_vendor,
                    passthrough_product,
                    passthrough_version,
                    passthrough_bustype,
                ) = _passthrough_input_id(self.device, self.hardware_id)
                passthrough_input_props = _passthrough_input_props(self.device)

            if passthrough_vendor is None or passthrough_product is None:
                passthrough_version = None
                passthrough_bustype = None
                passthrough_input_props = None

            supports_max_effects = uinput_supports_max_effects(evdev.UInput)
            if ff_max_effects > 0 and not supports_max_effects:
                log.debug(
                    "python-evdev UInput does not support max_effects; "
                    "using evdev's default force-feedback capacity for %s",
                    self.path,
                )

            def make_passthrough_uinput(max_effects: int) -> evdev.UInput:
                return create_uinput_with_permission_hint(
                    "passthrough",
                    lambda: evdev.UInput(
                        **_passthrough_uinput_kwargs(
                            caps=caps,
                            passthrough_name=passthrough_name,
                            passthrough_phys=passthrough_phys,
                            passthrough_vendor=passthrough_vendor,
                            passthrough_product=passthrough_product,
                            passthrough_version=passthrough_version,
                            passthrough_bustype=passthrough_bustype,
                            passthrough_input_props=passthrough_input_props,
                            ff_max_effects=max_effects,
                            supports_max_effects=supports_max_effects,
                        )
                    ),
                )

            self.uinput = await _create_passthrough_uinput(
                lambda: make_passthrough_uinput(ff_max_effects)
            )
            if force_feedback.has_passthrough_output_feedback(caps):
                try:
                    self._start_output_feedback_proxy()
                except Exception:  # noqa: BLE001 - retry without advertised feedback support.
                    log.warning(
                        "Disabling passthrough output feedback for %s "
                        "after proxy start failure",
                        self.path,
                        exc_info=True,
                    )
                    await asyncio.to_thread(
                        _close_passthrough_uinput, self.uinput, context="output-feedback retry"
                    )
                    self.uinput = None
                    force_feedback.disable_passthrough_output_feedback(caps)
                    ff_max_effects = 0
                    self.uinput = await _create_passthrough_uinput(
                        lambda: make_passthrough_uinput(ff_max_effects)
                    )

    async def grab(self) -> None:
        self.state.analog_source_axis_values.clear()
        self.state.analog_mouse_area_resyncing = False
        self.state.input_event_buffer.clear()
        self.state.analog_snapshot_boundary = None
        self.state.analog_deferred_keys.clear()
        self.resolved_event_path = os.path.realpath(self.path)
        self.source_hidden_kernel_names = []
        self.device = (
            await asyncio.to_thread(_device_input, self.path)
            if self.path.startswith(SOURCE_PREFIX)
            else _device_input(self.path)
        )
        if not device_path_resolver.device_matches_hardware_model(self.device, self.hardware_id):
            adapters.close_device(self.device)
            self.device = None
            raise OSError(
                errno.ENODEV, "Input device vendor/product IDs do not match configuration"
            )
        self.state.analog_fuzz_releasing = False
        initialize_motion_state(self, self.mapping_getter())

        if self.access_mode is InputAccessMode.OBSERVE:
            self.running = True
            self.task = asyncio.create_task(
                pipeline.event_loop(
                    self,
                    asyncio_mod=adapters.ASYNCIO_RUNTIME,
                    log=log,
                )
            )
            log.info("Observing %s for %s", self.path, self.hardware_id)
            return

        try:
            self._refresh_analog_axis_ranges()
            is_gamepad_passthrough = _is_gamepad_passthrough(
                self.device_type,
                self.device_types,
            )
            await self._configure_default_output()

            waited_s = await grab.grab_when_idle(
                self,
                asyncio_mod=adapters.ASYNCIO_RUNTIME,
                time_mod=time,
                log=log,
                active_key_idle_max_wait_s=ACTIVE_KEY_IDLE_MAX_WAIT_S,
                active_key_idle_log_interval_s=ACTIVE_KEY_IDLE_LOG_INTERVAL_S,
            )
            await update_touchpad_fuzz(self)
        except asyncio.CancelledError:
            await self._cleanup_failed_grab()
            raise
        except Exception:
            await self._cleanup_failed_grab()
            raise

        self.running = True
        self.task = asyncio.create_task(
            pipeline.event_loop(
                self,
                asyncio_mod=adapters.ASYNCIO_RUNTIME,
                log=log,
            )
        )

        # A slow client can hold this up, so it comes after the reader has started.
        if waited_s is not None:
            try:
                await grab.broadcast_grab_status(self, "ready", [], waited_s=waited_s, log=log)
            except asyncio.CancelledError:
                await self.release()
                raise

        # Hiding waits on a root job. The reader is already running, so a slow
        # job never leaves a grabbed source unread.
        if is_gamepad_passthrough and not self.source_reserved:
            self.source_hidden_kernel_names = []
            self.source_pending_hidden_kernel_names = source_hiding.node_kernel_names(
                self.resolved_event_path
            )
            try:
                self.source_hidden_kernel_names = await source_hiding.hide_source(
                    self.resolved_event_path
                )
            except asyncio.CancelledError:
                # The reader may already have forwarded input; a full release
                # also lets go of anything it left held on the outputs.
                await self.release()
                raise
            except Exception:
                log.exception("Unexpected failure hiding source for %s", self.path)
            finally:
                self.source_pending_hidden_kernel_names = []

        log.info("Grabbed %s for %s", self.path, self.hardware_id)

    def cancel_event_loop(self) -> None:
        self.running = False
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()

    async def stop_event_loop(self) -> None:
        self.cancel_event_loop()
        if self.task:
            task = self.task
            self.task = None
            if task is not asyncio.current_task():
                try:
                    await asyncio.wait_for(task, timeout=1.0)
                except (TimeoutError, asyncio.CancelledError):
                    pass

    async def _release_step(self, label: str, step: Callable[[], Awaitable[object]]) -> None:
        """Run optional cleanup without letting it skip the physical handle release."""
        try:
            await step()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Release cleanup failed while %s for %s; continuing", label, self.path)

    async def release(self, *, restore_source: bool = True) -> None:
        # A disconnected device routinely fails the optional runtime cleanup
        # below. Those failures are logged; ungrab and close still run so the
        # handle never outlives the release.
        #
        # Restoring a hidden source waits on a root job. A caller releasing
        # several devices passes ``restore_source=False`` and calls
        # ``restore_hidden_source`` once every physical handle is free.
        await self._release_step("stopping the reader", self.stop_event_loop)
        await self._release_step(
            "resetting touchpad fuzz", lambda: update_touchpad_fuzz(self, releasing=True)
        )
        self.state.input_event_buffer.clear()
        self.state.analog_snapshot_boundary = None
        self.state.analog_deferred_keys.clear()
        self.state.analog_source_axis_values.clear()
        self.state.analog_mouse_area_resyncing = False
        release_pointer_movement(self, deps=pipeline.build_action_execution_deps())
        await self._release_step("resetting analog controls", self.reset_analog_controls)
        await self._release_step("resetting superkeys", self.reset_superkeys)
        try:
            pipeline.observe_profile_trigger_end_for_held_sources(self)
            outputs.release_all_keys(
                self,
                evdev_mod=evdev,
                uinput_writer=identity_uinput_writer,
            )
        except Exception:
            log.exception("Release cleanup failed while releasing held keys for %s", self.path)
        self.state.held_source_keys.clear()
        self.state.held_source_press_order.clear()
        self.state.held_source_actions.clear()
        self.state.combo_passthrough_held.clear()
        self.state.combo_recalled_bindings.clear()
        self.state.quarantined_source_keys.clear()

        await self._release_step("stopping output feedback", self._stop_output_feedback_proxy)

        if self.device:
            if isinstance(self.device, NativeInputDevice):
                await self._release_step("closing the native device", self.device.aclose)
            if self.access_mode is InputAccessMode.EXCLUSIVE:
                try:
                    self.device.ungrab()
                except OSError as exc:
                    log.warning("Failed to ungrab %s: %s", self.path, exc)
                except Exception:
                    log.exception("Unexpected failure ungrabbing %s", self.path)
            try:
                self.device.close()
            except OSError as exc:
                log.warning("Failed to close input device %s: %s", self.path, exc)
            except Exception:
                log.exception("Unexpected failure closing input device %s", self.path)

        if self.uinput:
            await asyncio.to_thread(
                _close_passthrough_uinput,
                self.uinput,
                context=f"release {self.path}",
                close_error_log_level=logging.WARNING,
            )

        self.device = None
        self.uinput = None
        self.state.analog_original_fuzz.clear()
        self.source_pending_hidden_kernel_names = []
        if restore_source:
            await self.restore_hidden_source()

        log.info("Released %s", self.path)

    async def restore_hidden_source(self) -> None:
        hidden_names = self.source_hidden_kernel_names
        self.source_hidden_kernel_names = []
        if hidden_names:
            try:
                await source_hiding.restore_source_by_kernel_names(hidden_names)
            except Exception:
                log.exception("Unexpected failure restoring hidden source for %s", self.path)

    def _start_output_feedback_proxy(self) -> None:
        if self.uinput is None or self.device is None:
            return
        proxy = force_feedback.PassthroughFeedbackProxy(
            cast(force_feedback.ForceFeedbackUInput, self.uinput),
            EvdevFeedbackDevice(cast(EvdevFeedbackSource, self.device)),
            label=f"{self.hardware_id}:{self.interface_id or self.path}",
        )
        proxy.start()
        self.output_feedback_proxy = proxy

    async def _stop_output_feedback_proxy(self) -> None:
        proxy = self.output_feedback_proxy
        self.output_feedback_proxy = None
        if proxy is None:
            return
        await proxy.stop_and_wait()

    def release_tracked_outputs(self) -> None:
        outputs.release_all_keys(
            self,
            evdev_mod=evdev,
            uinput_writer=identity_uinput_writer,
        )

    def resolve_gamepad_output(self, output_id: str | None, context: str) -> object | None:
        if self._gamepad_output_resolver is None:
            return SimpleNamespace(
                output_id=output_id or "virtual-gamepad-1",
                uinput=self.gamepad_uinput,
                bucket="gamepad",
                is_virtual=True,
            )
        return self._gamepad_output_resolver(output_id, context)

    def _combo_binding_action(self, evdev_name: str) -> object | None:
        return self.state.held_source_actions.get(str(evdev_name or "").lower())

    def _combo_binding_target_uinput(self, action_type: ActionType) -> object | None:
        if action_type == ActionType.KEYBOARD:
            return self.keyboard_uinput
        if action_type == ActionType.MOUSE:
            return self.mouse_uinput
        return None

    def _combo_binding_output(self, evdev_name: str) -> tuple[object, int, str] | None:
        held_action = cast(MappingAction | None | object, self._combo_binding_action(evdev_name))
        if self.default_route is not None and (
            held_action is None
            or isinstance(held_action, MappingAction)
            and held_action.action_type == ActionType.PASSTHROUGH
        ):
            target = self.default_route.target(self)
            code = resolve_output_code(evdev_name)
            if target is None or code not in target.button_codes:
                return None
            return (target.uinput, int(code), target.bucket)
        if held_action is None:
            if not self.uinput:
                return None
            code = resolve_output_code(evdev_name)
            if code is None:
                return None
            return (self.uinput, int(code), "passthrough")

        if not isinstance(held_action, MappingAction):
            return None
        if held_action.action_type == ActionType.SUPPRESS:
            return None
        if held_action.action_type == ActionType.PASSTHROUGH:
            if not self.uinput:
                return None
            code = resolve_output_code(evdev_name)
            if code is None:
                return None
            return (self.uinput, int(code), "passthrough")
        if held_action.rapidfire_enabled or held_action.tap_enabled:
            return None
        code = resolve_output_code(held_action.target or "")
        if code is None:
            return None
        if held_action.action_type == ActionType.KEYBOARD:
            target_uinput = self._combo_binding_target_uinput(held_action.action_type)
            if target_uinput is None:
                return None
            bucket = "keyboard"
        elif held_action.action_type == ActionType.MOUSE:
            target_uinput = self._combo_binding_target_uinput(held_action.action_type)
            if target_uinput is None:
                return None
            bucket = "mouse"
        elif held_action.action_type == ActionType.GAMEPAD:
            target = self.resolve_gamepad_output(
                held_action.output_id,
                f"combo binding {evdev_name} -> {held_action.target}",
            )
            if target is None:
                return None
            target_uinput = getattr(target, "uinput", None)
            if target_uinput is None:
                return None
            bucket = str(getattr(target, "bucket", "gamepad"))
        else:
            return None
        return (target_uinput, int(code), bucket)

    def emit_combo_release(self, evdev_name: str) -> None:
        output = self._combo_binding_output(evdev_name)
        if output is None:
            return
        target_uinput, code, bucket = output
        outputs.write_key(
            self,
            target_uinput,
            code,
            0,
            evdev_mod=evdev,
            uinput_writer=identity_uinput_writer,
            bucket=bucket,
        )

    def emit_combo_press(self, evdev_name: str) -> None:
        if restore_rollover_member(self, evdev_name):
            # Its rollover group presses it again only if it still wins.
            return
        output = self._combo_binding_output(evdev_name)
        if output is None:
            return
        target_uinput, code, bucket = output
        outputs.write_key(
            self,
            target_uinput,
            code,
            1,
            evdev_mod=evdev,
            uinput_writer=identity_uinput_writer,
            bucket=bucket,
        )
        if bucket == "passthrough" or (
            self.default_route is not None and self._combo_binding_action(evdev_name) is None
        ):
            self.state.combo_passthrough_held.add(str(evdev_name or "").lower())

    def combo_passthrough_binding_active(self, evdev_name: str) -> bool:
        output = self._combo_binding_output(evdev_name)
        if output is None:
            return False
        _target_uinput, code, bucket = output
        return int(code) in self.state.held_output_keys.get(bucket, set())

    def combo_source_binding_held(self, evdev_name: str) -> bool:
        normalized = str(evdev_name or "").lower()
        return normalized in self.state.held_source_keys

    def combo_binding_recalled(self, evdev_name: str) -> bool:
        return normalize_combo_evdev(evdev_name) in self.state.combo_recalled_bindings

    def mark_combo_recalled_binding(self, evdev_name: str) -> None:
        self.state.combo_recalled_bindings.add(normalize_combo_evdev(evdev_name))
        recall_rollover_member(self, evdev_name)

    def clear_combo_recalled_binding(self, evdev_name: str) -> None:
        self.state.combo_recalled_bindings.discard(normalize_combo_evdev(evdev_name))
        restore_rollover_member(self, evdev_name)

    def has_held_source_inputs(self) -> bool:
        from keymasq.keymasqd.superkey_state import SuperkeyState

        return bool(self.state.held_source_keys) or any(
            machine.state != SuperkeyState.IDLE for machine in self.state.superkey_machines.values()
        )

    def combo_passthrough_held_modifiers(self) -> set[str]:
        return {
            event_name
            for event_name in self.state.held_source_keys
            if normalize_combo_evdev(event_name) in COMBO_HELD_REARM_MODIFIERS
        }

    def combo_held_source_bindings(self) -> set[str]:
        return set(self.state.held_source_keys)

    def _refresh_analog_axis_ranges(self) -> None:
        if self.device is None:
            return
        for (_event_type, code), (analog_id, role) in self.analog_axis_bindings.items():
            try:
                info = self.device.absinfo(int(code))
            except OSError as exc:
                log.debug("Failed to read ABS info for %s code=%s: %s", self.path, code, exc)
                info = None
            except Exception:
                log.exception("Unexpected failure reading ABS info for %s code=%s", self.path, code)
                info = None
            if info is None:
                continue
            minimum = getattr(info, "min", None)
            maximum = getattr(info, "max", None)
            key = (analog_id, role)
            calibration = self.analog_axis_calibrations.setdefault(key, {})
            if "minimum" not in calibration and isinstance(minimum, int):
                calibration["minimum"] = minimum
            if "maximum" not in calibration and isinstance(maximum, int):
                calibration["maximum"] = maximum
            current = getattr(info, "value", None)
            if (
                self.analog_input_types.get(analog_id) == "axis"
                and "rest" not in calibration
                and isinstance(current, int)
            ):
                calibration["rest"] = current
            minimum_value = calibration.get("minimum", minimum)
            maximum_value = calibration.get("maximum", maximum)
            if isinstance(minimum_value, int) and isinstance(maximum_value, int):
                self.analog_axis_ranges[key] = (minimum_value, maximum_value)


def _axis_code(axis: dict[str, object]) -> int | None:
    evdev_code = axis.get("evdev_code")
    if isinstance(evdev_code, int):
        return evdev_code
    if isinstance(evdev_code, str):
        try:
            return int(evdev_code, 0)
        except ValueError:
            return None
    return resolve_evdev_code(str(axis.get("evdev", "") or ""))


def _axis_calibration(axis: dict[str, object]) -> dict[str, object]:
    calibration: dict[str, object] = {}
    for field in ("minimum", "maximum", "center", "rest"):
        value = axis.get(field)
        if isinstance(value, int):
            calibration[field] = value
        elif isinstance(value, str):
            try:
                calibration[field] = int(value, 0)
            except ValueError:
                pass
    if bool(axis.get("invert", False)):
        calibration["invert"] = True
    return calibration
