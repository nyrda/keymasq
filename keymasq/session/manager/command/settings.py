import asyncio
import logging
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from keymasq.common.coercion import coerce_int, coerce_str
from keymasq.common.ipc import Command, CommandType
from keymasq.common.keyboard_layouts import (
    keyboard_layout_choices,
    keyboard_layout_error,
    normalize_keyboard_layout_id,
)
from keymasq.common.settings import GlobalSettings
from keymasq.common.virtual_device_templates import (
    BUILTIN_VIRTUAL_DEVICE_TEMPLATES,
    VirtualDeviceConfig,
    VirtualDeviceConfigError,
    config_from_json,
    config_to_json,
    template_to_data,
)
from keymasq.common.virtual_devices import (
    MAX_VIRTUAL_GAMEPADS,
    MIN_VIRTUAL_GAMEPADS,
    clamp_virtual_gamepad_count,
    is_virtual_gamepad_output_id,
)
from keymasq.session.settings import save_global_settings, save_virtual_gamepad_count
from keymasq.session.virtual_devices import save_virtual_device_config

from ..common import JsonObject
from .common import daemon_unavailable_response, send_daemon_request

if TYPE_CHECKING:
    from ..core import SessionManager

log = logging.getLogger("keymasq-session")

DAEMON_PENDING_WARNING = "keymasqd is not connected. The change applies when it connects."


def _warn_persistence_failed(
    manager: "SessionManager",
    subject: str = "Virtual device settings",
) -> str:
    """Log the save failure, notify the user, and return the warning text.

    ``subject`` names what was applied, so a failed ``set_settings`` (gamepad
    count and keyboard layout) does not blame virtual devices alone.
    """
    warning = (
        f"{subject} were applied for this session but could not be saved. "
        "They may revert after Keymasq restarts."
    )
    log.exception("Failed to persist %s; keeping the runtime value", subject.lower())
    manager.send_notification("Keymasq Settings Warning", warning)
    return warning


async def handle_virtual_gamepad_commands(
    manager: "SessionManager",
    command: str,
    request: JsonObject,
) -> JsonObject | None:
    if command == "get_virtual_devices":
        return _virtual_devices_payload(manager)
    if command == "set_virtual_devices":
        return await _set_virtual_devices(manager, request)
    if command == "set_virtual_device_enabled":
        return await _set_virtual_device_enabled(manager, request)
    if command == "get_virtual_gamepads":
        return {
            "status": "ok",
            "count": int(manager.virtual_gamepad_count),
            "min_count": MIN_VIRTUAL_GAMEPADS,
            "max_count": MAX_VIRTUAL_GAMEPADS,
        }
    if command != "set_virtual_gamepads":
        return None
    async with manager.virtual_output_lock:
        return await _set_virtual_gamepads(manager, request)


async def _set_virtual_gamepads(
    manager: "SessionManager",
    request: JsonObject,
) -> JsonObject:
    count = clamp_virtual_gamepad_count(
        coerce_int(request.get("count"), manager.virtual_gamepad_count)
    )
    sent_to_daemon = manager.connected
    if sent_to_daemon:
        response = await send_daemon_request(
            manager,
            Command(
                command=CommandType.SET_VIRTUAL_GAMEPADS,
                data={
                    "count": count,
                    "virtual_devices": config_to_json(manager.virtual_device_config),
                },
            ),
        )
        if response is None:
            return daemon_unavailable_response()
        if response.status != "ok":
            return {"status": "error", "message": response.error or "daemon rejected count"}
        if isinstance(response.data, dict):
            data = cast(JsonObject, response.data)
            count = coerce_int(data.get("count"), count)
    persistence_warning = ""
    try:
        count = await asyncio.to_thread(save_virtual_gamepad_count, count)
    except OSError:
        persistence_warning = _warn_persistence_failed(manager)
    manager.virtual_gamepad_count = count
    manager.broadcast_to_session_clients(
        {"event": "virtual_gamepads_changed", "count": int(manager.virtual_gamepad_count)}
    )
    payload: JsonObject = {
        "status": "ok",
        "count": int(manager.virtual_gamepad_count),
        "min_count": MIN_VIRTUAL_GAMEPADS,
        "max_count": MAX_VIRTUAL_GAMEPADS,
    }
    if not sent_to_daemon:
        payload["warning"] = DAEMON_PENDING_WARNING
    if persistence_warning:
        payload["persisted"] = False
        payload["warning"] = persistence_warning
    return payload


async def handle_settings_commands(
    manager: "SessionManager",
    command: str,
    request: JsonObject,
) -> JsonObject | None:
    if command == "get_settings":
        return _settings_payload(manager)
    if command != "set_settings":
        return None
    async with manager.virtual_output_lock:
        return await _set_settings(manager, request)


async def _set_settings(
    manager: "SessionManager",
    request: JsonObject,
) -> JsonObject:
    count = clamp_virtual_gamepad_count(
        coerce_int(
            request.get("virtual_gamepad_count"),
            manager.virtual_gamepad_count,
        )
    )
    requested_layout = request.get("keyboard_layout", manager.keyboard_layout)
    layout = normalize_keyboard_layout_id(requested_layout)
    if layout != manager.keyboard_layout:
        # Only a newly chosen layout is validated. An unusable layout already in
        # settings.toml must not block unrelated changes such as the gamepad
        # count; it only stops type macros, which report the reason themselves.
        # The first check of a layout compiles it (tens of ms); keep it off the loop.
        layout_error = await asyncio.to_thread(keyboard_layout_error, layout)
        if layout_error is not None:
            payload = _settings_payload(manager)
            payload["status"] = "error"
            payload["message"] = f"keyboard layout {requested_layout!r} rejected: {layout_error}"
            return payload

    if manager.connected:
        response = await send_daemon_request(
            manager,
            Command(
                command=CommandType.SET_VIRTUAL_GAMEPADS,
                data={
                    "count": count,
                    "virtual_devices": config_to_json(manager.virtual_device_config),
                },
            ),
        )
        if response is None:
            payload = _settings_payload(manager)
            payload["status"] = "error"
            payload["message"] = "Daemon unavailable"
            return payload
        if response.status != "ok":
            payload = _settings_payload(manager)
            payload["status"] = "error"
            payload["message"] = response.error or "daemon rejected virtual gamepad count"
            return payload
        if isinstance(response.data, dict):
            data = cast(JsonObject, response.data)
            count = coerce_int(data.get("count"), count)

    persistence_warning = ""
    try:
        saved = await asyncio.to_thread(
            save_global_settings,
            GlobalSettings(
                virtual_gamepad_count=count,
                keyboard_layout=layout,
            ),
        )
        count = saved.virtual_gamepad_count
        layout = saved.keyboard_layout
    except OSError:
        persistence_warning = _warn_persistence_failed(manager, "Settings")
    manager.virtual_gamepad_count = count
    manager.keyboard_layout = layout
    payload = _settings_payload(manager)
    if persistence_warning:
        payload["persisted"] = False
        payload["warning"] = persistence_warning
    manager.broadcast_to_session_clients(
        {
            "event": "settings_changed",
            "virtual_gamepad_count": int(manager.virtual_gamepad_count),
            "keyboard_layout": manager.keyboard_layout,
        }
    )
    return payload


def _settings_payload(manager: "SessionManager") -> JsonObject:
    return {
        "status": "ok",
        "virtual_gamepad_count": int(manager.virtual_gamepad_count),
        "min_virtual_gamepad_count": MIN_VIRTUAL_GAMEPADS,
        "max_virtual_gamepad_count": MAX_VIRTUAL_GAMEPADS,
        "keyboard_layout": manager.keyboard_layout,
        "keyboard_layouts": [
            {"id": layout_id, "name": name} for layout_id, name in keyboard_layout_choices()
        ],
    }


def _virtual_devices_payload(manager: "SessionManager") -> JsonObject:
    return {
        "status": "ok",
        "config": config_to_json(manager.virtual_device_config),
        "builtin_templates": [
            template_to_data(template) for template in BUILTIN_VIRTUAL_DEVICE_TEMPLATES
        ],
    }


async def _set_virtual_devices(
    manager: "SessionManager",
    request: JsonObject,
) -> JsonObject:
    try:
        config = config_from_json(request.get("config", {}))
    except VirtualDeviceConfigError as exc:
        return {"status": "error", "message": str(exc)}
    async with manager.virtual_output_lock:
        return await _apply_virtual_device_config(manager, config)


async def _set_virtual_device_enabled(
    manager: "SessionManager",
    request: JsonObject,
) -> JsonObject:
    """Switch one custom output, or toggle it when the request has no ``enabled``."""
    output_id = coerce_str(request.get("output_id"), "").strip()
    requested = request.get("enabled")
    if requested is not None and not isinstance(requested, bool):
        return {"status": "error", "message": "enabled must be true or false"}
    if is_virtual_gamepad_output_id(output_id):
        return {
            "status": "error",
            "message": f"{output_id} is a standard virtual gamepad. Change the count instead.",
        }
    async with manager.virtual_output_lock:
        config = manager.virtual_device_config
        current = next((item for item in config.devices if item.output_id == output_id), None)
        if current is None:
            return {"status": "error", "message": f"Unknown virtual device: {output_id}"}
        enabled = not current.enabled if requested is None else requested
        payload = await _apply_virtual_device_config(
            manager,
            replace(
                config,
                devices=tuple(
                    replace(item, enabled=enabled) if item is current else item
                    for item in config.devices
                ),
            ),
        )
    if payload.get("status") == "ok":
        payload["output_id"] = output_id
        payload["enabled"] = enabled
    return payload


async def _apply_virtual_device_config(
    manager: "SessionManager",
    config: VirtualDeviceConfig,
) -> JsonObject:
    sent_to_daemon = manager.connected
    if sent_to_daemon:
        response = await send_daemon_request(
            manager,
            Command(
                command=CommandType.SET_VIRTUAL_GAMEPADS,
                data={
                    "count": int(manager.virtual_gamepad_count),
                    "virtual_devices": config_to_json(config),
                },
            ),
        )
        if response is None:
            return daemon_unavailable_response()
        if response.status != "ok":
            return {
                "status": "error",
                "message": response.error or "daemon rejected virtual device configuration",
            }

    persistence_warning = ""
    try:
        config = await asyncio.to_thread(save_virtual_device_config, config)
    except OSError:
        persistence_warning = _warn_persistence_failed(manager)
    manager.virtual_device_config = config
    payload = _virtual_devices_payload(manager)
    if not sent_to_daemon:
        payload["warning"] = DAEMON_PENDING_WARNING
    if persistence_warning:
        payload["persisted"] = False
        payload["warning"] = persistence_warning
    manager.broadcast_to_session_clients(
        {"event": "virtual_devices_changed", "config": config_to_json(config)}
    )
    return payload
