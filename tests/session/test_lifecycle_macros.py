import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from keymasq.common.ipc import Command, CommandType, Response
from keymasq.common.model.profiles import ProfileConfig
from keymasq.session.manager import events
from keymasq.session.manager.core import SessionManager
from keymasq.session.manager.profile import application, coordinator, lifecycle_macros
from keymasq.session.profile.types import ResolvedProfiles

LONG_GAP_S = 60.0


class Harness:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.manager = SessionManager()
        self.manager.connected = True
        self.profiles = {
            name: ProfileConfig(
                name=name,
                enabled=True,
                activation_macro_name=f"{name}_enter",
                deactivation_macro_name=f"{name}_leave",
            )
            for name in ("desktop", "game", "browser")
        }
        self.active: list[ProfileConfig] = []
        self.started: list[str] = []
        self.commands: list[Command] = []
        self.sent_at: list[float] = []
        self.acknowledged_at: list[float] = []
        self.acknowledge = asyncio.Event()
        self.acknowledge.set()
        self.update_combos = AsyncMock()

        self.manager.hardware.list_hardware_ids = Mock(return_value=[])
        self.manager.profiles.get_profile = lambda name: SimpleNamespace(  # type: ignore[assignment,return-value]
            config=self.profiles[name]
        )
        self.manager.profiles.resolve_active_profiles = Mock(
            side_effect=lambda *_args, **_kwargs: ResolvedProfiles(
                active_profiles=list(self.active), devices={}, combos=[]
            )
        )
        self.manager.client.send_command = AsyncMock(side_effect=self._send)
        monkeypatch.setattr(application, "update_combos", self.update_combos)

    async def _send(self, command: Command, **_kwargs: Any) -> Response:
        loop = asyncio.get_running_loop()
        if command.command == CommandType.MACRO_PLAY_BY_NAME:
            self.commands.append(command)
            self.sent_at.append(loop.time())
            self.started.append(str(command.data["name"]))
            await self.acknowledge.wait()
            await asyncio.sleep(0.01)
            self.acknowledged_at.append(loop.time())
        return Response(status="ok", data={})

    async def switch(self, *names: str) -> None:
        self.active = [self.profiles[name] for name in names]
        await asyncio.wait_for(coordinator.reevaluate_profiles(self.manager), 5)

    async def wait_started(self, *names: str) -> None:
        async with asyncio.timeout(5):
            while len(self.started) < len(names):
                await asyncio.sleep(0.001)
        assert self.started == list(names)


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    return Harness(monkeypatch)


@pytest.mark.asyncio
async def test_starts_are_ordered_and_spaced_within_and_between_switches(
    harness: Harness,
) -> None:
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    await harness.switch("game")
    await harness.switch("game")
    await harness.wait_started("desktop_enter", "desktop_leave", "game_enter")
    await harness.switch()
    await harness.wait_started("desktop_enter", "desktop_leave", "game_enter", "game_leave")

    gaps = [
        sent - acknowledged
        for sent, acknowledged in zip(harness.sent_at[1:], harness.acknowledged_at, strict=False)
    ]
    assert len(gaps) == 3
    assert min(gaps) >= lifecycle_macros.LIFECYCLE_MACRO_GAP_S
    assert all(command.data["allow_profile_actions"] is False for command in harness.commands)


@pytest.mark.asyncio
async def test_isolated_macro_starts_without_waiting_for_the_gap(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lifecycle_macros, "LIFECYCLE_MACRO_GAP_S", LONG_GAP_S)

    await harness.switch("desktop")

    await harness.wait_started("desktop_enter")
    await harness.manager.lifecycle_macros.stop()


@pytest.mark.asyncio
async def test_unacknowledged_macro_does_not_delay_the_next_switch(harness: Harness) -> None:
    harness.acknowledge.clear()
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")

    await harness.switch("game")

    assert harness.update_combos.await_count == 2
    assert harness.manager.profile_state.active_profile_names == ["game"]
    assert harness.started == ["desktop_enter"]
    await harness.manager.lifecycle_macros.stop()


@pytest.mark.asyncio
async def test_switching_back_withdraws_macros_that_have_not_started(harness: Harness) -> None:
    harness.acknowledge.clear()
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    for name in ("game", "desktop", "game", "browser"):
        await harness.switch(name)

    harness.acknowledge.set()

    await harness.wait_started("desktop_enter", "desktop_leave", "browser_enter")


@pytest.mark.asyncio
async def test_superseded_switch_keeps_the_transition_from_the_last_completed_one(
    harness: Harness,
) -> None:
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    applying = asyncio.Event()

    async def block(*_args: Any, **_kwargs: Any) -> None:
        applying.set()
        await asyncio.Event().wait()

    harness.update_combos.side_effect = block
    superseded = asyncio.create_task(harness.switch("game"))
    await asyncio.wait_for(applying.wait(), 5)
    harness.update_combos.side_effect = None
    await harness.switch("browser")
    await superseded

    await harness.wait_started("desktop_enter", "desktop_leave", "browser_enter")


@pytest.mark.asyncio
async def test_disconnect_drops_queued_macros_and_reconnect_activates_again(
    harness: Harness,
) -> None:
    harness.acknowledge.clear()
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    await harness.switch("game")

    await harness.manager._handle_keymasqd_disconnect()
    assert asyncio.all_tasks() == {asyncio.current_task()}
    harness.acknowledge.set()
    await harness.switch("browser")
    harness.manager.connected = True
    await harness.switch("browser")

    await harness.wait_started("desktop_enter", "browser_enter")


@pytest.mark.asyncio
async def test_stopping_all_macros_drops_queued_starts(harness: Harness) -> None:
    harness.acknowledge.clear()
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    await harness.switch("game")

    await events.handle_event(
        harness.manager, CommandType.MACRO_PLAYBACK_CANCELLED, {"cancelled": False}
    )
    harness.acknowledge.set()
    await harness.switch("browser")

    await harness.wait_started("desktop_enter", "game_leave", "browser_enter")


@pytest.mark.asyncio
async def test_session_stop_drops_queued_macros_and_ignores_late_switches(harness: Harness) -> None:
    manager = harness.manager
    manager.running = True
    manager.client.disconnect = AsyncMock()
    manager.dbus.disconnect = AsyncMock()
    harness.acknowledge.clear()
    await harness.switch("desktop")
    await harness.wait_started("desktop_enter")
    await harness.switch("game")

    await manager.stop()
    await harness.switch("browser")

    assert harness.started == ["desktop_enter"]
    assert asyncio.all_tasks() == {asyncio.current_task()}


@pytest.mark.asyncio
async def test_failed_macro_is_logged_and_does_not_block_the_next(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    send = harness._send

    async def fail_first(command: Command, **kwargs: Any) -> Response:
        if command.data["name"] == "desktop_enter":
            raise RuntimeError("macro bug")
        return await send(command, **kwargs)

    harness.manager.client.send_command = AsyncMock(side_effect=fail_first)
    with caplog.at_level("ERROR", logger="keymasq-session"):
        await harness.switch("desktop", "game")
        await harness.wait_started("game_enter")

    assert "Unexpected failure playing activation macro 'desktop_enter'" in caplog.text
    assert "macro bug" in caplog.text
