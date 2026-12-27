# Installation guide

Pick your distribution below. Keymasq runs as two services. One is a system
daemon that accesses input devices. It runs as a dedicated `keymasq` system user,
not as root, and has no Linux capabilities. The other is a per-user service that
manages your profiles, window tracking, and GUI requests.

## 1. Package installs (recommended)

### Arch Linux

Install from the AUR:

```bash
yay -S keymasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

### Arch Linux (build from checkout)

Build from a checkout and install with pacman. The repo-root `PKGBUILD` is
intended for this flow and packages the current worktree directly:

```bash
git clone https://github.com/nyrda/keymasq.git
cd keymasq
makepkg -sif
```

Then enable services:

```bash
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

### Debian / Ubuntu / Linux Mint

The package needs Python 3.13, so it supports Debian 13, Ubuntu 26.04, Linux
Mint 27, and newer releases. On Ubuntu 24.04 and distros based on it, such as
Linux Mint 22 and Zorin OS 18, use the AppImage instead.

Add the Keymasq repository and install:

```bash
curl -fsSL https://repo.keymasq.tools/gpg-key.asc \
  | sudo gpg --dearmor -o /etc/apt/keyrings/keymasq.gpg
echo "deb [signed-by=/etc/apt/keyrings/keymasq.gpg arch=all] https://repo.keymasq.tools/debian stable main" \
  | sudo tee /etc/apt/sources.list.d/keymasq.list
sudo apt update
sudo apt install keymasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Alternatively, download the `.deb` from the
[GitHub release](https://github.com/nyrda/keymasq/releases) and install it
directly with `sudo apt install ./keymasq_*_all.deb`.

### Fedora

COPR is the preferred Fedora channel:

```bash
sudo dnf install dnf-plugins-core
sudo dnf copr enable nyrda/keymasq
sudo dnf install keymasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

If you prefer the project-hosted RPM repository instead of COPR, add the
Keymasq repository and install:


```bash
sudo tee /etc/yum.repos.d/keymasq.repo << 'EOF'
[keymasq]
name=Keymasq
baseurl=https://repo.keymasq.tools/fedora/$releasever
enabled=1
gpgcheck=1
gpgkey=https://repo.keymasq.tools/gpg-key.asc
metadata_expire=1h
EOF
sudo dnf install keymasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Alternatively, import the signing key and install the RPM from the
[GitHub release](https://github.com/nyrda/keymasq/releases):

```bash
sudo rpm --import https://repo.keymasq.tools/gpg-key.asc
sudo dnf install ./keymasq-*.fc*.rpm
```

### Bazzite

Keymasq supports Bazzite through Fedora RPM layering. COPR is the preferred channel:

```bash
sudo dnf5 copr enable nyrda/keymasq
sudo rpm-ostree install keymasq
systemctl reboot
```

If you prefer the project-hosted RPM repository instead of COPR, add the
Fedora-versioned Keymasq repository and layer the package with `rpm-ostree` so
future Keymasq updates can arrive through normal Bazzite upgrades:

```bash
sudo tee /etc/yum.repos.d/keymasq.repo << 'EOF'
[keymasq]
name=Keymasq
baseurl=https://repo.keymasq.tools/fedora/$releasever
enabled=1
gpgcheck=1
gpgkey=https://repo.keymasq.tools/gpg-key.asc
metadata_expire=1h
EOF
sudo rpm-ostree install keymasq
systemctl reboot
```

If `rpm-ostree` reports a 404 for an older Keymasq RPM after the repository has
changed, clear cached rpm-md metadata and retry:

```bash
sudo rpm-ostree cleanup -m
sudo rpm-ostree install keymasq
systemctl reboot
```

After reboot, enable the services:

```bash
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Alternatively, download the Fedora RPM that matches the Fedora base used by
your Bazzite image and layer it manually. For example, Bazzite 43 should use the
`fc43` RPM:

```bash
sudo rpm-ostree install ./keymasq-*.fc43.*.rpm
systemctl reboot
```

Bazzite follows the normal Atomic Desktop model, where package layering changes
take effect after reboot. The Keymasq repository does not update locally
layered RPMs automatically, so prefer the repository-backed install unless you
are testing a specific release artifact.

### SteamOS and other distros (AppImage)

The AnyLinux AppImage covers SteamOS and other distributions without a native
Keymasq package. The AppImage installs a self-contained runtime
under `/opt/keymasq`. On systemd systems, it also enables the daemon and session
services. On non-systemd systems, it installs the core files and writes
service-manager instructions for the missing daemon supervisor:

```bash
chmod +x Keymasq-*-x86_64.AppImage
./Keymasq-*-x86_64.AppImage
```

Keymasq opens and offers to install itself. Click **Install** and enter your
password. A stock Steam Deck has no user password yet, so set one first with
`passwd`. To install without the GUI, run the AppImage with `--install`.

After the install, the **Install & Updates** entry in the main menu checks for
new releases, updates, repairs, and uninstalls Keymasq.

For the full layout, update, and uninstall behavior, see
[steamos.md](steamos.md).

Install either the AppImage or a native package, not both. See
[Switching between the AppImage and a native package](#switching-between-the-appimage-and-a-native-package).

### openSUSE Tumbleweed / Leap

Add the Keymasq repository and install:

```bash
sudo rpm --import https://repo.keymasq.tools/gpg-key.asc
sudo zypper addrepo -f --gpgcheck https://repo.keymasq.tools/opensuse keymasq
sudo zypper install keymasq
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Alternatively, download the RPM from the
[GitHub release](https://github.com/nyrda/keymasq/releases) and install it
directly with `sudo zypper install ./keymasq-*.opensuse.*.rpm`.

The signing key used for repository metadata and RPM packages is available at
`https://repo.keymasq.tools/gpg-key.asc`. The current fingerprint is:

```text
3B7E C801 343B 3BCF 4739  FD13 1F7F 3E2D 32AA A393
```

### NixOS

Use the NixOS module from the Keymasq flake. This complete example installs the
GUI/CLI package, starts `keymasqd`, starts `keymasq-session` in graphical user
sessions, and writes `/etc/keymasq/security.toml` from the `securityConfig`
settings below:

```nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  inputs.keymasq.url = "github:nyrda/keymasq";

  outputs = { self, nixpkgs, keymasq }: {
    nixosConfigurations.desktop = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        keymasq.nixosModules.default
        {
          services.keymasq = {
            enable = true;
            installPackage = true;
            securityConfig = {
              daemon_allowed_uids = [];
              session_allowed_uids = [];

              macro.exec_timeout_max_ms = 30000;

              gui = {
                emergency_cancel_combo_enabled = true;
              };

              recording_guard = {
                macro_recording_allowed = true;
                # Stop recordings after this many minutes; set 0 to disable.
                macro_recording_time_limit = 10;
              };
            };
          };
        }
      ];
    };
  };
}
```

```bash
sudo nixos-rebuild switch --flake .#desktop
```

To change the policy, edit `services.keymasq.securityConfig` and rebuild. The
default `gui.emergency_cancel_combo_enabled = true;` reserves `Ctrl+Alt+Esc` on
grabbed keyboards as an emergency combo.

### GNOME Wayland: enable the Shell bridge

GNOME support requires the Keymasq GNOME Shell bridge extension. Packaged
installs include the extension files, but they do not enable the extension for
you.

If you installed Keymasq while already logged into GNOME, log out and back in
once so GNOME Shell rescans system extensions. Then enable the bridge and
restart the session service:

```bash
gnome-extensions enable gnome-bridge@keymasq.tools
systemctl --user restart keymasq-session
```

Verify that GNOME Shell sees the extension:

```bash
gnome-extensions info gnome-bridge@keymasq.tools
```

Without the bridge, Keymasq still runs on GNOME, but window-aware profiles,
pointer-position features, and GNOME compositor actions are unavailable. For
details and manual-install steps, see [gnome.md](gnome.md).

## 2. Advanced: manual install

This section is for advanced users with custom setups. Most users should use
the packaged installs above.

The following is a requirements checklist, not a step-by-step tutorial. If
you're doing a manual install, you likely already know how to set up services
and permissions on your system.

For a working manual install, make sure the following pieces exist on the
system:

- a Python 3.13+ environment containing Keymasq and its Python dependencies
- `uvloop` installed if you want the preferred async runtime for
  `keymasqd` and `keymasq-session`
- GTK4 and libadwaita runtime libraries for the GUI
- layer-shell plus xdg-output available for generic Wayland cursor feedback
- `slurp` available for GUI point-pick flows
- the Keymasq executables available to the system or the users who will run them: `keymasq`, `keymasqd`, and `keymasq-session`
- a long-running launcher for the privileged daemon process
- a per-user launcher for the session process in graphical sessions
- a dedicated `keymasq` service user, or an equivalent privileged runtime identity for `keymasqd`
- the required runtime and state directories: `/run/keymasq` and `/var/lib/keymasq`
- a security policy file at `/etc/keymasq/security.toml` if you want explicit policy configuration
- input and `uinput` device access set up for the privileged daemon identity
- any compositor-specific integration required by your desktop environment,
  such as the GNOME Shell bridge extension on GNOME Wayland

Manual installs do not need to use `systemd` specifically. Any equivalent
service manager or launcher arrangement is fine as long as `keymasqd` runs as
the privileged service identity and `keymasq-session` runs in the user session.

The packaged `keymasq-session` unit sets
`KEYMASQ_SESSION_RESTART_ON_DAEMON_DISCONNECT=1`. With it, the session exits
with status 75 when it loses its daemon connection, and the service manager
starts a fresh one. Set it only if your launcher restarts the session on
failure. Without it, the session stays running and reconnects to the daemon
by itself.

If `uvloop` is missing or fails to import, `keymasqd` and `keymasq-session`
still start and fall back to the default `asyncio` event loop policy. They log
a warning when this happens so the missing optimization is visible.

### Macro recording policy

Macro recording, button/key capture, combo capture, and the Device Inspector
work without extra setup. Administrators can turn off the built-in macro
recorder or change its time limit in `/etc/keymasq/security.toml`. Turning it
off does not restrict capture, the Device Inspector, or command actions:

```toml
[recording_guard]
macro_recording_allowed = true
# Stop recordings after this many minutes; set 0 to disable.
macro_recording_time_limit = 10
```

Older `unlock_required` and `macro_edit_requires_unlock` keys are ignored with a
warning in the logs. See [Security model](security.md#policy-file).

Keymasq reserves `Ctrl+Alt+Esc` by default as an emergency combo while it has a
keyboard grabbed. One tap cancels macro playback and releases tracked held
outputs. A double tap releases all grabbed devices and asks the session to
reapply active profiles. You can disable it if you really need that exact
combo:

```toml
[gui]
emergency_cancel_combo_enabled = false
```

For all available settings, see [security.md](security.md) and
[examples/security.toml](https://github.com/nyrda/keymasq/blob/master/examples/security.toml).

## 3. Verification

For packaged installs or `systemd`-based manual setups:

```bash
systemctl status keymasqd
systemctl --user status keymasq-session
```

For non-`systemd` manual setups, verify with your own service manager or launch
method that:

- `keymasqd` is running under the intended privileged identity
- `keymasq-session` is running in the user session
- `keymasq` can connect and profile activation works on real device input

For debugging service startup, permissions, compositor integration, or verbose
logging, see [troubleshooting.md](troubleshooting.md).

For development work, use the Nix-based flow in
[DEVELOPMENT.md](https://github.com/nyrda/keymasq/blob/master/DEVELOPMENT.md).

## 4. Diagnostics (optional)

You can enable keymasqd latency diagnostics at runtime:

```bash
keymasq diagnostics on --interval 5
journalctl -u keymasqd -f
```

Disable diagnostics:

```bash
keymasq diagnostics off
```

## 5. Package lifecycle

### Upgrade

If you installed from the Keymasq repository, upgrade with your package
manager:

```bash
sudo apt update && sudo apt upgrade keymasq
sudo dnf upgrade keymasq
sudo zypper update keymasq
```

For manual GitHub release installs, download the newer package and install it
over the existing one:

```bash
sudo apt install ./keymasq_*_all.deb
sudo dnf install ./keymasq-*.fc*.rpm
sudo zypper install ./keymasq-*.opensuse.*.rpm
```

After upgrading, restart both services:

```bash
sudo systemctl restart keymasqd
systemctl --user restart keymasq-session
```

The GUI shows a banner while it runs a different version than
`keymasq-session`, for example when the services were not restarted yet.

### Uninstall

Package removal does not remove user profiles or hardware configuration stored
under `~/.config/keymasq/`.

Removal stops `keymasqd`, restores masked devices, and removes Keymasq's ACL
entries from device nodes. If hardware recovery cannot finish, the package
manager refuses the removal and keeps Keymasq installed. See
[Uninstalling](hardware-masking.md#uninstalling).

Packaged installs may also leave system-level configuration in place, notably
`/etc/keymasq/security.toml`.

Disable and stop both services:

```bash
sudo systemctl disable --now keymasqd
systemctl --user disable --now keymasq-session
```

### Rollback

To roll back to an earlier packaged release, reinstall the older
package version with your package manager. Before rolling back:

- keep a backup of `~/.config/keymasq/`
- keep a backup of `/etc/keymasq/security.toml` if you edited it
- verify that your stored profiles and config remain compatible with the older
  release

### Switching between the AppImage and a native package

The AppImage and the native packages install services, udev rules, and polkit
files with the same names. The AppImage's copies in `/etc` override the
package's copies in `/usr/lib`, so only one of them can be active. The AppImage
installer refuses to run while a native package is installed, and native
packages print a warning when the AppImage is installed.

Both use the same data paths. Profiles and hardware configuration in
`~/.config/keymasq/`, the security policy in `/etc/keymasq/`, and macros and
saved masks in `/var/lib/keymasq/` carry over when you switch.

To move from the AppImage to a native package, choose **Install & Updates**
in the main menu and then **Uninstall**, or run as your desktop user:

```bash
/opt/keymasq/bin/keymasq --uninstall
```

Then install the package for your distribution and enable its services:

```bash
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

To move from a native package to the AppImage, remove the package with your
package manager first, then run `--install` from the AppImage.

If both are already installed, uninstall the AppImage, then enable and start
the native services using the commands above. AppImage uninstall disables the
shared service names. Reinstall the native package if its files were
overwritten during the overlap.

### Manual-install cleanup

If you set up Keymasq manually instead of through a native package,
uninstall is partly manual:

- remove the Python environment or package location that provides Keymasq
- remove any service definitions, wrappers, or launcher integrations you added
- remove any manually installed runtime-policy, udev, or privilege-management integration you added
- keep or delete `~/.config/keymasq/` depending on whether you want to retain
  profiles and hardware config

## 6. Verifying GitHub releases (optional)

If you download packages directly from GitHub releases instead of the
repository, you can verify their integrity.

### Checksums

GitHub releases include a `SHA256SUMS` file for the published `.deb` and `.rpm`
artifacts. After downloading the package and the `SHA256SUMS` file, verify from
the same directory:

```bash
sha256sum -c --ignore-missing SHA256SUMS
```

Or verify a single artifact:

```bash
sha256sum keymasq_*_all.deb
grep 'keymasq_.*_all.deb' SHA256SUMS
```

## Nightly development builds

For manual testing, download a `nightly-*` prerelease from
[GitHub Releases](https://github.com/nyrda/keymasq/releases). Builds are scheduled
for 12:17 Europe/Berlin when master has changed since the last published nightly.
Use the manual installation instructions above for your package format.

Nightlies may contain unfinished changes. They are not distributed through AUR,
COPR, package repositories, or the stable AppImage updater. Nightly documentation
follows [master](https://keymasq.tools/docs/master/).

Native packages replace your installed package. To return to an older stable
release, explicitly downgrade with your package manager. Installing a nightly
AppImage replaces the installed AppImage. Return to the stable updater's release
with `keymasq --self-update --allow-downgrade`. If you installed from a source
archive, rebuild or reinstall from the desired stable source archive.
