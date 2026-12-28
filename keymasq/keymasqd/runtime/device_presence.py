"""Report which configured devices are attached, whether or not they are grabbed.

DEVICE_CONNECTED and DEVICE_DISCONNECTED ask the session to refresh its grabs:
they are sent per interface, only for hardware it wants grabbed, and again after
wake or a reader failure. Presence has one state per configured device and only
changes when the device itself comes or goes.
"""

import asyncio
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from keymasq.common.coercion import json_list, json_object
from keymasq.common.devices import (
    is_keymasq_device_path,
    parse_hardware_model_id,
    primary_input_class,
)
from keymasq.common.ipc import CommandType
from keymasq.common.masking import MaskPhase
from keymasq.common.model.core import DeviceType
from keymasq.common.native_sources import is_native_backend
from keymasq.common.types import JsonObject
from keymasq.keymasqd.runtime import device_path_resolver

if TYPE_CHECKING:
    from keymasq.keymasqd.device_manager import DeviceManager
    from keymasq.keymasqd.runtime.topology import LiveInterfaceInfo

log = logging.getLogger("keymasqd.devices")

# Turning masking on or off can re-enumerate the device, so its nodes and even
# its USB device disappear while it stays plugged in.
REBINDING_PHASES = {MaskPhase.APPLYING, MaskPhase.ACQUIRING, MaskPhase.RESTORING}
RESERVED_PHASES = {MaskPhase.TRIAL, MaskPhase.MASKED, MaskPhase.RECOVERY_FAILED}


@dataclass(frozen=True)
class WatchedDevice:
    hardware_id: str
    interfaces: tuple[JsonObject, ...]


@dataclass(frozen=True)
class InterfaceClaim:
    """The live input node that stands for one configured interface."""

    path: str
    model_id: str = ""
    instance: str = ""
    syspath: str = ""

    def still_live(self, live: "LiveInterfaceInfo | None") -> bool:
        return (
            live is not None
            and live.hardware_id == self.model_id
            and not (self.instance and live.instance and self.instance != live.instance)
        )


type DeviceClaims = dict[int, InterfaceClaim]


@dataclass(frozen=True)
class PresenceInputs:
    """Runtime state copied on the event loop for the resolver thread."""

    watched: tuple[WatchedDevice, ...]
    snapshot: Mapping[str, "LiveInterfaceInfo"]
    claims: Mapping[str, DeviceClaims]
    grabbed: Mapping[str, Sequence[tuple[str, str]]] = field(
        default_factory=dict[str, Sequence[tuple[str, str]]]
    )
    desired: frozenset[str] = frozenset()
    masks: Sequence[JsonObject] = ()


@dataclass(frozen=True)
class PresenceResult:
    claims: dict[str, DeviceClaims]
    held: frozenset[str]


class DevicePresence:
    def __init__(self, manager: "DeviceManager") -> None:
        self.manager = manager
        self.mask_statuses: Callable[[], Sequence[JsonObject]] = tuple
        self._watched: tuple[WatchedDevice, ...] = ()
        self._result = PresenceResult({}, frozenset())
        self._watch_changed = False

    def watch(self, devices: object) -> None:
        watched = tuple(parse_watched_devices(devices))
        unchanged = set(map(_watch_key, self._watched)) & set(map(_watch_key, watched))
        unchanged_ids = {hardware_id for hardware_id, _interfaces in unchanged}
        self._watched = watched
        self._result = PresenceResult(
            {key: value for key, value in self._result.claims.items() if key in unchanged_ids},
            self._result.held & unchanged_ids,
        )
        self._watch_changed = True

    def clear(self) -> None:
        self._watched = ()
        self._result = PresenceResult({}, frozenset())
        self._watch_changed = False

    async def update(self, snapshot: Mapping[str, "LiveInterfaceInfo"], *, rescanned: bool) -> None:
        watch_changed = self._watch_changed
        if not watch_changed and not (self._watched and (rescanned or self._result.held)):
            return
        previous = self._result
        inputs = PresenceInputs(
            watched=self._watched,
            snapshot=snapshot,
            claims=previous.claims,
            grabbed={
                hardware_id: [
                    (str(device.interface_id or ""), str(device.resolved_event_path or ""))
                    for device in devices
                ]
                for hardware_id, devices in cast(
                    dict[str, list[Any]], self.manager.grabbed_devices
                ).items()
            },
            desired=frozenset(self.manager.grab_state.desired_grabs),
            masks=tuple(self.mask_statuses()),
        )
        result = await asyncio.to_thread(resolve_presence, inputs)
        if self._result is not previous:
            return  # The watch list changed meanwhile; the next poll resolves it.
        self._result = result
        self._watch_changed = False
        if not watch_changed and result.claims.keys() == previous.claims.keys():
            return
        if self.manager.broadcast_callback is not None:
            await self.manager.broadcast_callback(
                CommandType.DEVICE_PRESENCE,
                {
                    "watched": [device.hardware_id for device in inputs.watched],
                    "present": sorted(result.claims),
                },
            )


def parse_watched_devices(devices: object) -> list[WatchedDevice]:
    if not isinstance(devices, list):
        raise ValueError("watch_device_presence needs a list of devices")
    watched: dict[str, WatchedDevice] = {}
    for raw in cast(list[object], devices):
        item = json_object(raw)
        hardware_id = str((item or {}).get("hardware_id", "") or "").strip()
        if item is None or not hardware_id:
            raise ValueError("Every watched device needs a hardware_id")
        interfaces = [
            descriptor
            for value in json_list(item.get("interfaces"))
            if (descriptor := json_object(value)) is not None
        ]
        # A native source belongs to its evdev companion, so it only matters
        # for a device without one.
        evdev = [value for value in interfaces if not is_native_backend(value.get("backend"))]
        watched[hardware_id] = WatchedDevice(hardware_id, tuple(evdev or interfaces))
    return list(watched.values())


def _watch_key(device: WatchedDevice) -> tuple[str, str]:
    return device.hardware_id, repr(device.interfaces)


def resolve_presence(inputs: PresenceInputs, *, sys_root: str = "/sys") -> PresenceResult:
    """Match live interfaces to the watched devices, keeping earlier matches."""
    by_path = {info.path: info for info in inputs.snapshot.values()}
    live_claims: dict[str, DeviceClaims] = {}
    held: set[str] = set()
    for device in inputs.watched:
        previous = inputs.claims.get(device.hardware_id, {})
        live = {
            index: claim
            for index, claim in previous.items()
            if claim.still_live(by_path.get(claim.path))
        }
        live_claims[device.hardware_id] = live
        if not live and any(_masking_owns(claim, inputs.masks) for claim in previous.values()):
            held.add(device.hardware_id)
    claimed = {claim.path for claims in live_claims.values() for claim in claims.values()}

    # Identical models are told apart by who claims them first, as grabs do. A
    # device that masking is rebinding must get its own nodes back.
    def priority(device: WatchedDevice) -> int:
        if live_claims[device.hardware_id]:
            return 0
        if device.hardware_id in held:
            return 1
        return 2 if device.hardware_id in inputs.desired else 3

    for device in sorted(inputs.watched, key=priority):
        claims = live_claims[device.hardware_id]
        grabbed = {
            interface_id.lower(): path
            for interface_id, path in inputs.grabbed.get(device.hardware_id, ())
            if interface_id
        }
        for index, descriptor in enumerate(device.interfaces):
            if index in claims:
                continue
            available = {path: info for path, info in by_path.items() if path not in claimed}
            # Hiding a grabbed source can remove the symlink its config names.
            path = grabbed.get(str(descriptor.get("id", "") or "").lower(), "")
            if path not in available:
                others = {
                    (claim.model_id, _physical_parent(claim.syspath))
                    for hardware_id, other in live_claims.items()
                    if hardware_id != device.hardware_id
                    for claim in other.values()
                    if claim.syspath
                }
                path = _match_interface(device.hardware_id, descriptor, available, others, sys_root)
            if not path:
                continue
            info = available.get(path)
            claims[index] = InterfaceClaim(
                path=path,
                model_id=info.hardware_id if info is not None else "",
                instance=info.instance if info is not None else "",
                syspath=_input_syspath(path, sys_root),
            )
            claimed.add(path)

    held = {hardware_id for hardware_id in held if not live_claims[hardware_id]}
    return PresenceResult(
        claims={hardware_id: claims for hardware_id, claims in live_claims.items() if claims}
        | {hardware_id: inputs.claims[hardware_id] for hardware_id in held},
        held=frozenset(held),
    )


def _match_interface(
    hardware_id: str,
    descriptor: JsonObject,
    available: Mapping[str, "LiveInterfaceInfo"],
    others: set[tuple[str, str]],
    sys_root: str,
) -> str:
    configured_path = str(descriptor.get("path", "") or "").strip()
    model = parse_hardware_model_id(hardware_id)
    if not is_native_backend(descriptor.get("backend")) and not is_keymasq_device_path(
        configured_path
    ):
        real_path = os.path.realpath(configured_path) if configured_path else ""
        return next(
            (
                info.path
                for info in available.values()
                if (configured_path in {info.stable_path, info.path} or info.path == real_path)
                and parse_hardware_model_id(info.hardware_id) == model
            ),
            "",
        )

    candidates = dict(available)
    while resolved := device_path_resolver.resolve_evdev_interfaces(
        [descriptor],
        deps=_snapshot_resolver_deps(candidates),
        hardware_id=hardware_id,
        match_model_gamepads=True,
    ):
        path = resolved[0].path
        info = candidates.pop(path, None)
        if info is None:
            return path  # Native sources are not part of the evdev snapshot.
        if parse_hardware_model_id(info.hardware_id) != model:
            continue
        # The resolver falls back to another type with shared capabilities. For a
        # second identical pad, that would be the motion node of the first one.
        if (
            str(descriptor.get("type", "") or "other")
            in {
                DeviceType.OTHER.value,
                info.device_type,
            }
            or (info.hardware_id, _physical_parent(_input_syspath(path, sys_root))) not in others
        ):
            return path
    return ""


def _snapshot_resolver_deps(
    available: Mapping[str, "LiveInterfaceInfo"],
) -> device_path_resolver.DevicePathResolverDeps:
    def not_probed(path: str) -> device_path_resolver.InputDeviceLike:
        raise OSError(f"{path} is not in the topology snapshot")

    return device_path_resolver.DevicePathResolverDeps(
        device_paths_fn=lambda: list(available),
        device_input_fn=not_probed,
        detect_input_classes_fn=lambda _device: [],
        primary_input_class_fn=primary_input_class,
        resolve_stable_path_fn=lambda path: available[path].stable_path,
        cache=device_path_resolver.DeviceCache.of(
            device_path_resolver.CachedDeviceInfo(
                path=path,
                vendor_id=info.vendor_id,
                product_id=info.product_id,
                phys=info.phys,
                device_type=DeviceType(info.device_type or "other"),
                capabilities=set(info.capabilities),
                is_keymasq_output=False,
            )
            for path, info in available.items()
        ),
    )


def _input_syspath(path: str, sys_root: str) -> str:
    link = f"{sys_root}/class/input/{os.path.basename(path)}/device"
    return os.path.realpath(link) if os.path.exists(link) else ""


def _physical_parent(syspath: str) -> str:
    """Name the HID device or USB interface that registered this input node."""
    return str(Path(syspath).parent.parent) if syspath else ""


def _masking_owns(claim: InterfaceClaim, masks: Sequence[JsonObject]) -> bool:
    for mask in masks:
        attachment = str(mask.get("attachment_path", "") or "")
        if (
            not attachment
            or not claim.syspath
            or not Path(claim.syspath).is_relative_to(attachment)
        ):
            continue
        phase = mask.get("state")
        return phase in REBINDING_PHASES or (
            phase in RESERVED_PHASES and os.path.exists(attachment)
        )
    return False
