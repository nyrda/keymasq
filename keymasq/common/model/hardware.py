"""Physical device and hardware configuration models."""

from dataclasses import dataclass, field

from keymasq.common.model.core import DeviceType
from keymasq.common.model.motion import MotionSensorDefinition

DEFAULT_DISCONNECT_DELAY_S = 10
MAX_DISCONNECT_DELAY_S = 3600


@dataclass
class EvdevDevice:
    path: str
    device_type: DeviceType
    id: str | None = None
    phys: str | None = None
    capabilities: list[str] = field(default_factory=list)


@dataclass
class NativeInputSource:
    """A bundled driver's logical source, optionally paired with an evdev interface."""

    id: str
    driver: str
    companion_of: str | None = None
    phys: str | None = None
    enabled: bool = True
    backend: str = "hidraw"

    @property
    def path(self) -> str:
        return f"keymasq-source:{self.id}"


@dataclass
class ButtonDefinition:
    id: str
    label: str
    evdev: str
    evdev_code: int | None = None
    evdev_value: int | None = None
    source: str | None = None
    zone: str | None = None
    row: int | None = None
    col: int | None = None
    type: str | None = None


@dataclass
class AnalogAxisDefinition:
    role: str
    evdev: str
    evdev_code: int | None = None
    minimum: int | None = None
    maximum: int | None = None
    center: int | None = None
    rest: int | None = None
    invert: bool = False


@dataclass
class AnalogInputDefinition:
    id: str
    label: str
    type: str
    source: str | None = None
    axes: list[AnalogAxisDefinition] = field(default_factory=list)


@dataclass
class HardwareConfig:
    vendor_id: str
    product_id: str
    name: str
    evdev_devices: list[EvdevDevice]
    buttons: list[ButtonDefinition]
    analog_inputs: list[AnalogInputDefinition] = field(default_factory=list)
    motion_sensors: list[MotionSensorDefinition] = field(default_factory=list)
    image: str | None = None
    id: str | None = None
    input_sources: list[NativeInputSource] = field(default_factory=list)
    default_output: str = "passthrough"
    masking_devices: list[str] = field(default_factory=list)
    connect_macro_name: str | None = None
    disconnect_macro_name: str | None = None
    disconnect_delay_s: int = DEFAULT_DISCONNECT_DELAY_S
    disconnect_macro_at_start: bool = True

    @property
    def hardware_id(self) -> str:
        return self.id or f"{self.vendor_id}:{self.product_id}"

    @property
    def model_id(self) -> str:
        return f"{self.vendor_id}:{self.product_id}"


@dataclass
class DeviceInfo:
    path: str
    name: str
    vendor_id: str
    product_id: str
    capabilities: list[str]
    device_type: DeviceType
