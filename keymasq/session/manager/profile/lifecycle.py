"""Temporary activation tracking and activation notifications."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from keymasq.common.ipc import Command, CommandType
from keymasq.session.profile.types import ResolvedDeviceProfile

from ..common import JsonObject

if TYPE_CHECKING:
    from ..core import SessionManager

log = logging.getLogger("keymasq-session")
type ReevaluateProfiles = Callable[[str], Awaitable[None]]


async def set_profile_enabled(
    manager: "SessionManager",
    profile_name: str,
    enabled: bool | None,
    *,
    reevaluate: ReevaluateProfiles,
) -> JsonObject:
    """Persist profile enablement and reconcile its runtime activation state."""
    previous = manager.profiles.get_profile(profile_name)
    if previous is not None:
        # The write below is this session's own and is applied right here. Tell
        # the config watcher about that one file, so it neither answers with a
        # redundant full reload nor drops anyone else's edit.
        manager.expect_own_config_write(previous.path)
    previous_enabled = previous.config.enabled if previous is not None else None
    try:
        profile = await asyncio.to_thread(
            manager.profiles.set_profile_enabled,
            profile_name,
            enabled,
        )
    except BaseException:
        if previous is not None:
            manager.forget_own_config_write(previous.path)
        raise
    if previous is not None and (profile is None or previous_enabled == profile.enabled):
        # Nothing was written, so an edit to this file is someone else's.
        manager.forget_own_config_write(previous.path)

    if profile is None:
        manager.send_notification(
            "Keymasq: Profile Not Found",
            f"Profile '{profile_name}' was not found.",
        )
        return {
            "status": "error",
            "message": f"Profile '{profile_name}' not found",
        }

    if profile.enabled is False:
        await cancel_runtime_profile_activation(
            manager,
            profile.name,
            reevaluate=None,
        )

    if previous_enabled != profile.enabled:
        # The enabled flag is persisted config; clients must refresh their profile models.
        manager.broadcast_to_session_clients({"event": "config_reloaded", "status": "ok"})
    await reevaluate(f"profile {profile_name} enabled={profile.enabled}")
    return {
        "status": "ok",
        "profile_name": profile.name,
        "enabled": profile.enabled,
        "active_profiles": list(manager.profile_state.active_profile_names),
    }


async def cancel_runtime_profile_activation(
    manager: "SessionManager",
    profile_name: str,
    *,
    reevaluate: ReevaluateProfiles | None,
) -> bool:
    """Remove one temporary activation and cancel its daemon-side lifetime."""
    activation = manager.profile_state.runtime_profile_activations.pop(
        profile_name,
        None,
    )
    if activation is None:
        return False
    try:
        await manager.client.send_command(
            Command(
                command=CommandType.CANCEL_PROFILE_ACTIVATION,
                data={
                    "profile_name": profile_name,
                    "activation_id": activation.activation_id,
                },
            )
        )
    except OSError as exc:
        log.debug(
            "Failed to cancel runtime profile activation profile=%s activation=%s: %s",
            profile_name,
            activation.activation_id,
            exc,
        )
    except Exception:
        log.exception(
            "Unexpected failure cancelling runtime profile activation profile=%s activation=%s",
            profile_name,
            activation.activation_id,
        )
    if reevaluate is not None:
        await reevaluate(f"runtime profile activation cancelled {profile_name}")
    return True


def runtime_profile_names(manager: "SessionManager") -> list[str]:
    """Return temporary profile names in deterministic activation order."""
    return [
        activation.profile_name
        for activation in sorted(
            manager.profile_state.runtime_profile_activations.values(),
            key=lambda item: item.sequence,
        )
    ]


def maybe_notify_profile_activation(
    manager: "SessionManager",
    device_name: str,
    old_profile_names: list[str],
    resolved: ResolvedDeviceProfile,
) -> None:
    """Notify only when a requesting profile changes the active profile set."""
    if old_profile_names == resolved.active_profile_names:
        return
    if not resolved.notify_profiles:
        return
    profile_list = ", ".join(resolved.active_profile_names) or "passthrough"
    manager.send_notification("Profile Activated", f"{device_name}: {profile_list}")
