"""Paced dispatch of the macros that profile and device transitions start."""

import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from keymasq.common.ipc import Command, CommandType
from keymasq.common.model.profiles import ProfileConfig

if TYPE_CHECKING:
    from ..core import SessionManager

log = logging.getLogger("keymasq-session")

# Time for a shell to start and take a flock on a busy system. At 50 ms, up to
# 1 in 100 pairs of scripts still took the lock in the wrong order.
LIFECYCLE_MACRO_GAP_S = 0.1


type LifecycleOwner = Literal["profile", "device"]
type LifecycleTransition = Literal["activation", "deactivation", "connect", "disconnect"]


@dataclass(frozen=True, slots=True)
class LifecycleMacro:
    owner: LifecycleOwner
    owner_name: str
    macro_name: str
    transition: LifecycleTransition


class LifecycleMacros:
    """Start transition macros in order without delaying the transition.

    A profile or device has at most one queued macro: switching back before it
    starts withdraws it, so the queue cannot grow or replay outdated transitions.
    """

    def __init__(self, manager: "SessionManager") -> None:
        self.manager = manager
        self._active_names: list[str] = []
        self._queue: deque[LifecycleMacro] = deque()
        self._task: asyncio.Task[None] | None = None
        self._next_start = 0.0
        self._stopped = False

    def update(self, active_profiles: list[ProfileConfig]) -> None:
        """Queue macros for the transitions since the last completed switch."""
        if self._stopped or not self.manager.connected:
            return
        # Superseded switches never get here, so comparing against
        # profile_state.active_profile_names would lose their transitions.
        old_names = self._active_names
        self._active_names = [profile.name for profile in active_profiles]

        for name in old_names:
            if name not in self._active_names:
                profile = self.manager.profiles.get_profile(name)
                macro_name = profile.config.deactivation_macro_name if profile else None
                self._enqueue("profile", name, macro_name, "deactivation")
        for profile in active_profiles:
            if profile.name not in old_names:
                self._enqueue("profile", profile.name, profile.activation_macro_name, "activation")
        self._start_queue()

    def device_transition(
        self,
        hardware_id: str,
        macro_name: str | None,
        transition: Literal["connect", "disconnect"],
    ) -> None:
        if self._stopped or not self.manager.connected:
            return
        self._enqueue("device", hardware_id, macro_name, transition)
        self._start_queue()

    def _start_queue(self) -> None:
        if self._queue and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run(), name="keymasq-session:lifecycle-macros")

    def clear_queue(self) -> None:
        self._queue.clear()

    async def reset(self) -> None:
        """Forget daemon-owned state so a reconnect activates profiles again."""
        self._queue.clear()
        self._active_names = []
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def stop(self) -> None:
        """Drop queued macros and ignore switches that finish during shutdown."""
        self._stopped = True
        await self.reset()

    def _enqueue(
        self,
        owner: LifecycleOwner,
        owner_name: str,
        macro_name: str | None,
        transition: LifecycleTransition,
    ) -> None:
        for queued in self._queue:
            if (queued.owner, queued.owner_name) == (owner, owner_name):
                self._queue.remove(queued)
                return
        if macro_name:
            self._queue.append(LifecycleMacro(owner, owner_name, macro_name, transition))

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while self._queue:
            delay = self._next_start - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
                continue
            macro = self._queue.popleft()
            try:
                await self._play(macro)
            finally:
                # The daemon starts a macro before acknowledging it, so counting
                # from the acknowledgement keeps the gap between actual starts.
                # A cancelled request may have started one too.
                self._next_start = loop.time() + LIFECYCLE_MACRO_GAP_S

    async def _play(self, macro: LifecycleMacro) -> None:
        try:
            result = await self.manager.client.send_command(
                Command(
                    command=CommandType.MACRO_PLAY_BY_NAME,
                    data={
                        "name": macro.macro_name,
                        # A profile switch must not start itself again. Profile
                        # actions cannot connect a device, so there it is safe.
                        "allow_profile_actions": macro.owner == "device",
                    },
                )
            )
        except OSError as exc:
            log.warning(
                "Failed to play %s macro '%s' for %s '%s': %s",
                macro.transition,
                macro.macro_name,
                macro.owner,
                macro.owner_name,
                exc,
            )
            return
        except Exception:
            log.exception(
                "Unexpected failure playing %s macro '%s' for %s '%s'",
                macro.transition,
                macro.macro_name,
                macro.owner,
                macro.owner_name,
            )
            return

        if result.status != "ok":
            log.warning(
                "Failed to play %s macro '%s' for %s '%s': %s",
                macro.transition,
                macro.macro_name,
                macro.owner,
                macro.owner_name,
                result.error or result.data or "playback failed",
            )
