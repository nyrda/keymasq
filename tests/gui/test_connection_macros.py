from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from keymasq.common.model.hardware import HardwareConfig
from keymasq.session.hardware import HardwareManager


class Settings:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
        from keymasq.gui.widgets.device_tab import hardware_settings_dialog

        self.requests: list[dict[str, Any]] = []
        self.pending: list[tuple[Any, Any]] = []

        def request(payload, _callback) -> None:
            self.requests.append(payload)

        monkeypatch.setattr("keymasq.common.paths.HARDWARE_DIR", tmp_path)
        monkeypatch.setattr(hardware_settings_dialog, "session_request_async", request)
        monkeypatch.setattr(
            hardware_settings_dialog,
            "run_gui_task",
            lambda worker, callback: self.pending.append((worker, callback)),
        )
        self.hardware = HardwareConfig(
            vendor_id="1234",
            product_id="5678",
            name="Pad",
            evdev_devices=[],
            buttons=[],
            disconnect_macro_name="deleted_macro",
        )
        manager = HardwareManager()
        manager.save_hardware(self.hardware)
        self.dialog = hardware_settings_dialog.HardwareSettingsDialog(
            None,
            self.hardware,
            manager,
            Mock(),
            Mock(),
            Mock(),
            Mock(),
            Mock(return_value=(True, "")),
            Mock(),
            can_delete_profile_mappings=False,
        )
        self.group = self.dialog._connection_macros_group

    def finish_save(self, error: Exception | None = None) -> None:
        from keymasq.gui.session_client import GuiTaskResult

        worker, callback = self.pending.pop(0)
        callback(GuiTaskResult(error=error) if error else GuiTaskResult(value=worker()))

    def saved(self) -> tuple[str | None, str | None, int]:
        config = HardwareManager().get_hardware("1234:5678")
        assert config is not None
        return config.connect_macro_name, config.disconnect_macro_name, config.disconnect_delay_s

    def reloads(self) -> int:
        return sum(request["command"] == "reload" for request in self.requests)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Settings:
    return Settings(monkeypatch, tmp_path)


def test_changes_during_a_save_are_saved_before_the_session_reloads(settings: Settings) -> None:
    assert settings.group.disconnect_row.macro_name == "deleted_macro"
    assert settings.pending == []

    settings.group.connect_row._choose("pad_on")
    settings.group.disconnect_row._choose("pad_off")
    assert len(settings.pending) == 1
    settings.finish_save()
    assert settings.reloads() == 0
    settings.finish_save()

    assert settings.saved() == ("pad_on", "pad_off", 10)
    assert settings.reloads() == 1


def test_closing_the_dialog_saves_a_delay_that_just_changed(settings: Settings) -> None:
    settings.group.delay_row.set_value(45)
    assert settings.pending == []

    settings.dialog.emit("closed")
    settings.finish_save()

    assert settings.saved() == (None, "deleted_macro", 45)


def test_unfinished_saves_do_not_bring_deleted_hardware_back(settings: Settings) -> None:
    settings.group.connect_row._choose("pad_on")
    settings.group.delay_row.set_value(45)
    settings.dialog._hardware_manager.delete_hardware("1234:5678")

    settings.dialog.emit("closed")
    while settings.pending:
        settings.finish_save()

    assert HardwareManager().get_hardware("1234:5678") is None


def test_failed_save_restores_the_previous_choice(settings: Settings) -> None:
    settings.group.at_start_row.set_active(False)
    assert settings.hardware.disconnect_macro_at_start is False
    settings.finish_save(OSError("disk full"))

    assert settings.group.at_start_row.get_active() is True
    assert settings.hardware.disconnect_macro_at_start is True
    assert settings.pending == []
    assert "disk full" in settings.dialog._status_label.get_label()
    assert settings.reloads() == 0
