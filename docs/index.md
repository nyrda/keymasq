# Keymasq

Keymasq is an input customization tool for Linux. Remap keyboards, mice, and
game controllers, all configured in a GUI. Profiles are layered and can activate
when a given window has focus. It also has macros, superkeys, and combos. Use it
to build an autoclicker, game auto-fire, app-specific shortcuts, and multi-step
automation.

## Common use cases

- Build a Linux autoclicker with a rapidfire mouse mapping or a looped macro
- Create app-specific and game-specific profiles that activate by window
- Record and replay repeated workflows with macros
- Put tap, hold, double-tap, and one-to-many behavior on a single key with superkeys
- Trigger macros or shortcuts from cross-device combos like keyboard + mouse button

## Start here

- [Install](install.md) — package installs for Arch, Debian/Ubuntu, Fedora,
  Bazzite, openSUSE, and NixOS, an AppImage for SteamOS and other distros, plus
  a from-source path.
- [Getting Started](getting-started.md) — open Keymasq, add a device, and
  create your first remap after installing.
- [Hardware Configuration](hardware.md) — hardware IDs, event devices, source
  controls, and detection methods.
- [Hardware Presets](hardware-presets.md) — per-model control layouts that
  Add New Device uses for devices such as the Steam Deck.
- [Profiles](profiles.md) — the layered, window-aware profile model. The other
  features all attach to profiles.
- [Presets](presets.md) — fill a device layer in a profile from a reusable TOML
  preset without overwriting existing mappings.
- [Actions](actions.md) — what each mapping can do.
- [Examples](examples.md) — short recipes for common tasks.
- [Macros](macros.md) — create, record, and play input sequences, including autoclicker loops.

## User guide

- [Superkeys](superkeys.md) — one key fires multiple actions, or different actions for tap, hold, and double-tap.
- [Combos](combos.md) — trigger actions or superkeys from any input combination, even across devices.
- [Rollover groups](rollover.md) — let only one of several held keys drive its mapping, for example two keys on one stick axis.
- [Macros](macros.md) — creation, recording, triggers, and playback settings.
- [Macro timeline editor](macro-editor.md) — add actions, select and reuse sections, and adjust timing.
- [Gamepad](gamepad.md) — controller remapping, analog controls, and virtual gamepads.
- [Analog Controls](analog-controls.md) — reusable stick, trigger, and wheel behavior.
- [Motion Controls](motion-controls.md) — controller gyro setup, normalization, and outputs.
- [Pointer Movement](pointer-movement.md) — per-profile mouse speed factors and mouse-to-controller axes.
- [Device Inspector](device-inspector.md) — inspect final mappings, raw events,
  and configured analog inputs for one device.
- [Hardware masking](hardware-masking.md) — stop Steam and other apps from
  reading a physical device that Keymasq remaps.

## Desktop support

- [Wayland](wayland.md) — compositor integrations and fallbacks.
- [GNOME](gnome.md) — Shell bridge extension setup.
- [SteamOS](steamos.md) — the AppImage install on SteamOS and the Steam Deck.

## Reference

- [CLI](cli.md) — status, profiles, macros, typing, masking, and diagnostics
  from a terminal.
- [Security model](security.md) — daemon/session split, threat model,
  owner checks.
- [Troubleshooting](troubleshooting.md) — diagnostics for common problems.

---

Keymasq is MIT-licensed. The source is on
[GitHub](https://github.com/nyrda/keymasq).
