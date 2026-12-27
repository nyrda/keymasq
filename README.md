# Keymasq

[![Tests](https://github.com/nyrda/keymasq/actions/workflows/tests.yml/badge.svg)](https://github.com/nyrda/keymasq/actions/workflows/tests.yml)
[![Package](https://github.com/nyrda/keymasq/actions/workflows/package.yml/badge.svg)](https://github.com/nyrda/keymasq/actions/workflows/package.yml)

Keymasq is an input customization tool for Linux. Remap keyboards, mice, and
game controllers, from simple key swaps to complex setups:

- **Per-app profiles, superkeys, and combos.** Switch layers by focused window,
  give one key tap, hold, and double-tap roles, or trigger global hotkeys and
  rapidfire across devices.
- **Timeline macro editor.** Record keyboard, mouse, and gamepad input, then
  move, trim, and rescale actions like clips in a video editor.
- **Analog, gyro, and virtual controllers.** Map sticks, triggers, or gyro to
  mouse or gamepad output, or build custom virtual gamepads and flight sticks.
- **Hardware masking.** Hide the physical device from games and other apps so
  they only react to your remapped output.

Keymasq works at the evdev layer, below the compositor, so mappings do not
depend on desktop integration.

![Keymasq main window showing a mouse profile with mapped side buttons](docs/assets/screenshots/keymasq_profile.png)

You set things up in the GTK4 GUI. Keymasq stores the configuration as plain
TOML, so you can also edit it by hand or with scripts. The CLI switches
profiles, plays and types macros, and controls hardware masking.

## Features

- Remap keyboard, mouse, and game controller inputs, including mouse side
  buttons and vendor macro keys, without proprietary software
- Optional [hardware masking](docs/hardware-masking.md) for USB and Bluetooth
  devices, reapplied automatically after a reconnect or reboot
- Layered profiles that activate and deactivate based on the focused app or
  game, so work, desktop, and per-game bindings stay separate
- Run a macro or command when an app gains or loses focus
- Momentary layers with while-held, one-shot, action-count, and timeout modes
  for temporary WASD, HJKL, Home/End, or scroll navigation
- Superkeys that give one key several roles, such as tap for Escape and hold
  for Ctrl
- Combos as chords or multi-step sequences, across one or more devices
- Global hotkeys from those combos in any app, on X11 and Wayland
- Macro recording, timeline editing, playback, and looping, replayable from a
  key, a combo, or the CLI
- Rapidfire for autoclicker and auto-fire mappings
- Repeat Last Action, which re-runs your most recent input from a spare button
- Analog controls that route sticks, triggers, wheels, and axes to mouse,
  keyboard, or gamepad output
- Pointer movement per profile, to change mouse speed for one game or drive a
  stick or trigger from the mouse
- Rollover groups that let only one of several held keys drive a shared
  output, for example two keys on one stick axis
- Motion controls that map a PlayStation, Nintendo, or Steam controller's gyro
  or tilt to mouse movement or stick output, with guided calibration to cancel
  drift
- Custom virtual controllers built from a gamepad or flight stick template

## Macro timeline editor

Recorded input opens on a timeline, with separate tracks for keyboard, mouse,
and gamepad actions, and one for mouse movement, waits, and commands. A key
rectangle spans its own press and release.

Select a range to rescale its timing, for example 50% to play it twice as
fast. You can also insert, paste, and trim actions at an exact millisecond.

![Macro timeline editor with a time selection and timing tools](docs/assets/screenshots/macro_edit_selection_timing.png)

See [docs/macro-editor.md](docs/macro-editor.md) for the editor and
[docs/macros.md](docs/macros.md) for recording and playback.

## Desktop support

Keymasq supports X11 and Wayland, including GNOME, KDE Plasma, Hyprland,
Niri, Sway, COSMIC, and other wlroots compositors. On all of these, profiles
activate and deactivate based on the focused app or window title, with active
profiles layered together.

GNOME requires the Keymasq GNOME Shell extension for desktop
integration. The GUI guides you through setup.

Desktop actions such as switching workspaces or tiling windows vary
by desktop. See the [support matrix](docs/wayland.md) for details
and [GNOME setup](docs/gnome.md) for the extension.

## Quick start

Install the package for your distro, then
[start the services](#start-the-services). On systemd systems, the AppImage
installs Keymasq and starts the services for you.

### Arch Linux

```bash
yay -S keymasq
```

### Debian

Also works on Ubuntu, Linux Mint, Pop!_OS, PikaOS, and other
Debian/Ubuntu-based distros. Needs Debian 13, Ubuntu 26.04, or newer. On older
releases, use the [AppImage](#steamos--steam-deck).

```bash
curl -fsSL https://repo.keymasq.tools/gpg-key.asc \
  | sudo gpg --dearmor -o /etc/apt/keyrings/keymasq.gpg
echo "deb [signed-by=/etc/apt/keyrings/keymasq.gpg arch=all] https://repo.keymasq.tools/debian stable main" \
  | sudo tee /etc/apt/sources.list.d/keymasq.list
sudo apt update && sudo apt install keymasq
```

### Fedora

Install from COPR:

```bash
sudo dnf install dnf-plugins-core
sudo dnf copr enable nyrda/keymasq
sudo dnf install keymasq
```

### NixOS

Add the flake input:

```nix
inputs.keymasq.url = "github:nyrda/keymasq";
```

Then add `keymasq` to the arguments of your `outputs` function, and these
entries to the `modules` list of your system:

```nix
keymasq.nixosModules.default
{
  services.keymasq = {
    enable = true;
    installPackage = true;
  };
}
```

The module also sets up both services, so you can skip
[Start the services](#start-the-services). See
[docs/install.md](docs/install.md#nixos) for a complete flake.

### openSUSE

See [docs/install.md](docs/install.md) for the repository and the service setup.

### SteamOS / Steam Deck

For SteamOS and other distros without a native package, use the AppImage. It
installs itself. On systemd systems it also starts the services for you. On
non-systemd systems it installs the core files and writes instructions for
setting up the daemon under your service manager.

Download `Keymasq-*-x86_64.AppImage` from the
[releases page](https://github.com/nyrda/keymasq/releases), then:

```bash
chmod +x Keymasq-*-x86_64.AppImage
./Keymasq-*-x86_64.AppImage
```

Keymasq opens and offers to install itself. The installer asks for your
password. A stock Steam Deck has no user password yet, so set one first with
`passwd`. Later updates are offered in the GUI under **Install & Updates**.
To install from a terminal instead, run the AppImage with `--install`.

See [docs/steamos.md](docs/steamos.md) for details.

### Start the services

On systemd systems, start the daemon, start the session service, then launch
the GUI:

```bash
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
keymasq
```

On non-systemd systems, follow the service-manager instructions generated by
the AppImage installer.

`keymasqd` handles the hardware and runs as the `keymasq` system user, not as
root. `keymasq-session` runs as your normal user and handles your profiles and
window tracking. The GUI is for setup and the CLI is for scripts, and neither
has to stay open for your mappings to work.

Keymasq only remaps input while both services are active, so if you stop either
one, your devices behave as they did before. If a mapping goes wrong, stop
`keymasqd` (`sudo systemctl stop keymasqd` on systemd systems) to release every
device and remove any hardware masking. To cancel a stuck macro or held key, tap
`Ctrl+Alt+Esc` on a keyboard that Keymasq is remapping. See also
[how to uninstall](docs/install.md#uninstall).

## Configuration

You configure Keymasq mainly through the GTK4 GUI. It stores your configuration
as plain TOML in `~/.config/keymasq/`:

- `hardware/` stores per-device metadata
- `profiles/` stores global profiles with one or more device layers
- `superkeys/` stores reusable multi-action key definitions
- `analog_controls/` stores reusable stick and axis behavior
- `motion_controls/` stores reusable gyro and tilt behavior
- `virtual_devices.toml` stores custom virtual controllers
- `settings.toml` and `recording_settings.toml` store user preferences

The daemon keeps saved macros under `/var/lib/keymasq/macros/`. Use the GUI
or CLI to create and edit them. See [docs/hardware.md](docs/hardware.md) for
hardware configuration and [docs/profiles.md](docs/profiles.md) for the
profile format and merge rules.

## Security

- **No root daemon.** `keymasqd` runs as a dedicated `keymasq` system user, not
  as root, and has no Linux capabilities. Root is used only to install Keymasq
  and for short, bounded jobs that set up hardware access.
- **Isolated input access.** The GUI and CLI never open input devices. They talk
  to `keymasq-session`, which runs as your user and is the only part that talks
  to `keymasqd`. The daemon accepts one session at a time, so other local users
  cannot use it while yours is connected. Sandboxed apps cannot reach Keymasq by
  default.
- **No telemetry.** Keymasq sends no usage data. Installed from a package, it
  makes no internet connections of its own. The installed AppImage checks
  `repo.keymasq.tools` for updates when you open the GUI, normally once a day.
  You can turn that off under **Install & Updates**.
- **Local macro recording.** Recording runs only when you start it, shows a
  desktop notification, and stops at a time limit, 10 minutes by default.
  Recordings stay on your computer under `/var/lib/keymasq/`. To turn recording
  off, set `macro_recording_allowed = false` under `[recording_guard]` in
  `/etc/keymasq/security.toml`, then restart both services.

There are two limits to know about:

- Keymasq cannot protect your input from unsandboxed programs that run as your
  own user, because those can already change your Keymasq configuration.
- On a shared computer, set `daemon_allowed_uids` in
  `/etc/keymasq/security.toml`. Otherwise any regular user can claim the daemon
  while nobody else is using it.

See [docs/security.md](docs/security.md) for the full security model.

## Documentation

The full documentation is rendered at
[keymasq.tools](https://keymasq.tools/), and the sources are in
[docs/](docs/).

- [Getting started](docs/getting-started.md), your first remap
- [Installation guide](docs/install.md), every distro and the service setup
- [Profiles](docs/profiles.md) and [Actions](docs/actions.md), the core model
- [Game controller support](docs/gamepad.md), remapping, analog controls, and
  virtual gamepads
- [Motion controls](docs/motion-controls.md), gyro and tilt setup, calibration,
  and outputs
- [CLI reference](docs/cli.md)
- [Troubleshooting](docs/troubleshooting.md)

## Coming from Windows or macOS

If you are looking for a Linux version of one of these tools, this is what
Keymasq can do for you:

- **reWASD, DS4Windows, JoyToKey:** map a controller to the keyboard, the mouse,
  or a virtual gamepad, and use its gyro as a mouse or stick. See
  [game controllers](docs/gamepad.md).
- **Karabiner-Elements:** remap each keyboard on its own, per app, with separate
  tap and hold actions. See [superkeys](docs/superkeys.md).
- **X-Mouse Button Control:** give mouse buttons and the wheel different actions
  in each app. See [profiles](docs/profiles.md).
- **Logitech G HUB, Razer Synapse:** set up side buttons, macros, and mouse
  sensitivity for each app, with any brand. A button can also switch DPI or
  lighting through tools such as OpenRazer, ratbagd, or OpenRGB. See
  [pointer movement](docs/pointer-movement.md) and [actions](docs/actions.md).
- **AutoHotkey, TinyTask:** use global hotkeys, record macros, and run your own
  scripts from any key or button. See [macros](docs/macros.md) and
  [actions](docs/actions.md).
- **HidHide:** hide the physical controller from games. See
  [hardware masking](docs/hardware-masking.md).

Keymasq is not affiliated with these products.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) for
guidelines and [DEVELOPMENT.md](DEVELOPMENT.md) for the Nix-based development
environment.

## Support

Report bugs and ask questions in
[GitHub issues](https://github.com/nyrda/keymasq/issues).
[SUPPORT.md](SUPPORT.md) lists what to include in a report.

## License

MIT License. See [LICENSE](LICENSE).
