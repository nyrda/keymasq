from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from keymasq.common.model.hardware import HardwareConfig
from keymasq.session.hardware import HardwareManager


class Settings:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
        from keymasq.gui.widgets import connection_macros
        from keymasq.gui.widgets.device_tab import hardware_settings_dialog

        self.requests: list[dict[str, Any]] = []
        self.pending: list[tuple[Any, Any]] = []

        def request(payload, callback, *_args, **_kwargs) -> None:
            self.requests.append(payload)
            if payload["command"] == "list_macros":
                callback({"status": "ok", "macros": [{"name": "pad_on"}, {"name": "pad_off"}]})

        monkeypatch.setattr("keymasq.common.paths.HARDWARE_DIR", tmp_path)
        monkeypatch.setattr(connection_macros, "session_request_async", request)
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
    from gi.repository import Gtk

    labels = settings.group.connect_row.get_model()
    assert isinstance(labels, Gtk.StringList)
    assert [labels.get_string(index) for index in range(labels.get_n_items())] == [
        "None",
        "pad_off",
        "pad_on",
        "deleted_macro",
    ]
    assert settings.group.disconnect_row.get_selected() == 3
    assert settings.pending == []

    settings.group.connect_row.set_selected(2)
    settings.group.disconnect_row.set_selected(1)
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


def test_failed_save_restores_the_previous_choice(settings: Settings) -> None:
    settings.group.connect_row.set_selected(2)
    settings.finish_save(OSError("disk full"))

    assert settings.group.connect_row.get_selected() == 0
    assert settings.hardware.connect_macro_name is None
    assert "disk full" in settings.dialog._status_label.get_label()
    assert settings.reloads() == 0
