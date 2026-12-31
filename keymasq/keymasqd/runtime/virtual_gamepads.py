from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import chain
from typing import cast

import evdev

from keymasq.common.model.core import DeviceType
from keymasq.common.output_axes import STANDARD_OUTPUT_AXES, OutputAxis, learned_output_axes
from keymasq.common.types import JsonObject
from keymasq.common.virtual_device_templates import (
    XBOX_360_TEMPLATE,
    ResolvedVirtualDevice,
    VirtualDeviceConfig,
    template_analog_inputs,
    template_output_axes,
)
from keymasq.common.virtual_devices import is_virtual_gamepad_output_id
from keymasq.keymasqd.runtime.stick_output import StickOutputState


@dataclass(frozen=True)
class GamepadOutputTarget:
    output_id: str
    uinput: object
    bucket: str
    is_virtual: bool
    analog_inputs: dict[str, object] = field(default_factory=dict)
    stick_output: StickOutputState = field(default_factory=StickOutputState)
    output_axes: tuple[OutputAxis, ...] | None = None
    axis_rest_values: dict[int, int] = field(default_factory=dict)
    axis_ranges: dict[int, tuple[int, int]] = field(default_factory=dict)
    button_codes: frozenset[int] = frozenset()


type ClearComboRuntime = Callable[[], Awaitable[None]]
type SwitchVirtualGamepads = Callable[[int], None]


def resolved_hardware_analog_inputs(device: object) -> dict[str, object]:
    """Combine saved metadata with cached grab-time calibration without mutating either."""
    raw_inputs = getattr(device, "analog_inputs", None)
    if not isinstance(raw_inputs, dict):
        return {}
    inputs = dict(cast(dict[str, object], raw_inputs))
    raw_calibrations = getattr(device, "analog_axis_calibrations", None)
    calibrations = (
        cast(dict[tuple[str, str], dict[str, object]], raw_calibrations)
        if isinstance(raw_calibrations, dict)
        else {}
    )
    raw_ranges = getattr(device, "analog_axis_ranges", None)
    ranges = (
        cast(dict[tuple[str, str], tuple[int, int]], raw_ranges)
        if isinstance(raw_ranges, dict)
        else {}
    )
    for analog_id, raw_input in list(inputs.items()):
        if not isinstance(raw_input, dict):
            continue
        analog = cast(dict[str, object], raw_input)
        source = str(analog.get("source", "") or "").strip().lower()
        if source and source != getattr(device, "interface_id", ""):
            inputs.pop(analog_id, None)
            continue
        raw_axes = analog.get("axes")
        if not isinstance(raw_axes, list):
            continue
        axes: list[object] = []
        for raw_axis in cast(list[object], raw_axes):
            if not isinstance(raw_axis, dict):
                axes.append(raw_axis)
                continue
            axis = dict(cast(dict[str, object], raw_axis))
            key = (analog_id, str(axis.get("role", "") or "").strip().lower())
            calibration = calibrations.get(key, {})
            for field_name in ("minimum", "maximum", "center", "rest"):
                if axis.get(field_name) is None and calibration.get(field_name) is not None:
                    axis[field_name] = calibration[field_name]
            axis_range = ranges.get(key)
            if axis_range is not None:
                for field_name, value in zip(("minimum", "maximum"), axis_range, strict=True):
                    if axis.get(field_name) is None:
                        axis[field_name] = value
            axes.append(axis)
        inputs[analog_id] = {**analog, "axes": axes}
    return inputs


def physical_gamepad_output_device(devices: Sequence[object]) -> object | None:
    """Select the same passthrough interface for routing and inventory."""
    for device in devices:
        raw_types = getattr(device, "device_types", None)
        device_types: set[object] = (
            set(cast(Sequence[object], raw_types)) if isinstance(raw_types, Sequence) else set()
        )
        if (
            getattr(device, "device_type", None) == DeviceType.GAMEPAD
            or DeviceType.GAMEPAD.value in device_types
        ) and getattr(device, "uinput", None) is not None:
            return device
    return None


def _running_output_tasks(devices: Iterable[object]) -> list[asyncio.Task[object]]:
    """Rapidfire and tap tasks, which keep writing to the output they started with."""
    tasks: list[asyncio.Task[object]] = []
    for device in devices:
        state = getattr(device, "state", None)
        machines = cast(dict[str, object], getattr(state, "superkey_machines", {}))
        owners = [state, *(getattr(item, "output_state", None) for item in machines.values())]
        for owner in owners:
            for name in ("rapidfire_tasks", "tap_tasks"):
                by_event = cast(dict[str, asyncio.Task[object]], getattr(owner, name, {}))
                tasks.extend(task for task in by_event.values() if not task.done())
    return tasks


async def reconfigure_virtual_gamepads(
    *,
    count: int,
    current_count: int,
    output_devices_active: bool,
    grabbed_devices: Mapping[str, Sequence[object]],
    clear_combo_runtime: ClearComboRuntime,
    switch_outputs: SwitchVirtualGamepads,
    set_inactive_count: Callable[[int], None],
    logger: logging.Logger,
    configuration_changed: bool = False,
) -> JsonObject:
    """Move grabbed devices to new virtual gamepads and reset what depended on the old ones."""
    if count == current_count and not configuration_changed:
        return {"status": "ok", "count": count}

    await clear_combo_runtime()
    all_devices = list(chain.from_iterable(grabbed_devices.values()))
    # Another round is only needed when input started a task during the last one.
    while output_tasks := _running_output_tasks(all_devices):
        # A task cancelled before its first step never reports that it started,
        # and the input reader may be waiting for that.
        await asyncio.sleep(0)
        for task in output_tasks:
            task.cancel()
        await asyncio.gather(*output_tasks, return_exceptions=True)
        await clear_combo_runtime()

    # Nothing may await between here and the switch, so that no input can reach
    # an output after it was released.
    try:
        for device in all_devices:
            release_outputs = getattr(device, "release_tracked_outputs", None)
            if callable(release_outputs):
                release_outputs()
        if output_devices_active:
            switch_outputs(count)
        else:
            set_inactive_count(count)
    finally:
        for device in all_devices:
            reset_runtime = getattr(device, "reset_mapping_runtime_state", None)
            if callable(reset_runtime):
                await cast(Awaitable[object], reset_runtime())

    if output_devices_active:
        for device in all_devices:
            restore_axes = getattr(device, "restore_default_output_axes", None)
            if callable(restore_axes):
                restore_axes()
    logger.info("Configured %d virtual gamepad output(s)", count)
    return {"status": "ok", "count": count}


class GamepadOutputRouter:
    """Resolves virtual or grabbed-hardware gamepad output targets."""

    def __init__(
        self,
        logger: logging.Logger,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._logger = logger
        self._monotonic = monotonic
        self._warning_at: dict[tuple[str, str], float] = {}
        self._virtual_targets: dict[str, tuple[object, GamepadOutputTarget]] = {}

    def resolve(
        self,
        output_state: object,
        grabbed_devices: Mapping[str, Sequence[object]],
        output_id: str | None,
        *,
        context: str = "",
    ) -> GamepadOutputTarget | None:
        explicit = output_id is not None
        resolved_id = str(output_id or "virtual-gamepad-1").strip() or "virtual-gamepad-1"

        raw_outputs = getattr(output_state, "virtual_gamepad_uinputs", {})
        outputs = cast(dict[str, object], raw_outputs) if isinstance(raw_outputs, dict) else {}
        raw_specs = getattr(output_state, "virtual_device_specs", {})
        specs = cast(dict[str, object], raw_specs) if isinstance(raw_specs, dict) else {}
        if (
            resolved_id in outputs
            or resolved_id in specs
            or is_virtual_gamepad_output_id(resolved_id)
        ):
            uinput = outputs.get(resolved_id)
            if uinput is None:
                self._virtual_targets.pop(resolved_id, None)
                self._warn(resolved_id, "virtual output is not configured", context, explicit)
                return None
            spec = specs.get(resolved_id)
            previous = self._virtual_targets.get(resolved_id)
            if previous is not None and previous[1].uinput is uinput and previous[0] is spec:
                return previous[1]
            stick_output = (
                previous[1].stick_output
                if previous is not None and previous[1].uinput is uinput
                else StickOutputState()
            )
            axis_rest_values = (
                {
                    int(getattr(evdev.ecodes, axis.evdev.upper())): axis.rest
                    for axis in spec.template.axes
                }
                if isinstance(spec, ResolvedVirtualDevice)
                else {axis.code: axis.neutral for axis in STANDARD_OUTPUT_AXES}
            )
            target = GamepadOutputTarget(
                output_id=resolved_id,
                uinput=uinput,
                bucket=f"gamepad:{resolved_id}",
                is_virtual=True,
                button_codes=frozenset(
                    int(getattr(evdev.ecodes, button.evdev.upper()))
                    for button in (
                        spec.template
                        if isinstance(spec, ResolvedVirtualDevice)
                        else XBOX_360_TEMPLATE
                    ).buttons
                ),
                stick_output=stick_output,
                output_axes=(
                    template_output_axes(spec.template)
                    if isinstance(spec, ResolvedVirtualDevice)
                    else STANDARD_OUTPUT_AXES
                ),
                analog_inputs=(
                    template_analog_inputs(spec.template)
                    if isinstance(spec, ResolvedVirtualDevice)
                    else template_analog_inputs(XBOX_360_TEMPLATE)
                ),
                axis_rest_values=axis_rest_values,
                axis_ranges=(
                    {
                        int(getattr(evdev.ecodes, axis.evdev.upper())): (axis.minimum, axis.maximum)
                        for axis in spec.template.axes
                    }
                    if isinstance(spec, ResolvedVirtualDevice)
                    else {axis.code: (axis.minimum, axis.maximum) for axis in STANDARD_OUTPUT_AXES}
                ),
            )

            self._virtual_targets[resolved_id] = (spec, target)
            return target

        self._virtual_targets.pop(resolved_id, None)
        config = getattr(output_state, "virtual_device_config", None)
        if isinstance(config, VirtualDeviceConfig) and config.is_disabled(resolved_id):
            return None
        devices = grabbed_devices.get(resolved_id)
        if not devices:
            self._warn(resolved_id, "target hardware is not grabbed", context, explicit)
            return None

        device = physical_gamepad_output_device(devices)
        if device is not None:
            stick_output = getattr(getattr(device, "state", None), "passthrough_stick_output", None)
            analog_inputs = resolved_hardware_analog_inputs(device)
            axes = learned_output_axes(analog_inputs.values())
            return GamepadOutputTarget(
                output_id=resolved_id,
                uinput=getattr(device, "uinput", None),
                bucket=f"gamepad:{resolved_id}",
                is_virtual=False,
                analog_inputs=analog_inputs,
                output_axes=axes,
                axis_rest_values={axis.code: axis.neutral for axis in axes},
                axis_ranges={axis.code: (axis.minimum, axis.maximum) for axis in axes},
                stick_output=stick_output
                if isinstance(stick_output, StickOutputState)
                else StickOutputState(),
            )
        self._warn(
            resolved_id,
            "target hardware has no grabbed gamepad passthrough output",
            context,
            explicit,
        )
        return None

    def _warn(self, output_id: str, reason: str, context: str, explicit: bool) -> None:
        key = (output_id, reason)
        now = self._monotonic()
        last = self._warning_at.get(key)
        if last is not None and now - last < 5.0:
            return
        self._warning_at[key] = now
        context_text = f" for {context}" if context else ""
        mode_text = "" if explicit else " default"
        self._logger.warning(
            "Gamepad output target %s unavailable%s%s: %s; dropping output",
            output_id,
            mode_text,
            context_text,
            reason,
        )
