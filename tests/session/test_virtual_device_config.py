import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from keymasq.common.ipc import Response
from keymasq.common.security import PeerCredentials
from keymasq.common.virtual_device_templates import (
    VirtualDeviceConfig,
    VirtualDeviceInstance,
    config_from_json,
)


def test_virtual_device_config_persists(temp_config_dir) -> None:
    from keymasq.common.virtual_device_templates import virtual_device_config_from_toml
    from keymasq.session.virtual_devices import (
        load_virtual_device_config,
        save_virtual_device_config,
    )

    config = virtual_device_config_from_toml(
        {
            "devices": [
                {
                    "output_id": "flight-stick",
                    "template": "logitech-extreme-3d-pro",
                }
            ]
        }
    )

    assert save_virtual_device_config(config) == config
    assert load_virtual_device_config() == config
    text = (temp_config_dir / "virtual_devices.toml").read_text(encoding="utf-8")
    assert 'output_id = "flight-stick"' in text
    assert 'template = "logitech-extreme-3d-pro"' in text


def test_virtual_device_config_invalid_file_falls_back(
    temp_config_dir,
    caplog,
) -> None:
    from keymasq.session.virtual_devices import load_virtual_device_config

    (temp_config_dir / "virtual_devices.toml").write_text("devices = nope", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="keymasq-session.virtual-devices"):
        assert load_virtual_device_config() == VirtualDeviceConfig()
    assert "Failed to load virtual devices" in caplog.text


@pytest.fixture
def switch_manager(temp_config_dir):
    from keymasq.session.manager.core import SessionManager

    manager = SessionManager()
    manager.connected = True
    manager.client.send_command = AsyncMock(return_value=Response(status="ok", data={}))
    manager.virtual_device_config = VirtualDeviceConfig(
        devices=(
            VirtualDeviceInstance("one", "xbox-360", name="Named"),
            VirtualDeviceInstance("two", "xbox-360"),
        )
    )
    return manager


async def _switch(manager, output_id, **fields):
    return await manager._handle_session_request(
        {"command": "set_virtual_device_enabled", "output_id": output_id, **fields},
        PeerCredentials(pid=1, uid=1000, gid=1000),
        object(),
    )


@pytest.mark.asyncio
async def test_switch_applies_and_persists_only_the_named_output(switch_manager) -> None:
    from keymasq.session.virtual_devices import load_virtual_device_config

    for fields, expected in (
        ({"enabled": False}, False),
        ({"enabled": False}, False),
        ({}, True),
        ({}, False),
        ({"enabled": True}, True),
    ):
        result = await _switch(switch_manager, "one", **fields)
        assert result["status"] == "ok"
        assert result["enabled"] is expected
        saved = load_virtual_device_config()
        assert saved.devices == (
            VirtualDeviceInstance("one", "xbox-360", name="Named", enabled=expected),
            VirtualDeviceInstance("two", "xbox-360"),
        )
        sent = switch_manager.client.send_command.await_args.args[0]
        assert config_from_json(sent.data["virtual_devices"]) == saved


@pytest.mark.asyncio
async def test_concurrent_switches_keep_both_changes(switch_manager) -> None:
    async def send(_command, **_kwargs):
        await asyncio.sleep(0)
        return Response(status="ok", data={})

    switch_manager.client.send_command = send
    await asyncio.gather(
        _switch(switch_manager, "one", enabled=False),
        _switch(switch_manager, "two", enabled=False),
    )
    assert [item.enabled for item in switch_manager.virtual_device_config.devices] == [False, False]


@pytest.mark.asyncio
@pytest.mark.parametrize("other", ["set_virtual_gamepads", "set_settings", "sync"])
async def test_switch_during_another_update_reaches_the_daemon_last(switch_manager, other) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    applied = []

    async def send(command, **_kwargs):
        applied.append((command.data["count"], command.data["virtual_devices"]))
        if not started.is_set():
            started.set()
            await release.wait()
        return Response(status="ok", data={"count": command.data["count"]})

    switch_manager.client.send_command = send
    first = asyncio.create_task(_switch(switch_manager, "one", enabled=False))
    await started.wait()
    second = asyncio.create_task(
        switch_manager._sync_virtual_gamepads_to_daemon()
        if other == "sync"
        else switch_manager._handle_session_request(
            {"command": other, "count": 3, "virtual_gamepad_count": 3},
            PeerCredentials(pid=1, uid=1000, gid=1000),
            object(),
        )
    )
    for _ in range(5):
        await asyncio.sleep(0)
    release.set()
    await asyncio.gather(first, second)

    count, config = applied[-1]
    assert count == switch_manager.virtual_gamepad_count == (1 if other == "sync" else 3)
    assert config_from_json(config) == switch_manager.virtual_device_config
    assert not switch_manager.virtual_device_config.devices[0].enabled


@pytest.mark.asyncio
@pytest.mark.parametrize("connects_during_save", [False, True])
async def test_switch_without_daemon_saves_and_warns(
    switch_manager, monkeypatch, connects_during_save
) -> None:
    from keymasq.session.manager.command import settings
    from keymasq.session.virtual_devices import load_virtual_device_config

    save = settings.save_virtual_device_config

    def save_config(config):
        switch_manager.connected = connects_during_save
        return save(config)

    monkeypatch.setattr(settings, "save_virtual_device_config", save_config)
    switch_manager.connected = False
    result = await _switch(switch_manager, "one", enabled=False)
    assert result["status"] == "ok"
    assert "not connected" in str(result["warning"])
    assert not load_virtual_device_config().devices[0].enabled


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("output_id", "fields", "message"),
    [
        ("missing", {"enabled": True}, "Unknown virtual device: missing"),
        ("virtual-gamepad-1", {"enabled": False}, "Change the count"),
        ("one", {"enabled": "false"}, "true or false"),
    ],
)
async def test_invalid_switch_requests_change_nothing(
    switch_manager, output_id, fields, message
) -> None:
    before = switch_manager.virtual_device_config
    result = await _switch(switch_manager, output_id, **fields)
    assert result["status"] == "error"
    assert message in str(result["message"])
    assert switch_manager.virtual_device_config == before
    switch_manager.client.send_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_rejected_switch_keeps_the_saved_state(switch_manager, temp_config_dir) -> None:
    before = switch_manager.virtual_device_config
    switch_manager.client.send_command = AsyncMock(
        return_value=Response(status="error", error="no uinput")
    )
    assert await _switch(switch_manager, "one", enabled=False) == {
        "status": "error",
        "message": "no uinput",
    }
    assert switch_manager.virtual_device_config == before
    assert not (temp_config_dir / "virtual_devices.toml").exists()
