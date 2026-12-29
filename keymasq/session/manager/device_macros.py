"""Play a configured macro when a hardware device connects or disconnects."""

import asyncio
import contextlib
import json
import logging
import time
from typing import TYPE_CHECKING, Literal

from keymasq.common.coercion import json_list, json_object_or_empty
from keymasq.common.ipc import Command, CommandType
from keymasq.common.paths import CONNECTED_DEVICES_PATH

from .common import JsonObject
from .profile.grab_plan import configured_interface_descriptors

if TYPE_CHECKING:
    from .core import SessionManager

log = logging.getLogger("keymasq-session")

# Restoring a masked device re-enumerates it, which looks like a short unplug.
MIN_DISCONNECT_DELAY_S = 2.0
# A new session or a restarted daemon first unmasks and masks devices again.
SETTLING_DISCONNECT_DELAY_S = 10.0
# Longer than a service manager takes to restart the session.
HANDOFF_MAX_AGE_S = 60.0


class DeviceMacros:
    """Turn the daemon's presence reports into one transition per device.

    A device stays connected here until its disconnect delay ends. This state
    outlives the daemon connection, so a daemon restart is not a reconnect.
    """

    def __init__(self, manager: "SessionManager") -> None:
        self.manager = manager
        self._connected: set[str] = set()
        # Devices whose presence is known, so that the next change is a real
        # one. Others are new to the watch and only set a baseline.
        self._known: set[str] = set()
        # Devices not seen since the session started. They may have left while
        # no session was running, so staying absent counts as a disconnect.
        self._missing_since_start: set[str] = set()
        self._disconnects: dict[str, asyncio.TimerHandle] = {}
        self._watching = False
        self._synced_hardware: dict[str, object] | None = None
        self._started = False
        self._reconnected = False
        self._sync_lock = asyncio.Lock()

    async def sync_watch(self) -> None:
        """Tell the daemon which devices to report after a connect or config change."""
        async with self._sync_lock:
            await self._sync_watch()

    async def _sync_watch(self) -> None:
        if not self.manager.connected:
            return
        hardware: dict[str, object] = dict(self.manager.hardware.snapshot_hardware())
        if hardware == self._synced_hardware:
            return
        configs = self.manager.hardware.list_hardware()
        wanted = any(item.connect_macro_name or item.disconnect_macro_name for item in configs)
        if not self._started:
            self._started = True
            await self._load_handoff()
            if wanted:
                hardware_ids = {config.hardware_id for config in configs}
                self._missing_since_start = hardware_ids - self._known
                self._known |= hardware_ids
        if not wanted and not self._watching:
            self._synced_hardware = hardware
            return
        # Every device is watched, since identical models share their matches.
        devices = [
            {
                "hardware_id": config.hardware_id,
                "interfaces": configured_interface_descriptors(config, None, include_unnamed=True),
            }
            for config in configs
        ]
        try:
            result = await self.manager.client.send_command(
                Command(
                    command=CommandType.WATCH_DEVICE_PRESENCE,
                    data={"devices": devices if wanted else []},
                )
            )
        except OSError as exc:
            log.warning("Failed to watch devices for connect and disconnect macros: %s", exc)
            return
        if result.status != "ok":
            log.warning(
                "Failed to watch devices for connect and disconnect macros: %s", result.error
            )
            return
        self._synced_hardware = hardware
        self._watching = wanted

    def on_presence(self, data: JsonObject) -> None:
        if not self.manager.connected:
            return
        watched = [str(item) for item in json_list(data.get("watched"))]
        present = {str(item) for item in json_list(data.get("present"))}
        reconnected, self._reconnected = self._reconnected, False
        for hardware_id in self._disconnects.keys() - set(watched):
            self._cancel_disconnect(hardware_id)
        self._connected.intersection_update(watched)
        self._missing_since_start.intersection_update(watched)
        self._missing_since_start.difference_update(present)

        for hardware_id in watched:
            if hardware_id in present:
                self._cancel_disconnect(hardware_id)
                if hardware_id not in self._connected:
                    self._connected.add(hardware_id)
                    if hardware_id in self._known:
                        self._play(hardware_id, "connect")
            elif hardware_id in self._disconnects:
                continue
            elif hardware_id in self._missing_since_start:
                self._schedule_disconnect(hardware_id, settling=True)
            elif hardware_id in self._connected:
                self._schedule_disconnect(hardware_id, settling=reconnected)
        self._known = set(watched)

    def reset(self) -> None:
        """Drop what depends on the daemon connection and keep connected devices."""
        for hardware_id in list(self._disconnects):
            self._cancel_disconnect(hardware_id)
        self._synced_hardware = None
        self._watching = False
        self._reconnected = True

    async def save_handoff(self) -> None:
        """Let the session that replaces this one know which devices were connected."""
        if self._known:
            state = {
                "known": sorted(self._known - self._missing_since_start),
                "connected": sorted(self._connected),
            }
            await asyncio.to_thread(_write_handoff, state)

    async def _load_handoff(self) -> None:
        state = await asyncio.to_thread(_take_handoff)
        self._known.update(str(item) for item in json_list(state.get("known")))
        self._connected.update(str(item) for item in json_list(state.get("connected")))
        self._reconnected = bool(state)

    def _schedule_disconnect(self, hardware_id: str, *, settling: bool) -> None:
        config = self.manager.hardware.get_hardware(hardware_id)
        delay = max(MIN_DISCONNECT_DELAY_S, config.disconnect_delay_s if config else 0)
        if settling:
            delay = max(SETTLING_DISCONNECT_DELAY_S, delay)
        self._disconnects[hardware_id] = asyncio.get_running_loop().call_later(
            delay, self._disconnect, hardware_id
        )

    def _cancel_disconnect(self, hardware_id: str) -> None:
        timer = self._disconnects.pop(hardware_id, None)
        if timer is not None:
            timer.cancel()

    def _disconnect(self, hardware_id: str) -> None:
        self._disconnects.pop(hardware_id, None)
        self._connected.discard(hardware_id)
        if hardware_id in self._missing_since_start:
            self._missing_since_start.discard(hardware_id)
            config = self.manager.hardware.get_hardware(hardware_id)
            if config is None or not config.disconnect_macro_at_start:
                return
        self._play(hardware_id, "disconnect")

    def _play(self, hardware_id: str, transition: Literal["connect", "disconnect"]) -> None:
        config = self.manager.hardware.get_hardware(hardware_id)
        if config is None:
            return
        macro_name = (
            config.connect_macro_name if transition == "connect" else config.disconnect_macro_name
        )
        log.info("Device %s (%s): %s", hardware_id, config.name, transition)
        self.manager.lifecycle_macros.device_transition(hardware_id, macro_name, transition)


def _write_handoff(state: JsonObject) -> None:
    try:
        CONNECTED_DEVICES_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONNECTED_DEVICES_PATH.write_text(json.dumps(state))
    except OSError as exc:
        log.warning("Failed to save connected devices for the next session: %s", exc)


def _take_handoff() -> JsonObject:
    try:
        age = time.time() - CONNECTED_DEVICES_PATH.stat().st_mtime
        state = json_object_or_empty(json.loads(CONNECTED_DEVICES_PATH.read_text()))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Ignoring unreadable connected devices from the last session: %s", exc)
        state, age = {}, 0.0
    with contextlib.suppress(OSError):
        CONNECTED_DEVICES_PATH.unlink()
    return state if 0 <= age <= HANDOFF_MAX_AGE_S else {}
