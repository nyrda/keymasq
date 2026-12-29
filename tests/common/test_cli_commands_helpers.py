import json
import socket
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from keymasq.cli import commands
from keymasq.cli.__main__ import main as cli_main


def test_profile_kind_variants() -> None:
    assert commands._profile_kind({"is_permanent": True, "window_rule_count": 99}) == "conditional"
    assert commands._profile_kind({"is_permanent": True, "window_rule_count": 0}) == "permanent"
    assert commands._profile_kind({"window_rule_count": 2}) == "conditional"
    assert commands._profile_kind({}) == "standard"


@pytest.fixture
def session_socket(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MagicMock:
    sock = MagicMock()
    sock.__enter__.return_value = sock
    socket_path = tmp_path / "session.sock"
    socket_path.touch()
    monkeypatch.setattr(commands, "SESSION_SOCKET_PATH", socket_path)
    monkeypatch.setattr(socket, "socket", lambda *_args: sock)
    return sock


@pytest.mark.parametrize("command", ["enable_profile", "disable_profile", "toggle_profile"])
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("json_output", [False, True])
@pytest.mark.parametrize("delivery", ["together", "separate", "fragmented"])
def test_profile_cli_waits_for_reply_after_events(
    session_socket: MagicMock,
    capsys: pytest.CaptureFixture[str],
    command: str,
    enabled: bool,
    json_output: bool,
    delivery: str,
) -> None:
    event = b'{"event":"profiles_changed","status":"ok","active_profiles":[]}\n'
    response = {"status": "ok", "enabled": enabled, "active_profiles": ["Base"]}
    reply = (json.dumps(response) + "\n").encode()
    stream = event + event + reply
    if delivery == "together":
        chunks = [stream]
    elif delivery == "separate":
        chunks = [event, event, reply]
    else:
        chunks = [stream[index : index + 1] for index in range(len(stream))]
    session_socket.recv.side_effect = chunks

    commands.set_profile_state_cli(command, "Gaming", json_output=json_output)

    output = capsys.readouterr().out
    if json_output:
        assert json.loads(output) == response
    else:
        state = "enabled" if enabled else "disabled"
        assert output == f"Gaming is now {state}\nActive profiles: Base\n"
    sent = session_socket.sendall.call_args.args[0]
    assert json.loads(sent) == {"command": command, "profile_name": "Gaming"}
    session_socket.__exit__.assert_called_once()


def test_profile_cli_reports_error_after_event(
    session_socket: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    session_socket.recv.side_effect = [
        b'{"event":"profiles_changed","status":"ok"}\n'
        b'{"status":"error","message":"Profile not found"}\n'
    ]

    with pytest.raises(SystemExit) as excinfo:
        commands.set_profile_state_cli("enable_profile", "missing")

    assert excinfo.value.code == 1
    assert capsys.readouterr().out == "Error: Profile not found\n"
    session_socket.__exit__.assert_called_once()


@pytest.mark.parametrize(
    "tail",
    [b"", b'{"status":"ok"}', b"not json\n", b"[]\n", b"\xff\n", TimeoutError()],
)
def test_session_request_without_complete_valid_reply(
    session_socket: MagicMock, tail: bytes | Exception
) -> None:
    session_socket.recv.side_effect = [b'{"event":"profiles_changed"}\n', tail, b""]

    assert commands._session_request({"command": "get_status"}) is None
    session_socket.__exit__.assert_called_once()


def test_session_request_event_stream_does_not_reset_deadline(
    session_socket: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(commands.time, "monotonic", MagicMock(side_effect=[0, 1, 2, 4, 5]))
    session_socket.recv.return_value = b'{"event":"profiles_changed","status":"ok"}\n'

    assert commands._session_request({"command": "get_status"}, timeout=5) is None

    assert session_socket.recv.call_count == 2
    assert [call.args[0] for call in session_socket.settimeout.call_args_list] == [5, 4, 3, 1]
    session_socket.__exit__.assert_called_once()


def test_session_request_sends_complete_json_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeSocket:
        def __init__(self, *_args: Any) -> None:
            self.timeout: float | None = None
            self.connected_to = ""
            self.sent = b""
            self.closed = False
            self.recv_chunks = [b'{"status":"ok"}\n']

        def __enter__(self) -> "FakeSocket":
            return self

        def __exit__(self, *_args: Any) -> None:
            self.close()

        def settimeout(self, timeout: float) -> None:
            self.timeout = timeout

        def connect(self, path: str) -> None:
            self.connected_to = path

        def sendall(self, data: bytes) -> None:
            self.sent += data

        def send(self, _data: bytes) -> int:
            raise AssertionError("partial-write-prone send() must not be used")

        def recv(self, _size: int) -> bytes:
            if not self.recv_chunks:
                return b""
            return self.recv_chunks.pop(0)

        def close(self) -> None:
            self.closed = True

    fake_socket = FakeSocket()
    socket_path = tmp_path / "session.sock"
    socket_path.touch()
    monkeypatch.setattr(commands, "SESSION_SOCKET_PATH", socket_path)
    monkeypatch.setattr(socket, "socket", lambda *_args: fake_socket)

    result = commands._session_request({"command": "create_macro", "events": ["x" * 8192]})

    assert result == {"status": "ok"}
    assert fake_socket.connected_to == str(socket_path)
    assert fake_socket.closed is True
    assert fake_socket.sent.endswith(b"\n")
    assert json.loads(fake_socket.sent.decode()) == {
        "command": "create_macro",
        "events": ["x" * 8192],
    }


def test_list_macros_cli_prints_macros(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {
            "status": "ok",
            "macros": [{"name": "combo", "duration_us": 150_000, "event_count": 4}],
        },
    )

    commands.list_macros_cli()

    out = capsys.readouterr().out
    assert "combo" in out
    assert "150ms" in out
    assert "4 events" in out


def test_list_macros_cli_json_prints_response(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {"status": "ok", "macros": [{"name": "combo"}]},
    )

    commands.list_macros_cli(json_output=True)

    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "ok", "macros": [{"name": "combo"}]}


def test_mpris_cli_sends_session_command(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.mpris_cli("play-pause")

    assert sent == [{"command": "mpris", "mpris_command": "play_pause"}]


def test_mpris_cli_json_prints_session_response(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok", "command": "next", "mpris": {"started": True}}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.mpris_cli("next", json_output=True)

    assert sent == [{"command": "mpris", "mpris_command": "next"}]
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "ok", "command": "next", "mpris": {"started": True}}


def test_mpris_cli_rejects_unknown_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_session_request", lambda payload: pytest.fail("sent request"))

    with pytest.raises(SystemExit) as excinfo:
        commands.mpris_cli("shuffle")

    assert excinfo.value.code == 1
    assert "unknown MPRIS command" in capsys.readouterr().out


def test_mpris_status_cli_prints_controller_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {
            "status": "ok",
            "mpris": {
                "started": True,
                "players": [
                    {
                        "service": "org.mpris.MediaPlayer2.firefox.instance_1_20",
                        "owner": ":1.20",
                        "playback_status": "Playing",
                        "playing": True,
                        "can_play": True,
                        "can_go_next": False,
                        "can_go_previous": False,
                        "track": {
                            "title": "Browser Video",
                            "artists": ["Example Channel"],
                            "album": None,
                        },
                    },
                    {
                        "service": "org.mpris.MediaPlayer2.spotify",
                        "owner": ":1.10",
                        "playback_status": "Playing",
                        "playing": True,
                        "can_play": True,
                        "can_go_next": True,
                        "can_go_previous": True,
                        "track": {
                            "title": "Song Title",
                            "artists": ["Artist Name"],
                            "album": "Album Name",
                        },
                    },
                ],
                "player_order": [":1.20", ":1.10"],
                "started_order": [":1.20", ":1.10"],
                "inactive_order": [],
            },
        },
    )

    commands.mpris_status_cli()

    out = capsys.readouterr().out
    assert "MPRIS: started" not in out
    assert "1. Firefox: Playing, active=yes" in out
    assert "current: Example Channel - Browser Video" in out
    assert "2. Spotify: Playing, active=yes" in out
    assert "current: Artist Name - Song Title (Album Name)" in out
    assert "play=yes, next=yes, previous=yes" in out
    assert "targets:" in out
    assert "play: 2. Spotify" in out
    assert "play-pause: pause 1. Firefox, 2. Spotify" in out
    assert "next: 2. Spotify" in out
    assert "previous: 2. Spotify" in out
    assert "routing order:" not in out
    assert "detected:" not in out
    assert "started:" not in out
    assert "inactive:" not in out
    assert ":1.10" not in out
    assert ":1.20" not in out


def test_mpris_status_cli_prints_resume_targets_when_nothing_is_playing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {
            "status": "ok",
            "mpris": {
                "started": True,
                "players": [
                    {
                        "service": "org.mpris.MediaPlayer2.firefox.instance_1_20",
                        "owner": ":1.20",
                        "playback_status": "Paused",
                        "playing": False,
                        "can_play": True,
                        "can_go_next": False,
                        "can_go_previous": False,
                    },
                    {
                        "service": "org.mpris.MediaPlayer2.spotify",
                        "owner": ":1.10",
                        "playback_status": "Paused",
                        "playing": False,
                        "can_play": True,
                        "can_go_next": True,
                        "can_go_previous": True,
                    },
                ],
                "player_order": [":1.20", ":1.10"],
                "started_order": [":1.20", ":1.10"],
                "inactive_order": [":1.20", ":1.10"],
            },
        },
    )

    commands.mpris_status_cli()

    out = capsys.readouterr().out
    assert "play: 2. Spotify" in out
    assert "play-pause: play 2. Spotify" in out
    assert "next: 2. Spotify" in out
    assert "previous: 2. Spotify" in out


def test_mpris_status_cli_prints_not_started_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {"status": "ok", "mpris": {"started": False, "players": []}},
    )

    commands.mpris_status_cli()

    out = capsys.readouterr().out
    assert "MPRIS: not started" in out
    assert "players: none" in out


def test_mpris_status_cli_json_prints_mpris_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok", "mpris": {"started": True, "players": []}}

    monkeypatch.setattr(
        commands,
        "_session_request",
        _session_request,
    )

    commands.mpris_status_cli(json_output=True)

    assert sent == [{"command": "mpris", "mpris_command": "status"}]
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "ok", "mpris": {"started": True, "players": []}}


def test_list_profiles_cli_prints_devices_without_profiles(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {
            "status": "ok",
            "profiles": [],
            "devices": [
                {
                    "hardware_id": "kbd",
                    "device_name": "Keyboard",
                    "active_profiles": [],
                    "mapping_count": 0,
                }
            ],
        },
    )

    commands.list_profiles_cli()

    out = capsys.readouterr().out
    assert "No profiles found" in out
    assert "Devices:" in out
    assert "kbd  Keyboard" in out
    assert "active: passthrough" in out


def test_create_macro_cli_sends_create_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.create_macro_cli("stored", ['{"events":[{"device_type":"keyboard","t_us":0}]}'])

    payload = sent[0]
    assert payload["command"] == "create_macro"
    macro = payload["macro"]
    assert isinstance(macro, dict)
    assert macro["name"] == "stored"
    assert macro["device_types"] == ["keyboard"]
    assert macro["events"] == [{"device_type": "keyboard", "t_us": 0}]


def test_create_macro_cli_rejects_non_object_event(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_session_request", lambda payload: pytest.fail("sent request"))

    with pytest.raises(SystemExit) as excinfo:
        commands.create_macro_cli(
            "stored",
            ['{"events":[{"device_type":"keyboard","t_us":0},"bad",{"t_us":1}]}'],
        )

    assert excinfo.value.code == 1
    assert "Error: macro JSON events[1] must be an object" in capsys.readouterr().out


def test_delete_macro_cli_sends_delete_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.delete_macro_cli("stored")

    assert sent == [{"command": "delete_macro", "name": "stored"}]


def test_status_cli_prints_runtime_summary(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {
            "status": "ok",
            "keymasqd_connected": True,
            "compositor_id": "gnome",
            "compositor_name": "GNOME Shell",
            "compositor_supported": True,
            "listener_active": True,
            "listener_name": "gnome",
            "recording_active": False,
            "macro_recording_allowed": False,
            "active_profiles": ["Base"],
            "devices": {
                "1234:5678": {
                    "device_name": "Example Keyboard",
                    "profiles": ["Base"],
                    "mapping_count": 2,
                }
            },
            "window": {"app_id": "firefox", "title": "Example"},
        },
    )

    commands.status_cli()

    out = capsys.readouterr().out
    assert "keymasqd: connected" in out
    assert "compositor: GNOME Shell (gnome)" in out
    assert "listener: active (gnome)" in out
    assert "macro recording: disabled by policy" in out
    assert "capture unlock" not in out
    assert "active profiles: Base" in out
    assert "Example Keyboard (1234:5678)" in out
    assert "window: firefox - Example" in out


def test_status_cli_json_prints_response(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        commands,
        "_session_request",
        lambda payload: {"status": "ok", "keymasqd_connected": False},
    )

    commands.status_cli(json_output=True)

    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "ok", "keymasqd_connected": False}


def test_set_diagnostics_cli_exits_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(commands, "_session_request", lambda payload: {"status": "error"})

    with pytest.raises(SystemExit) as excinfo:
        commands.set_diagnostics_cli(True, interval=3.0)

    assert excinfo.value.code == 1


def test_set_diagnostics_cli_sends_categories(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {
            "status": "ok",
            "data": {
                "enabled": True,
                "interval": 3.0,
                "categories": ["mainline", "combo", "macro"],
            },
        }

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.set_diagnostics_cli(True, interval=3.0, include=["combo", "macro"])

    assert sent == [
        {
            "command": "set_diagnostics",
            "enabled": True,
            "interval": 3.0,
            "categories": ["mainline", "combo", "macro"],
        }
    ]
    assert capsys.readouterr().out == (
        "Diagnostics enabled (interval=3.00s, categories=mainline, combo, macro)\n"
    )


def test_type_cli_compiles_and_sends_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.type_cli(["Hi"], speed=1.5)

    payload = sent[0]
    assert payload["command"] == "type_text"
    assert payload["text"] == "Hi"
    assert payload["speed"] == 1.5
    assert payload["use_unicode_input"] is True


def test_type_cli_sends_no_unicode_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.type_cli(["é"], use_unicode_input=False)

    assert sent[0]["command"] == "type_text"
    assert sent[0]["use_unicode_input"] is False


def test_type_cli_print_json_does_not_send(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_session_request", lambda payload: pytest.fail("sent request"))

    commands.type_cli(["Hi"], print_json=True)

    payload = json.loads(capsys.readouterr().out)
    assert payload["device_types"] == ["keyboard"]
    assert len(payload["events"]) > 0


def test_type_cli_print_json_infers_mouse_device_type(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_session_request", lambda payload: pytest.fail("sent request"))

    commands.type_cli(["<move:200:100>test"], print_json=True)

    payload = json.loads(capsys.readouterr().out)
    assert payload["device_types"] == ["mouse", "keyboard"]


@pytest.mark.parametrize("ordered", [False, True])
@pytest.mark.parametrize("wait", [False, True])
def test_cli_playback_ordering_is_independent_of_wait(monkeypatch, ordered, wait) -> None:
    sent = []

    def request(payload, requested_wait):
        sent.append((payload, requested_wait))
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_playback_request", request)
    commands.type_cli(["hello"], wait=wait, ordered=ordered)
    commands.play_macro_cli("hello", wait=wait, ordered=ordered)
    assert all(payload.get("ordered", False) == ordered for payload, _ in sent)
    assert all(requested_wait == wait for _, requested_wait in sent)


def test_type_cli_sends_layout_only_when_given(monkeypatch: pytest.MonkeyPatch) -> None:
    from keymasq.common import xkb

    if not xkb.is_available():
        pytest.skip("libxkbcommon unavailable")
    sent: list[dict[str, object]] = []

    def _session_request(payload: dict[str, object]) -> dict[str, object]:
        sent.append(payload)
        return {"status": "ok"}

    monkeypatch.setattr(commands, "_session_request", _session_request)

    commands.type_cli(["z"])
    commands.type_cli(["z"], layout=" de ")

    assert "layout" not in sent[0]
    assert sent[1]["layout"] == "de"


def test_type_cli_rejects_unknown_layout(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    from keymasq.common import xkb

    if not xkb.is_available():
        pytest.skip("libxkbcommon unavailable")
    monkeypatch.setattr(commands, "_session_request", lambda payload: {"status": "ok"})

    with pytest.raises(SystemExit) as excinfo:
        commands.type_cli(["z"], layout="nonsense")

    assert excinfo.value.code == 1
    assert "unknown keyboard layout 'nonsense'" in capsys.readouterr().out


def test_type_cli_print_json_compiles_for_layout(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    import evdev

    from keymasq.common import xkb

    if not xkb.is_available():
        pytest.skip("libxkbcommon unavailable")

    commands.type_cli(["z"], layout="de", print_json=True, down_ms=0, pause_ms=0)

    macro = json.loads(capsys.readouterr().out)
    assert macro["events"][0]["code"] == evdev.ecodes.KEY_Y


@pytest.mark.parametrize(
    ("arguments", "request_payload", "response", "output"),
    [
        (
            ["enable", "pad"],
            {"command": "set_virtual_device_enabled", "output_id": "pad", "enabled": True},
            {"status": "ok", "enabled": True},
            "pad is now enabled\n",
        ),
        (
            ["disable", "pad"],
            {"command": "set_virtual_device_enabled", "output_id": "pad", "enabled": False},
            {"status": "ok", "enabled": False},
            "pad is now disabled\n",
        ),
        (
            ["toggle", "pad"],
            {"command": "set_virtual_device_enabled", "output_id": "pad"},
            {"status": "ok", "enabled": False},
            "pad is now disabled\n",
        ),
        (
            ["count"],
            {"command": "get_virtual_gamepads"},
            {"status": "ok", "count": 1},
            "Standard virtual gamepads: 1\n",
        ),
        (
            ["count", "0"],
            {"command": "set_virtual_gamepads", "count": 0},
            {"status": "ok", "count": 0},
            "Standard virtual gamepads: 0\n",
        ),
    ],
)
def test_virtual_devices_cli_requests(
    session_socket: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    request_payload: dict[str, object],
    response: dict[str, object],
    output: str,
) -> None:
    session_socket.recv.side_effect = [(json.dumps(response) + "\n").encode()]
    monkeypatch.setattr("sys.argv", ["keymasq", "virtual-devices", *arguments])

    cli_main()

    assert json.loads(session_socket.sendall.call_args.args[0]) == request_payload
    assert capsys.readouterr().out == output


def test_virtual_devices_cli_lists_count_and_switch_state(
    session_socket: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = {
        "devices": [
            {"output_id": "pad", "template": "xbox-360"},
            {"output_id": "stick", "template": "logitech-extreme-3d-pro", "enabled": False},
        ]
    }
    session_socket.recv.side_effect = [
        (json.dumps({"status": "ok", "config": config}) + "\n").encode(),
        b'{"status":"ok","count":2}\n',
    ]
    monkeypatch.setattr("sys.argv", ["keymasq", "virtual-devices", "list"])

    cli_main()

    assert capsys.readouterr().out == (
        "Standard virtual gamepads: 2\n"
        "Custom virtual devices:\n"
        "  [on ] pad (template=xbox-360)\n"
        "  [off] stick (template=logitech-extreme-3d-pro)\n"
    )
