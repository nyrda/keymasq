"""Display names of the supported compositors, by compositor ID."""

COMPOSITOR_NAMES: dict[str, str] = {
    "hyprland": "Hyprland",
    "niri": "Niri",
    "sway": "Sway",
    "kde": "KDE Plasma",
    "gnome": "GNOME",
    "cosmic": "COSMIC",
    "wayland": "Wayland",
    "wayland-layer-shell": "Wayland Layer Shell",
    "gamescope": "Gamescope",
    "x11": "X11",
}


def get_compositor_name(compositor_id: str | None) -> str:
    if not compositor_id:
        return "Unknown"
    return COMPOSITOR_NAMES.get(compositor_id, compositor_id.title())
