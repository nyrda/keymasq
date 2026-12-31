__all__ = [
    "KEYMASQ_USER",
    "KEYMASQ_GROUP",
    "SOCKET_PATH",
    "SESSION_SOCKET_PATH",
    "GNOME_BRIDGE_SOCKET_PATH",
    "CONNECTED_DEVICES_PATH",
    "CONFIG_DIR",
    "HARDWARE_DIR",
    "PROFILES_DIR",
    "SUPERKEYS_DIR",
    "SETTINGS_PATH",
    "ANALOG_CONTROLS_DIR",
    "MOTION_CONTROLS_DIR",
    "VIRTUAL_DEVICES_PATH",
    "PRESETS_DIR",
    "BUNDLED_PRESETS_DIR",
    "preset_search_dirs",
    "HARDWARE_PRESETS_DIR",
    "BUNDLED_HARDWARE_PRESETS_DIR",
    "hardware_preset_search_dirs",
    "STATE_DIR",
    "SECURITY_POLICY_PATH",
    "SLURP_PATH",
    "resolve_slurp_path",
]

import contextlib
import importlib
import logging
import os
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

KEYMASQ_USER = "keymasq"
KEYMASQ_GROUP = "keymasq"

RUN_DIR = Path("/run/keymasq")
SOCKET_PATH = RUN_DIR / "socket"
HANDOFF_SOCKET_PATH = RUN_DIR / "handoff"
STATE_DIR = Path("/var/lib/keymasq")
SECURITY_POLICY_PATH = Path("/etc/keymasq/security.toml")

XDG_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
SESSION_SOCKET_PATH = XDG_RUNTIME_DIR / "keymasq" / "session.sock"
GNOME_BRIDGE_SOCKET_PATH = XDG_RUNTIME_DIR / "keymasq" / "gnome-bridge.sock"
CONNECTED_DEVICES_PATH = XDG_RUNTIME_DIR / "keymasq" / "connected-devices.json"

XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
CONFIG_DIR = XDG_CONFIG_HOME / "keymasq"
HARDWARE_DIR = CONFIG_DIR / "hardware"
PROFILES_DIR = CONFIG_DIR / "profiles"
SUPERKEYS_DIR = CONFIG_DIR / "superkeys"
SETTINGS_PATH = CONFIG_DIR / "settings.toml"
ANALOG_CONTROLS_DIR = CONFIG_DIR / "analog_controls"
MOTION_CONTROLS_DIR = CONFIG_DIR / "motion_controls"
VIRTUAL_DEVICES_PATH = CONFIG_DIR / "virtual_devices.toml"
PRESETS_DIR = CONFIG_DIR / "presets"
BUNDLED_PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
HARDWARE_PRESETS_DIR = CONFIG_DIR / "hardware_presets"
BUNDLED_HARDWARE_PRESETS_DIR = Path(__file__).resolve().parent.parent / "hardware_presets"

_build_slurp_path = "/usr/bin/slurp"
_build_libxkbcommon_path = ""
with contextlib.suppress(ImportError, AttributeError):
    build_paths = importlib.import_module("keymasq.common.build_paths")
    _build_slurp_path = str(getattr(build_paths, "SLURP_PATH", _build_slurp_path))
    _build_libxkbcommon_path = str(getattr(build_paths, "LIBXKBCOMMON_PATH", ""))

SLURP_PATH = Path(_build_slurp_path)
SLURP_FALLBACK_PATHS = (
    Path("/usr/bin/slurp"),
    Path("/run/current-system/sw/bin/slurp"),
)
# Empty means "let the dynamic loader find libxkbcommon by name".
LIBXKBCOMMON_PATH = Path(_build_libxkbcommon_path) if _build_libxkbcommon_path else None


def ensure_config_dirs() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    HARDWARE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    SUPERKEYS_DIR.mkdir(parents=True, exist_ok=True)
    ANALOG_CONTROLS_DIR.mkdir(parents=True, exist_ok=True)
    MOTION_CONTROLS_DIR.mkdir(parents=True, exist_ok=True)


def _layered_search_dirs(bundled_dir: Path, name: str, user_dir: Path) -> list[Path]:
    data_dirs = [
        Path(entry)
        for entry in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        if entry.startswith("/")
    ]
    return [
        bundled_dir,
        *(data_dir / "keymasq" / name for data_dir in reversed(data_dirs)),
        user_dir,
    ]


def preset_search_dirs() -> list[Path]:
    """Return preset directories from lowest to highest priority."""
    return _layered_search_dirs(BUNDLED_PRESETS_DIR, "presets", PRESETS_DIR)


def hardware_preset_search_dirs() -> list[Path]:
    """Return hardware preset directories from lowest to highest priority."""
    return _layered_search_dirs(
        BUNDLED_HARDWARE_PRESETS_DIR,
        "hardware_presets",
        HARDWARE_PRESETS_DIR,
    )


def ensure_session_socket_dir() -> None:
    session_dir = SESSION_SOCKET_PATH.parent
    session_dir.mkdir(parents=True, exist_ok=True)
    try:
        session_dir.chmod(0o700)
    except OSError:
        log.warning("Failed to set session socket directory permissions to 0o700: %s", session_dir)


def resolve_slurp_path() -> str | None:
    env_slurp_path = os.environ.get("SLURP_PATH")
    if env_slurp_path is not None:
        if env_slurp_path == "":
            return None
        env_path = Path(env_slurp_path)
        if env_path.is_file() and os.access(env_path, os.X_OK):
            return str(env_path)
        return None

    candidates: list[Path] = []
    appdir = os.environ.get("APPDIR")
    if appdir:
        candidates.append(Path(appdir) / "bin" / "slurp")
    candidates.extend((SLURP_PATH, *SLURP_FALLBACK_PATHS))
    path_slurp = shutil.which("slurp")
    if path_slurp:
        candidates.append(Path(path_slurp))

    seen: set[str] = set()
    for candidate in candidates:
        candidate_str = str(candidate)
        if candidate_str in seen:
            continue
        seen.add(candidate_str)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate_str
    return None
