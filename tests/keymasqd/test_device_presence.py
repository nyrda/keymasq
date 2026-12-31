import asyncio
import logging
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from keymasq.common.ipc import CommandType
from keymasq.common.masking import MaskPhase
from keymasq.keymasqd.device_manager import DeviceManager, _topology_runtime_deps
from keymasq.keymasqd.runtime import device_presence, topology
from keymasq.keymasqd.runtime.topology import LiveInterfaceInfo

MODEL = "045e:028e"
SECOND = f"{MODEL}@2"
BY_ID = "/dev/input/by-id/usb-Pad-event-joystick"


def node(number: int, device_type: str = "gamepad", **changes: object) -> LiveInterfaceInfo:
    path = f"/dev/input/event{number}"
    info = LiveInterfaceInfo(
        hardware_id=MODEL,
        vendor_id="045e",
        product_id="028e",
        stable_path=path,
        path=path,
        interface_id="",
        device_type=device_type,
        capabilities=("abs_x", "btn_a"),
        instance=f"input{number}",
    )
    return replace(info, **changes)  # type: ignore[arg-type]


def interface(device_type: str = "gamepad", path: str = f"keymasq:{MODEL}") -> dict[str, object]:
    return {"id": device_type, "path": path, "type": device_type, "capabilities": ["abs_x"]}


class Harness:
    def __init__(self) -> None:
        self.manager = DeviceManager(topology_poll_s=0.05)
        self.manager.broadcast_callback = self._broadcast
        self.masks: list[dict[str, object]] = []
        self.manager.device_presence.mask_statuses = lambda: self.masks
        self.events: list[tuple[CommandType, dict]] = []

    async def _broadcast(self, event_type: CommandType, data: dict) -> None:
        self.events.append((event_type, data))

    async def watch(self, **devices: list[dict[str, object]]) -> None:
        names = {"first": MODEL, "second": SECOND}
        await self.manager.watch_device_presence(
            [{"hardware_id": names[key], "interfaces": value} for key, value in devices.items()]
        )

    async def scan(self, *nodes: LiveInterfaceInfo, rescanned: bool = True) -> list[list[str]]:
        self.events.clear()
        await self.manager.device_presence.update(
            {info.stable_path: info for info in nodes}, rescanned=rescanned
        )
        return self.reports()

    def reports(self) -> list[list[str]]:
        return [
            data["present"]
            for event_type, data in self.events
            if event_type == CommandType.DEVICE_PRESENCE
        ]


@pytest.fixture
def harness() -> Harness:
    return Harness()


async def test_ungrabbed_device_changes_with_its_first_and_last_interface(
    harness: Harness,
) -> None:
    await harness.watch(first=[interface(), interface("motion")])
    pad, motion = node(5), node(6, "motion")

    assert await harness.scan() == [[]]
    assert await harness.scan(pad) == [[MODEL]]
    assert await harness.scan(pad, motion) == []
    assert await harness.scan(motion) == []
    assert await harness.scan() == [[]]


async def test_reader_failure_does_not_report_the_device_again(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pad = node(5)
    snapshot = {pad.stable_path: pad}
    state = harness.manager.topology_state
    state.live_snapshot = dict(snapshot)
    state.reconciled_snapshot = dict(snapshot)
    harness.manager.grab_state.desired_grabs[MODEL] = None  # type: ignore[assignment]
    await harness.watch(first=[interface()])
    topology.request_reader_regrab(state, MODEL)
    monkeypatch.setattr(topology, "_scan_live_interfaces", AsyncMock(return_value=snapshot))

    task = asyncio.create_task(
        topology.topology_watch_loop(
            harness.manager,
            log=logging.getLogger("test"),
            deps=replace(_topology_runtime_deps(), fingerprint_fn=None),
        )
    )
    async with asyncio.timeout(5):
        while CommandType.DEVICE_CONNECTED not in [event for event, _data in harness.events]:
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert harness.reports() == [[MODEL]]


async def test_hiding_a_source_keeps_a_device_whose_link_disappears(harness: Harness) -> None:
    await harness.watch(first=[interface(path=BY_ID)])

    assert await harness.scan(node(5, stable_path=BY_ID)) == [[MODEL]]
    assert await harness.scan(node(5)) == []


async def test_grabbed_source_is_present_when_the_watch_starts_after_hiding(
    harness: Harness,
) -> None:
    harness.manager.grabbed_devices[MODEL] = [
        SimpleNamespace(interface_id="gamepad", resolved_event_path="/dev/input/event5")  # type: ignore[list-item]
    ]
    await harness.watch(first=[interface(path=BY_ID)])

    assert await harness.scan(node(5)) == [[MODEL]]


async def test_grab_that_is_not_released_yet_does_not_claim_another_model(
    harness: Harness,
) -> None:
    harness.manager.grabbed_devices[MODEL] = [
        SimpleNamespace(interface_id="gamepad", resolved_event_path="/dev/input/event5")  # type: ignore[list-item]
    ]
    await harness.watch(first=[interface()])
    await harness.scan(node(5))

    keyboard = node(5, "keyboard", hardware_id="cafe:0001", vendor_id="cafe", product_id="0001")
    assert await harness.scan(keyboard) == [[]]


async def test_stable_path_of_another_model_is_not_the_device(harness: Harness) -> None:
    await harness.watch(first=[interface(path=BY_ID)])
    other = node(5, stable_path=BY_ID, hardware_id="045e:02ea", product_id="02ea")

    assert await harness.scan(other) == [[]]


@pytest.mark.parametrize(
    ("phase", "attached", "expected"),
    [
        (MaskPhase.APPLYING, False, []),
        (MaskPhase.RESTORING, False, []),
        (MaskPhase.MASKED, True, []),
        (MaskPhase.MASKED, False, [[]]),
        (MaskPhase.RESTORED, True, [[]]),
    ],
)
async def test_masking_churn_is_told_apart_from_an_unplugged_device(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    phase: MaskPhase,
    attached: bool,
    expected: list[list[str]],
) -> None:
    attachment = tmp_path / "1-2"
    monkeypatch.setattr(
        device_presence, "_input_syspath", lambda _path, _root: f"{attachment}/input/input5"
    )
    if attached:
        attachment.mkdir()
    await harness.watch(first=[interface()])
    await harness.scan(node(5))
    harness.masks = [{"state": phase, "attachment_path": str(attachment)}]

    assert await harness.scan() == expected


async def test_device_missing_after_masking_ends_is_reported_without_a_new_scan(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(
        device_presence, "_input_syspath", lambda _path, _root: f"{tmp_path}/input/input5"
    )
    await harness.watch(first=[interface()])
    await harness.scan(node(5))
    harness.masks = [{"state": MaskPhase.RESTORING, "attachment_path": str(tmp_path)}]
    assert await harness.scan() == []

    harness.masks = [{"state": MaskPhase.RESTORED, "attachment_path": str(tmp_path)}]

    assert await harness.scan(rescanned=False) == [[]]


async def test_configured_type_may_differ_from_the_detected_one(harness: Harness) -> None:
    await harness.watch(first=[interface("keyboard")])

    assert await harness.scan(node(5)) == [[MODEL]]


async def test_identical_models_keep_the_pad_they_started_with(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pads = {5: "pad1", 6: "pad1", 7: "pad2", 8: "pad3"}
    monkeypatch.setattr(
        device_presence,
        "_input_syspath",
        lambda path, _root: f"/sys/devices/{pads[int(path[-1])]}/input/input{path[-1]}",
    )
    await harness.watch(first=[interface()], second=[interface()])

    assert await harness.scan(node(5), node(6, "motion")) == [[MODEL]]
    assert await harness.scan(node(5), node(7)) == [[MODEL, SECOND]]
    assert await harness.scan(node(7)) == [[SECOND]]
    assert await harness.scan(node(7), node(8)) == [[MODEL, SECOND]]


async def test_identical_model_goes_to_the_config_that_will_grab_it(harness: Harness) -> None:
    harness.manager.grab_state.desired_grabs[SECOND] = None  # type: ignore[assignment]
    await harness.watch(first=[interface()], second=[interface()])

    assert await harness.scan(node(5)) == [[SECOND]]


async def test_new_watch_list_reports_even_when_nothing_changed(harness: Harness) -> None:
    await harness.watch(first=[interface()])
    await harness.scan(node(5))
    await harness.watch(first=[interface()], second=[interface()])

    assert await harness.scan(node(5), rescanned=False) == [[MODEL]]
    assert harness.events[0][1]["watched"] == [MODEL, SECOND]
