import errno
import logging
from collections.abc import Callable, Sequence

import evdev

from keymasq.common.ipc import CommandType
from keymasq.common.model.actions import MappingAction
from keymasq.common.model.core import ActionType
from keymasq.keymasqd.output_helpers import (
    resolve_gamepad_axis_code,
    resolve_output_code,
)
from keymasq.keymasqd.runtime.adapters import ErrnoModule, identity_uinput_writer
from keymasq.keymasqd.runtime.grabbed_device import outputs
from keymasq.keymasqd.runtime.grabbed_device.event import classification
from keymasq.keymasqd.runtime.grabbed_device.types import (
    AsyncioModule,
    GrabbedDeviceRuntime,
    InputEventLike,
    TimeModule,
)


async def broadcast_grab_status(
    device_runtime: GrabbedDeviceRuntime,
    state: str,
    active_names: list[str],
    *,
    waited_s: float,
    log: logging.Logger,
) -> None:
    if device_runtime.broadcast_callback is None:
        return
    try:
        await device_runtime.broadcast_callback(
            CommandType.DEVICE_GRAB_STATUS,
            {
                "hardware_id": device_runtime.hardware_id,
                "path": device_runtime.path,
                "state": state,
                "active_keys": list(active_names),
                "waited_s": float(waited_s),
            },
        )
    except Exception:
        log.exception("Failed to broadcast grab status for %s", device_runtime.hardware_id)


async def wait_for_active_key_activity(
    device_runtime: GrabbedDeviceRuntime,
    timeout_s: float,
    *,
    asyncio_mod: AsyncioModule,
    errno_mod: ErrnoModule,
    log: logging.Logger,
) -> bool:
    if device_runtime.device is None:
        return False

    loop = asyncio_mod.get_running_loop()
    readable = asyncio_mod.create_event()
    fd = device_runtime.device.fileno()
    loop.add_reader(fd, readable.set)
    try:
        try:
            await asyncio_mod.wait_for(readable.wait(), timeout_s)
        except TimeoutError:
            return False
    finally:
        loop.remove_reader(fd)

    while True:
        try:
            event = device_runtime.device.read_one()
        except BlockingIOError:
            break
        except OSError as exc:
            if exc.errno in (errno_mod.EAGAIN, errno_mod.EWOULDBLOCK):
                break
            log.warning(
                "[%s] failed to drain pending events before grab: %s",
                device_runtime.hardware_id,
                exc,
            )
            break
        except Exception:
            log.exception(
                "[%s] unexpected failure draining pending events before grab",
                device_runtime.hardware_id,
            )
            break
        if event is None:
            break

    return True


async def wait_for_active_keys_to_clear(
    device_runtime: GrabbedDeviceRuntime,
    *,
    asyncio_mod: AsyncioModule,
    time_mod: TimeModule,
    log: logging.Logger,
    active_key_idle_max_wait_s: float,
    active_key_idle_log_interval_s: float,
    confirm_idle: Callable[[], list[int]] | None = None,
) -> None:
    if device_runtime.device is None:
        return

    started_at = time_mod.monotonic()
    warned = False
    last_log_at = 0.0
    while True:
        try:
            active_codes = list(
                await asyncio_mod.to_thread(device_runtime.device.active_keys) or []
            )
        except OSError as exc:
            log.warning(
                "[%s] failed to read active keys before grab: %s; proceeding with grab",
                device_runtime.hardware_id,
                exc,
            )
            return
        except Exception:
            log.exception(
                "[%s] unexpected failure reading active keys before grab; proceeding with grab",
                device_runtime.hardware_id,
            )
            return

        if not active_codes and confirm_idle is not None:
            active_codes = confirm_idle()

        now = time_mod.monotonic()
        if not active_codes:
            if warned:
                await broadcast_grab_status(
                    device_runtime,
                    "ready",
                    [],
                    waited_s=now - started_at,
                    log=log,
                )
                log.info(
                    "[%s] active keys cleared, proceeding with grab", device_runtime.hardware_id
                )
            return

        active_names = [
            event_name
            for code in active_codes
            if (event_name := classification.get_key_name(int(code), evdev_mod=evdev)) is not None
        ]
        summary = (
            ", ".join(active_names)
            if active_names
            else ", ".join(str(int(code)) for code in active_codes)
        )
        if now - started_at >= active_key_idle_max_wait_s:
            await broadcast_grab_status(
                device_runtime,
                "timed_out",
                active_names,
                waited_s=now - started_at,
                log=log,
            )
            log.error(
                "[%s] timed out waiting %.1fs for active keys to clear before grab: %s",
                device_runtime.hardware_id,
                active_key_idle_max_wait_s,
                summary,
            )
            raise TimeoutError(
                "timed out waiting "
                f"{active_key_idle_max_wait_s:.1f}s for active keys to clear: {summary}"
            )
        if not warned:
            await broadcast_grab_status(
                device_runtime,
                "waiting",
                active_names,
                waited_s=now - started_at,
                log=log,
            )
            log.warning(
                "[%s] delaying grab until keys are released: %s",
                device_runtime.hardware_id,
                summary,
            )
            warned = True
            last_log_at = now
        elif now - last_log_at >= active_key_idle_log_interval_s:
            await broadcast_grab_status(
                device_runtime,
                "waiting",
                active_names,
                waited_s=now - started_at,
                log=log,
            )
            log.info(
                "[%s] still waiting to grab; active keys still down: %s",
                device_runtime.hardware_id,
                summary,
            )
            last_log_at = now

        next_heartbeat_at = last_log_at + active_key_idle_log_interval_s
        wait_timeout = min(
            active_key_idle_max_wait_s - (now - started_at),
            max(0.0, next_heartbeat_at - now),
        )
        if wait_timeout <= 0.0:
            continue
        await wait_for_active_key_activity(
            device_runtime,
            wait_timeout,
            asyncio_mod=asyncio_mod,
            errno_mod=errno,
            log=log,
        )


async def grab_when_idle(
    device_runtime: GrabbedDeviceRuntime,
    *,
    asyncio_mod: AsyncioModule,
    time_mod: TimeModule,
    log: logging.Logger,
    active_key_idle_max_wait_s: float,
    active_key_idle_log_interval_s: float,
) -> None:
    """Take the exclusive grab at a moment when no key is down.

    A key that is down when the grab starts stays pressed for every other
    reader, such as the compositor, because the grab hides its release.
    """
    device = device_runtime.device
    if device is None:
        return
    grabbed = False

    def grab_if_idle() -> list[int]:
        nonlocal grabbed
        device.grab()
        # Only a check under the grab is final: a key can go down after the last one.
        active_codes = read_active_key_codes(device_runtime) or []
        if active_codes:
            device.ungrab()
        else:
            grabbed = True
        return active_codes

    await wait_for_active_keys_to_clear(
        device_runtime,
        asyncio_mod=asyncio_mod,
        time_mod=time_mod,
        log=log,
        active_key_idle_max_wait_s=active_key_idle_max_wait_s,
        active_key_idle_log_interval_s=active_key_idle_log_interval_s,
        confirm_idle=grab_if_idle,
    )
    if not grabbed:
        # The wait gives up without confirming when the key state is unreadable.
        device.grab()


def seed_startup_held_actions(
    device_runtime: GrabbedDeviceRuntime,
    *,
    active_codes: Sequence[int] | None = None,
) -> None:
    if device_runtime.device is None:
        return

    if active_codes is None:
        active_codes = read_active_key_codes(device_runtime)
        if active_codes is None:
            return

    mapping = device_runtime.mapping_getter()
    for code in active_codes:
        event_name = classification.get_key_name(int(code), evdev_mod=evdev)
        if not event_name or event_name in device_runtime.state.held_source_actions:
            continue
        device_runtime.state.held_source_keys.add(event_name)
        action = classification.find_action_for_code(
            device_runtime,
            evdev.ecodes.EV_KEY,
            int(code),
            1,
            event_name,
            mapping,
        )
        device_runtime.state.held_source_actions[event_name] = action
        reconcile_startup_held_action(device_runtime, action)


def read_active_key_codes(device_runtime: GrabbedDeviceRuntime) -> list[int] | None:
    device = device_runtime.device
    if device is None:
        return None
    try:
        return [int(code) for code in device.active_keys() or []]
    except OSError as exc:
        logging.getLogger("keymasqd.devices").warning(
            "[%s] failed to read startup active keys; continuing without startup "
            "held-state reconciliation: %s",
            device_runtime.hardware_id,
            exc,
        )
    except Exception:
        logging.getLogger("keymasqd.devices").exception(
            "[%s] unexpected failure reading startup active keys; continuing without "
            "startup held-state reconciliation",
            device_runtime.hardware_id,
        )
    return None


def request_key_state_reconcile(device_runtime: GrabbedDeviceRuntime) -> None:
    """Reconcile held keys with the device after a mapping change.

    The key-state query (EVIOCGKEY) discards every unread EV_KEY event, so with
    a live reader it has to run inside the reader, between two events. Without
    one there is no unread history to lose and the query runs right away.
    """
    ready = device_runtime.state.input_event_ready
    if ready is None:
        seed_startup_held_actions(device_runtime)
        return
    device_runtime.state.key_state_reconcile_requested = True
    ready.set()


KEY_STATE_DRAIN_LIMIT = 4096


def reconcile_live_key_state(device_runtime: GrabbedDeviceRuntime) -> None:
    """Reader-owned key-state query; call only between two complete events.

    Everything unread is moved into the reader's buffer first, so the query has
    nothing to discard. A key event can still arrive between the last read and
    the query; that one is recovered by comparing the state the buffered history
    leads to with the queried state, and repairs go after that history.
    """
    device = device_runtime.device
    if device is None:
        return
    state = device_runtime.state
    for _ in range(KEY_STATE_DRAIN_LIMIT):
        try:
            event = device.read_one()
        except BlockingIOError:
            event = None
        if event is None:
            break
        state.input_event_buffer.append(event)
    else:
        # Still not empty: querying now would discard what is left. The reader
        # asks again once it has delivered this batch.
        state.key_state_reconcile_requested = True
        return

    active_codes = read_active_key_codes(device_runtime)
    if active_codes is None:
        return
    active = set(active_codes)

    key_type = int(evdev.ecodes.EV_KEY)
    projected: set[int] = set()
    for event_name in state.held_source_keys | state.held_source_actions.keys():
        # Codes python-evdev has no name for are tracked by their number.
        code = (
            int(event_name)
            if event_name.isdecimal()
            else evdev.ecodes.ecodes.get(event_name.upper())
        )
        if isinstance(code, int):
            projected.add(code)
    # Keys this runtime already follows, through held state or buffered history.
    known = set(projected)
    for event in (*state.analog_deferred_keys, *state.input_event_buffer):
        if int(event.type) != key_type:
            continue
        known.add(int(event.code))
        if int(event.value) == 0:
            projected.discard(int(event.code))
        else:
            projected.add(int(event.code))

    # A lost release, or a lost press that followed a buffered release.
    repairs: list[InputEventLike] = [
        evdev.InputEvent(0, 0, key_type, code, 0) for code in sorted(projected - active)
    ]
    repairs.extend(
        evdev.InputEvent(0, 0, key_type, code, 1) for code in sorted((active - projected) & known)
    )
    if repairs:
        repairs.append(evdev.InputEvent(0, 0, int(evdev.ecodes.EV_SYN), 0, 0))
        state.input_event_buffer.extend(repairs)

    # Keys that were already down before anyone followed them are seeded as held.
    seed_startup_held_actions(device_runtime, active_codes=sorted(active - known))


def reconcile_startup_held_action(
    device_runtime: GrabbedDeviceRuntime,
    action: MappingAction | None,
) -> None:
    if action is None or not action.target:
        return

    if action.action_type == ActionType.KEYBOARD:
        code = resolve_output_code(action.target)
        if code is not None:
            outputs.ensure_key_released(
                device_runtime,
                code,
                device_runtime.keyboard_uinput,
            )
        return

    if action.action_type == ActionType.MOUSE:
        code = resolve_output_code(action.target)
        if code is not None:
            outputs.ensure_key_released(
                device_runtime,
                code,
                device_runtime.mouse_uinput,
            )
        return

    if action.action_type == ActionType.GAMEPAD:
        code = resolve_output_code(action.target)
        if code is not None:
            outputs.ensure_key_released(
                device_runtime,
                code,
                device_runtime.gamepad_uinput,
            )
        return

    if action.action_type == ActionType.GAMEPAD_AXIS:
        axis_code = resolve_gamepad_axis_code(action.target)
        if axis_code is not None:
            outputs.ensure_abs_axis_released(
                device_runtime,
                axis_code,
                evdev_mod=evdev,
                uinput_writer=identity_uinput_writer,
            )
