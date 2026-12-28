import logging
import os
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, cast

import evdev

from keymasq.common.devices import (
    canonical_gamepad_button_name,
    capability_names_from_capabilities,
    detect_input_classes,
    is_gamepad_button_name,
    is_keymasq_device_path,
    make_keymasq_device_path,
    parse_hardware_model_id,
    parse_keymasq_device_path,
    primary_input_class,
    resolve_stable_path,
)
from keymasq.common.model.core import DeviceType
from keymasq.common.native_sources import is_native_backend
from keymasq.common.types import JsonObject
from keymasq.common.virtual_devices import is_keymasq_output_phys
from keymasq.keymasqd.input_sources import discovery as native_discovery
from keymasq.keymasqd.input_sources.discovery import SOURCE_PREFIX
from keymasq.keymasqd.input_sources.types import Binding
from keymasq.keymasqd.permission_hints import (
    input_device_permission_message,
    is_permission_error,
)
from keymasq.keymasqd.runtime.adapters import DeviceInfo, close_device

log = logging.getLogger("keymasqd.device_path_resolver")


class InputDeviceLike(Protocol):
    path: str
    name: str | None

    @property
    def info(self) -> DeviceInfo: ...

    def input_props(self) -> Iterable[int]: ...

    def capabilities(self) -> Mapping[int, Sequence[object]]: ...


@dataclass(frozen=True)
class ResolvedInterface:
    path: str
    configured_path: str
    interface_id: str
    device_type: DeviceType
    capabilities: list[str]


@dataclass(frozen=True)
class _MatchScore:
    type_match: int
    phys_match: int
    cap_overlap: int


@dataclass(frozen=True)
class _Candidate:
    path: str
    order_path: str
    phys: str
    device_type: DeviceType
    capabilities: set[str]
    score: _MatchScore
    claimed: bool = False


@dataclass(frozen=True)
class CachedDeviceInfo:
    path: str
    vendor_id: str
    product_id: str
    phys: str
    device_type: DeviceType
    capabilities: set[str]
    is_keymasq_output: bool


@dataclass
class DeviceCache:
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _devices: dict[str, CachedDeviceInfo] = field(default_factory=dict)
    _complete: bool = False

    @classmethod
    def of(cls, devices: Iterable[CachedDeviceInfo]) -> "DeviceCache":
        return cls(_devices={device.path: device for device in devices}, _complete=True)

    def refresh_sync(
        self,
        *,
        device_paths_fn: Callable[[], list[str]],
        device_input_fn: Callable[[str], InputDeviceLike],
        detect_input_classes_fn: Callable[[InputDeviceLike], list[str]],
        primary_input_class_fn: Callable[[Iterable[str | DeviceType] | None], DeviceType],
    ) -> dict[str, CachedDeviceInfo]:
        devices: dict[str, CachedDeviceInfo] = {}
        complete = True
        for path in sorted(device_paths_fn()):
            cached = _probe_cached_device_info(
                path,
                device_input_fn=device_input_fn,
                detect_input_classes_fn=detect_input_classes_fn,
                primary_input_class_fn=primary_input_class_fn,
                skip_log_message="Skipping device path resolver cache entry %s: %s",
                unexpected_log_message=("Unexpected failure caching device path resolver entry %s"),
            )
            if cached is None:
                complete = False
            else:
                devices[path] = cached

        with self._lock:
            self._devices.clear()
            self._devices.update(devices)
            self._complete = complete
        return devices

    def snapshot(self) -> dict[str, CachedDeviceInfo]:
        with self._lock:
            return dict(self._devices)

    def clear(self) -> None:
        with self._lock:
            self._devices.clear()
            self._complete = False

    def is_complete(self) -> bool:
        with self._lock:
            return self._complete


@dataclass(frozen=True)
class DevicePathResolverDeps:
    device_paths_fn: Callable[[], list[str]]
    device_input_fn: Callable[[str], InputDeviceLike]
    detect_input_classes_fn: Callable[[InputDeviceLike], list[str]]
    primary_input_class_fn: Callable[[Iterable[str | DeviceType] | None], DeviceType]
    resolve_stable_path_fn: Callable[[str], str] | None = None
    cache: DeviceCache | None = None


_DEFAULT_CACHE = DeviceCache()


def device_matches_hardware_model(device: object, hardware_id: str | None) -> bool:
    """Check the opened input device, since a stable path can name another model."""
    model = parse_hardware_model_id(hardware_id)
    if model is None:
        return True  # Runtime reservations have no configured hardware model.
    info = getattr(device, "info", None)
    return (getattr(info, "vendor", None), getattr(info, "product", None)) == (
        int(model[0], 16),
        int(model[1], 16),
    )


def _probe_cached_device_info(
    path: str,
    *,
    device_input_fn: Callable[[str], InputDeviceLike],
    detect_input_classes_fn: Callable[[InputDeviceLike], list[str]],
    primary_input_class_fn: Callable[[Iterable[str | DeviceType] | None], DeviceType],
    skip_log_message: str,
    unexpected_log_message: str,
) -> CachedDeviceInfo | None:
    device: InputDeviceLike | None = None
    try:
        device = device_input_fn(path)
        info = device.info
        caps = device.capabilities()
        return CachedDeviceInfo(
            path=path,
            vendor_id=f"{info.vendor:04x}",
            product_id=f"{info.product:04x}",
            phys=str(getattr(device, "phys", "") or "").strip(),
            device_type=primary_input_class_fn(detect_input_classes_fn(device)),
            capabilities=_normalize_capability_names(capability_names_from_capabilities(caps)),
            is_keymasq_output=is_keymasq_output_phys(getattr(device, "phys", "")),
        )
    except OSError as exc:
        if is_permission_error(exc):
            log.warning(input_device_permission_message(skip_log_message), path, exc)
            return None
        log.debug(skip_log_message, path, exc)
        return None
    except Exception:
        log.exception(unexpected_log_message, path)
        return None
    finally:
        if device is not None:
            close_device(device)


def evdev_device_path_resolver_deps(
    device_input_fn: Callable[[str], InputDeviceLike],
) -> DevicePathResolverDeps:
    return DevicePathResolverDeps(
        device_paths_fn=cast(Callable[[], list[str]], evdev.list_devices),
        device_input_fn=device_input_fn,
        detect_input_classes_fn=cast(
            Callable[[InputDeviceLike], list[str]],
            detect_input_classes,
        ),
        primary_input_class_fn=primary_input_class,
        resolve_stable_path_fn=resolve_stable_path,
    )


def refresh_cached_devices_sync(
    *,
    device_paths_fn: Callable[[], list[str]],
    device_input_fn: Callable[[str], InputDeviceLike],
    detect_input_classes_fn: Callable[[InputDeviceLike], list[str]],
    primary_input_class_fn: Callable[[Iterable[str | DeviceType] | None], DeviceType],
) -> dict[str, CachedDeviceInfo]:
    return _DEFAULT_CACHE.refresh_sync(
        device_paths_fn=device_paths_fn,
        device_input_fn=device_input_fn,
        detect_input_classes_fn=detect_input_classes_fn,
        primary_input_class_fn=primary_input_class_fn,
    )


def clear_cached_devices() -> None:
    _DEFAULT_CACHE.clear()


def cached_devices_complete() -> bool:
    return _DEFAULT_CACHE.is_complete()


def interface_descriptors_from_paths(paths: list[str]) -> list[JsonObject]:
    return [
        {"path": str(path), "id": "", "type": "", "capabilities": []}
        for path in paths
        if str(path or "").strip()
    ]


def resolve_evdev_interfaces(
    interfaces: list[JsonObject],
    *,
    deps: DevicePathResolverDeps,
    hardware_id: str | None = None,
    excluded_paths: Iterable[str] | None = None,
    preferred_paths: Iterable[str] | None = None,
    match_model_gamepads: bool = False,
) -> list[ResolvedInterface]:
    resolved: list[ResolvedInterface] = []
    selected_paths: set[str] = set()
    normalized_excluded_paths = {
        path for value in excluded_paths or [] if (path := str(value or "").strip())
    }
    normalized_preferred_paths = {
        path for value in preferred_paths or [] if (path := str(value or "").strip())
    }

    # A native-only owner still owns its controller's evdev companions. Expand
    # claims before resolving any interface, including evdev-only requests.
    bindings = (
        native_discovery.discover_bindings()
        if any(is_native_backend(item.get("backend")) for item in interfaces)
        or any(
            path.startswith(SOURCE_PREFIX)
            for path in normalized_excluded_paths | normalized_preferred_paths
        )
        else []
    )
    for binding in bindings:
        if binding.path in normalized_excluded_paths:
            normalized_excluded_paths.update(binding.companions)
        if binding.path in normalized_preferred_paths:
            normalized_preferred_paths.update(binding.companions)

    # Compare event-node identities as well as the supplied aliases. Keep the
    # original paths for stable selectors and internal native source addresses.
    normalized_excluded_paths |= {os.path.realpath(path) for path in normalized_excluded_paths}
    normalized_preferred_paths |= {os.path.realpath(path) for path in normalized_preferred_paths}

    for descriptor in interfaces:
        if is_native_backend(descriptor.get("backend")):
            continue
        configured_path = str(descriptor.get("path", "") or "").strip()
        if not configured_path:
            continue
        interface_id = str(descriptor.get("id", "") or "").strip().lower()
        configured_type = _device_type(descriptor.get("type"))
        configured_phys = str(descriptor.get("phys", "") or "").strip()
        configured_caps = _capability_set(descriptor.get("capabilities"))

        resolution_path = configured_path
        resolution_phys = configured_phys
        model_path = _model_gamepad_path_for_hardware_id(
            hardware_id=hardware_id,
            configured_type=configured_type,
            enabled=match_model_gamepads,
        )
        if model_path is not None and _same_keymasq_model_path(configured_path, model_path):
            resolution_phys = ""
        if not is_keymasq_device_path(configured_path):
            if normalized_excluded_paths and _path_matches_resolved(
                configured_path,
                _candidate_order_path(configured_path, deps),
                normalized_excluded_paths,
            ):
                continue
            resolved.append(
                ResolvedInterface(
                    path=configured_path,
                    configured_path=configured_path,
                    interface_id=interface_id,
                    device_type=configured_type,
                    capabilities=sorted(configured_caps),
                )
            )
            selected_paths.add(configured_path)
            continue

        candidate = _resolve_keymasq_paths(
            resolution_path,
            configured_path=configured_path,
            configured_type=configured_type,
            configured_phys=resolution_phys,
            configured_caps=configured_caps,
            selected_paths=selected_paths,
            excluded_paths=normalized_excluded_paths,
            preferred_paths=normalized_preferred_paths,
            hardware_id=hardware_id,
            deps=deps,
        )
        if candidate is None:
            continue
        selected_paths.add(candidate.path)
        resolved.append(
            ResolvedInterface(
                path=candidate.path,
                configured_path=configured_path,
                interface_id=interface_id,
                device_type=configured_type,
                capabilities=sorted(configured_caps),
            )
        )
    return resolved + _resolve_native_interfaces(
        interfaces,
        resolved,
        bindings=bindings,
        match_model_gamepads=match_model_gamepads,
        deps=deps,
        hardware_id=hardware_id,
        excluded_paths=normalized_excluded_paths,
        preferred_paths=normalized_preferred_paths,
    )


def _resolve_native_interfaces(
    interfaces: list[JsonObject],
    resolved: list[ResolvedInterface],
    *,
    bindings: list[Binding],
    match_model_gamepads: bool,
    deps: DevicePathResolverDeps,
    hardware_id: str | None,
    excluded_paths: set[str],
    preferred_paths: set[str],
) -> list[ResolvedInterface]:
    from keymasq.keymasqd.input_sources.discovery import companion_binding

    native = [item for item in interfaces if is_native_backend(item.get("backend"))]
    if not native:
        return []
    result: list[ResolvedInterface] = []
    for descriptor in native:
        driver_id = str(descriptor.get("driver", ""))
        raw_anchor = descriptor.get("anchor")
        anchor = cast(JsonObject, raw_anchor) if isinstance(raw_anchor, dict) else None
        binding = None
        if anchor is not None and not is_native_backend(anchor.get("backend")):
            anchor_id = str(anchor.get("id", ""))
            matches = [item for item in resolved if item.interface_id == anchor_id]
            if not matches:
                matches = resolve_evdev_interfaces(
                    [anchor],
                    deps=deps,
                    hardware_id=hardware_id,
                    excluded_paths={
                        path for path in excluded_paths if not path.startswith(SOURCE_PREFIX)
                    },
                    preferred_paths={
                        path for path in preferred_paths if not path.startswith(SOURCE_PREFIX)
                    },
                    match_model_gamepads=match_model_gamepads,
                )
            if len(matches) == 1:
                binding = companion_binding(bindings, driver_id, matches[0].path)
        elif not descriptor.get("companion_of"):
            model = parse_hardware_model_id(hardware_id)
            candidates = [
                item
                for item in bindings
                if item.driver.id == driver_id
                and model == (f"{item.endpoint.vendor:04x}", f"{item.endpoint.product:04x}")
                and (not descriptor.get("phys") or item.endpoint.phys == descriptor["phys"])
                and item.path not in excluded_paths
            ]
            if len(candidates) == 1:
                binding = candidates[0]
        if (
            binding is None
            or binding.path in excluded_paths
            or any(item.path == binding.path for item in result)
        ):
            continue
        result.append(
            ResolvedInterface(
                path=binding.path,
                configured_path=str(descriptor.get("path", "")),
                interface_id=str(descriptor.get("id", "")),
                device_type=DeviceType.MOTION,
                capabilities=[],
            )
        )
    return result


def _resolve_keymasq_paths(
    resolution_path: str,
    *,
    configured_path: str,
    configured_type: DeviceType,
    configured_phys: str,
    configured_caps: set[str],
    selected_paths: set[str],
    excluded_paths: set[str],
    preferred_paths: set[str],
    hardware_id: str | None,
    deps: DevicePathResolverDeps,
) -> _Candidate | None:
    parsed = parse_keymasq_device_path(resolution_path)
    if parsed is None:
        return None
    vendor_id, product_id = parsed
    candidates: list[_Candidate] = []
    cached_devices = (deps.cache or _DEFAULT_CACHE).snapshot()
    for path in sorted(deps.device_paths_fn()):
        if path in selected_paths:
            continue
        cached = cached_devices.get(path)
        if cached is None and not cached_devices:
            cached = _probe_cached_device(path, deps)
        if cached is None or cached.is_keymasq_output:
            continue
        if cached.vendor_id != vendor_id or cached.product_id != product_id:
            continue
        type_match = configured_type != DeviceType.OTHER and cached.device_type == configured_type
        type_score = int(configured_type == DeviceType.OTHER or type_match)
        phys_score = int(bool(configured_phys) and cached.phys == configured_phys)
        cap_score = len(configured_caps & cached.capabilities)
        has_selector = (
            configured_type != DeviceType.OTHER or bool(configured_phys) or bool(configured_caps)
        )
        if has_selector and not (type_match or phys_score or cap_score):
            continue
        order_path = _candidate_order_path(path, deps)
        candidates.append(
            _Candidate(
                path=path,
                order_path=order_path,
                phys=cached.phys,
                device_type=cached.device_type,
                capabilities=cached.capabilities,
                score=_MatchScore(
                    type_match=type_score,
                    phys_match=phys_score,
                    cap_overlap=cap_score,
                ),
                claimed=_path_matches_resolved(
                    path,
                    order_path,
                    excluded_paths,
                ),
            )
        )

    if not candidates:
        return None
    candidates.sort(
        key=lambda candidate: (
            -candidate.score.type_match,
            -candidate.score.phys_match,
            -candidate.score.cap_overlap,
            candidate.order_path,
        )
    )
    available_candidates = [candidate for candidate in candidates if not candidate.claimed]
    if not available_candidates:
        log.info(
            "No unclaimed %s match from candidates %s",
            configured_path,
            [candidate.path for candidate in candidates],
        )
        return None
    preferred_candidate = next(
        (
            candidate
            for candidate in available_candidates
            if _path_matches_resolved(
                candidate.path,
                candidate.order_path,
                preferred_paths,
            )
        ),
        None,
    )
    if preferred_candidate is not None:
        return preferred_candidate
    best = available_candidates[0]
    if len(available_candidates) > 1 and available_candidates[1].score == best.score:
        log.warning(
            "Ambiguous %s match; using %s from candidates %s",
            configured_path,
            best.path,
            [candidate.path for candidate in available_candidates],
        )
    return best


def _model_gamepad_path_for_hardware_id(
    *,
    hardware_id: str | None,
    configured_type: DeviceType,
    enabled: bool,
) -> str | None:
    if not enabled or configured_type != DeviceType.GAMEPAD:
        return None

    model_ids = parse_hardware_model_id(hardware_id)
    if model_ids is None:
        return None

    vendor_id, product_id = model_ids
    return make_keymasq_device_path(vendor_id, product_id)


def _same_keymasq_model_path(path: str, model_path: str) -> bool:
    parsed_path = parse_keymasq_device_path(path)
    parsed_model = parse_keymasq_device_path(model_path)
    return parsed_path is not None and parsed_path == parsed_model


def _probe_cached_device(
    path: str,
    deps: DevicePathResolverDeps,
) -> CachedDeviceInfo | None:
    return _probe_cached_device_info(
        path,
        device_input_fn=deps.device_input_fn,
        detect_input_classes_fn=deps.detect_input_classes_fn,
        primary_input_class_fn=deps.primary_input_class_fn,
        skip_log_message="Skipping device path resolver probe for %s: %s",
        unexpected_log_message=("Unexpected failure probing device path resolver candidate %s"),
    )


def _path_matches_resolved(
    path: str,
    resolved_path: str,
    paths: set[str],
) -> bool:
    if not paths:
        return False
    return (
        path in paths
        or resolved_path in paths
        or os.path.realpath(path) in paths
        or os.path.realpath(resolved_path) in paths
    )


def _candidate_order_path(path: str, deps: DevicePathResolverDeps) -> str:
    if deps.resolve_stable_path_fn is None:
        return path
    try:
        return deps.resolve_stable_path_fn(path)
    except OSError as exc:
        log.debug("Unable to resolve stable path for candidate %s: %s", path, exc)
        return path
    except Exception:
        log.exception("Unexpected failure resolving stable path for candidate %s", path)
        return path


def _device_type(value: object) -> DeviceType:
    if isinstance(value, DeviceType):
        return value
    try:
        return DeviceType(str(value or "other"))
    except ValueError:
        return DeviceType.OTHER


def _capability_set(value: object) -> set[str]:
    if not isinstance(value, list):
        return set()
    items = cast(list[object], value)
    return _normalize_capability_names(str(item) for item in items)


def _normalize_capability_names(names: Iterable[object]) -> set[str]:
    normalized: set[str] = set()
    for item in names:
        name = str(item).strip().lower()
        if not name:
            continue
        normalized.add(name)
        if is_gamepad_button_name(name):
            normalized.add(canonical_gamepad_button_name(name))
    return normalized
