"""Paced dispatch of profile activation and deactivation macros."""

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


@dataclass(frozen=True, slots=True)
class LifecycleMacro:
    profile_name: str
    macro_name: str
    transition: Literal["activation", "deactivation"]


class LifecycleMacros:
    """Start transition macros in switch order without delaying the switch.

    A profile has at most one queued macro: switching back before it starts
    withdraws it, so the queue cannot grow or replay outdated transitions.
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
                self._enqueue(name, macro_name, "deactivation")
        for profile in active_profiles:
            if profile.name not in old_names:
                self._enqueue(profile.name, profile.activation_macro_name, "activation")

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
        profile_name: str,
        macro_name: str | None,
        transition: Literal["activation", "deactivation"],
    ) -> None:
        for queued in self._queue:
            if queued.profile_name == profile_name:
                self._queue.remove(queued)
                return
        if macro_name:
            self._queue.append(LifecycleMacro(profile_name, macro_name, transition))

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
                    data={"name": macro.macro_name, "allow_profile_actions": False},
                )
            )
        except OSError as exc:
            log.warning(
                "Failed to play %s macro '%s' for profile '%s': %s",
                macro.transition,
                macro.macro_name,
                macro.profile_name,
                exc,
            )
            return
        except Exception:
            log.exception(
                "Unexpected failure playing %s macro '%s' for profile '%s'",
                macro.transition,
                macro.macro_name,
                macro.profile_name,
            )
            return

        if result.status != "ok":
            log.warning(
                "Failed to play %s macro '%s' for profile '%s': %s",
                macro.transition,
                macro.macro_name,
                macro.profile_name,
                result.error or result.data or "playback failed",
            )
