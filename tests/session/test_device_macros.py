import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from keymasq.common.ipc import Command, CommandType, Response
from keymasq.common.model.core import DeviceType
from keymasq.common.model.hardware import EvdevDevice, HardwareConfig
from keymasq.session.manager import device_macros, events
from keymasq.session.manager.core import SessionManager
from keymasq.session.manager.profile import runtime_state

PAD = "045e:028e"
MOUSE = "046d:c08b"
DELAY_S = 0.1


@pytest.fixture(autouse=True)
def fast_delays(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(device_macros, "MIN_DISCONNECT_DELAY_S", DELAY_S)
    monkeypatch.setattr(device_macros, "SETTLING_DISCONNECT_DELAY_S", DELAY_S)
    monkeypatch.setattr(device_macros, "CONNECTED_DEVICES_PATH", tmp_path / "run" / "devices.json")


class Session:
    def __init__(self) -> None:
        self.manager = SessionManager()
        self.manager.connected = True
        self.manager.client.send_command = AsyncMock(side_effect=self._send)  # type: ignore[method-assign]
        self.played: list[str] = []
        self.commands: list[Command] = []

    async def _send(self, command: Command, **_kwargs: Any) -> Response:
        self.commands.append(command)
        if command.command == CommandType.MACRO_PLAY_BY_NAME:
            self.played.append(command.data["name"])
        return Response(status="ok", data={})

    def configure(self, hardware_id: str, connect: str | None, disconnect: str | None) -> None:
        vendor_id, product_id = hardware_id.split(":")
        self.manager.hardware.save_hardware(
            HardwareConfig(
                vendor_id=vendor_id,
                product_id=product_id,
                name=hardware_id,
                evdev_devices=[],
                buttons=[],
                connect_macro_name=connect,
                disconnect_macro_name=disconnect,
                disconnect_delay_s=0,
            )
        )

    async def report(self, *present: str) -> None:
        await events.handle_event(
            self.manager,
            CommandType.DEVICE_PRESENCE,
            {"watched": self.manager.hardware.list_hardware_ids(), "present": list(present)},
        )

    async def settle(self) -> list[str]:
        await asyncio.sleep(DELAY_S * 4)
        return self.played

    def watches(self) -> list[Command]:
        return [
            command
            for command in self.commands
            if command.command == CommandType.WATCH_DEVICE_PRESENCE
        ]


@pytest.fixture
def session() -> Session:
    created = Session()
    created.configure(PAD, "pad_on", "pad_off")
    return created


async def test_macros_play_at_session_start_and_after_the_disconnect_delay(
    session: Session,
) -> None:
    await session.manager.device_macros.sync_watch()

    await session.report(PAD)
    await session.report(PAD)
    assert await session.settle() == ["pad_on"]

    await session.report()
    assert session.played == ["pad_on"]
    assert await session.settle() == ["pad_on", "pad_off"]

    await session.report(PAD)
    assert await session.settle() == ["pad_on", "pad_off", "pad_on"]
    plays = [
        command.data
        for command in session.commands
        if command.command == CommandType.MACRO_PLAY_BY_NAME
    ]
    assert all(data["allow_profile_actions"] is True for data in plays)


async def test_return_within_the_delay_plays_neither_macro(session: Session) -> None:
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)
    await session.settle()

    await session.report()
    await session.report(PAD)

    assert await session.settle() == ["pad_on"]


async def test_device_that_left_while_no_session_ran_plays_its_disconnect_macro(
    session: Session,
) -> None:
    session.configure(MOUSE, "mouse_on", "mouse_off")
    config = session.manager.hardware.get_hardware(MOUSE)
    assert config is not None
    config.disconnect_macro_at_start = False
    await session.manager.device_macros.sync_watch()

    await session.report()
    assert session.played == []
    await session.report()

    assert await session.settle() == ["pad_off"]
    await session.report()
    assert await session.settle() == ["pad_off"]


async def test_device_that_connects_right_after_the_session_starts_plays_only_connect(
    session: Session,
) -> None:
    await session.manager.device_macros.sync_watch()
    await session.report()
    await session.report(PAD)

    assert await session.settle() == ["pad_on"]


@pytest.mark.parametrize("restart", [False, True])
async def test_daemon_loss_right_after_the_start_does_not_lose_the_disconnect_macro(
    session: Session, restart: bool
) -> None:
    await session.manager.device_macros.sync_watch()
    await session.report()
    await session.manager._handle_keymasqd_disconnect()
    if restart:
        await session.manager.device_macros.save_handoff()
        session = Session()
    session.manager.connected = True
    await session.manager.device_macros.sync_watch()
    await session.report()

    assert await session.settle() == ["pad_off"]


async def test_configured_delay_is_used_when_it_is_longer(session: Session) -> None:
    config = session.manager.hardware.get_hardware(PAD)
    assert config is not None
    config.disconnect_delay_s = 60
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)
    await session.report()

    assert await session.settle() == ["pad_on"]
    session.manager.device_macros.reset()


async def test_macro_assigned_to_a_connected_device_waits_for_the_next_connect() -> None:
    session = Session()
    session.configure(MOUSE, None, None)
    await session.manager.device_macros.sync_watch()
    assert session.watches() == []

    session.configure(MOUSE, "mouse_on", None)
    await session.manager.device_macros.sync_watch()
    await session.report(MOUSE)
    assert await session.settle() == []

    await session.report()
    await session.settle()
    await session.report(MOUSE)
    assert await session.settle() == ["mouse_on"]


async def test_reload_only_watches_again_when_hardware_changed(session: Session) -> None:
    await session.manager.device_macros.sync_watch()
    await session.manager.device_macros.sync_watch()
    assert len(session.watches()) == 1

    session.configure(PAD, None, None)
    await session.manager.device_macros.sync_watch()

    assert [bool(command.data["devices"]) for command in session.watches()] == [True, False]


async def test_event_device_without_an_id_is_watched(session: Session) -> None:
    config = session.manager.hardware.get_hardware(PAD)
    assert config is not None
    config.evdev_devices = [EvdevDevice(f"keymasq:{PAD}", DeviceType.GAMEPAD)]

    await session.manager.device_macros.sync_watch()

    [device] = session.watches()[0].data["devices"]
    assert [item["path"] for item in device["interfaces"]] == [f"keymasq:{PAD}"]


async def test_reload_while_a_session_starts_waits_for_the_last_connected_devices(
    session: Session,
) -> None:
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)
    await session.settle()
    await session.manager.device_macros.save_handoff()

    following = Session()
    macros = following.manager.device_macros
    await asyncio.gather(macros.sync_watch(), macros.sync_watch())

    assert len(following.watches()) == 1
    await following.report(PAD)
    assert await following.settle() == []


@pytest.mark.parametrize("restart", [False, True])
async def test_daemon_restart_only_plays_macros_for_real_changes(
    session: Session, restart: bool
) -> None:
    session.configure(MOUSE, "mouse_on", "mouse_off")
    await session.manager.device_macros.sync_watch()
    await session.report(PAD, MOUSE)
    assert await session.settle() == ["pad_on", "mouse_on"]

    await session.manager._handle_keymasqd_disconnect()
    if restart:
        await session.manager.device_macros.save_handoff()
        session = Session()
    else:
        session.manager.connected = True
        session.played.clear()
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)

    assert await session.settle() == ["mouse_off"]


@pytest.mark.parametrize(("stopping", "replayed"), [(False, []), (True, ["pad_on"])])
async def test_only_a_lost_daemon_carries_connected_devices_to_the_next_session(
    session: Session, monkeypatch: pytest.MonkeyPatch, stopping: bool, replayed: list[str]
) -> None:
    async def lose_daemon() -> None:
        await session.report(PAD)
        session.manager.running = not stopping

    manager = session.manager
    manager.running = True
    manager.restart_on_daemon_disconnect = True
    monkeypatch.setattr(manager.client, "connect", AsyncMock())
    monkeypatch.setattr(manager.client, "wait_disconnected", lose_daemon)
    await manager.connect_loop()

    following = Session()
    await following.manager.device_macros.sync_watch()
    await following.report(PAD)

    assert await following.settle() == replayed


async def test_session_started_later_ignores_an_old_handoff(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)
    await session.settle()
    await session.manager.device_macros.save_handoff()
    monkeypatch.setattr(device_macros, "HANDOFF_MAX_AGE_S", -1.0)

    later = Session()
    await later.manager.device_macros.sync_watch()
    await later.report(PAD)

    assert await later.settle() == ["pad_on"]


async def test_stopping_the_session_plays_no_disconnect_macro(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow_cleanup(_manager: SessionManager) -> None:
        await session.settle()

    monkeypatch.setattr(runtime_state, "cancel_all_grab_retries", slow_cleanup)
    await session.manager.device_macros.sync_watch()
    await session.report(PAD)
    await session.settle()
    await session.report()

    session.manager.running = True
    await session.manager.stop()

    assert await session.settle() == ["pad_on"]
