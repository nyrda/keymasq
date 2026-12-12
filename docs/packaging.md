# Packaging

This document explains which installable packages Keymasq provides, what each
package contains, and how this repository builds and tests them.

For end-user installation steps, see `docs/install.md`. This file is for
someone reading the project to understand how packaging is organized.

## Overview

Keymasq is packaged as a single application that installs the same core pieces
on every supported distribution:

- `keymasqd`: the privileged system daemon that reads input devices and applies
  remaps
- `keymasq-session`: the per-user session service that tracks desktop/session
  state and talks to the daemon
- `keymasq`: the main CLI and GTK application
- `keymasq-helper`: the short-lived root helper for hardware jobs (masking, source hiding, HID-BPF attachment) and hardware recovery

The repository currently maintains these package outputs:

| Package format | Audience | Source in repo | Build output |
|--------|--------|--------|--------|
| Nix package | Nix and NixOS users | `flake.nix` | `nix build .#default` |
| NixOS module | NixOS systems | `flake.nix` | `nixosModules.default` |
| Arch local checkout package | Arch users testing/installing the current worktree | `PKGBUILD`, `keymasq.install` | `.pkg.tar.zst` |
| Arch AUR package | AUR publication and release packaging | `packaging/aur/` | AUR Git repo contents |
| Debian package | Debian, Ubuntu, Mint, and derivatives | `debian/` | `.deb` |
| Fedora COPR | Fedora systems | `packaging/rpm/` | COPR-hosted RPM repository |
| Fedora project-hosted RPM | Fedora systems | `packaging/rpm/` | `.fc<release>.noarch.rpm` |
| openSUSE RPM | openSUSE systems | `packaging/rpm/` | `.opensuse.x86_64.rpm` |
| AnyLinux AppImage | SteamOS and other systemd distros without a native package | `packaging/appimage/` | `Keymasq-<version>-x86_64.AppImage` |

## Native driver permissions

All maintained packages ship `udev/91-keymasq-acl.rules`. It grants the
`keymasq` daemon user read access to hidraw devices, preserving existing
ownership and desktop-user access. The driver registry decides which devices
to open. Device IDs and protocol matching stay in the drivers.

Debian, RPM, Arch/AUR, source, and AppImage install/upgrade hooks retrigger
hidraw devices and wait for udev to apply the ACLs. Systemd units and the NixOS
module do this before daemon startup too, covering already-connected devices.
The trigger and a bounded `udevadm settle --timeout=30` run separately.
`udevadm trigger --settle` waits for each triggered event without a timeout, and
it stalled during a CachyOS upgrade on systemd 261. In the service units a settle
timeout does not fail daemon startup, because `settle` waits for the whole udev
queue, not only Keymasq's events. The hooks send `change` events only to existing
input event and joystick nodes and to uinput. This applies Keymasq's permissions
without replaying unrelated `add` rules.
Arch also applies only Keymasq's sysusers and tmpfiles definitions.
Privileged masking jobs use the same trigger-then-settle sequence when they
recheck input nodes or restore a masked controller.
AppImage's non-systemd instructions include the same step. Removal on every
format runs `keymasq-helper prepare-removal`, which removes the daemon's own ACL
entries from uinput, input, and hidraw nodes. Installing the Nix package alone does not
activate system services or udev rules. NixOS users must enable the module.

Adding another read-only native driver requires no packaging changes.
Drivers that send device commands need an explicit write-access policy.
HID-BPF drivers need no udev rule. The `keymasq-hardware@.service` job loads
them and holds `CAP_BPF` and `CAP_PERFMON` for that; every package ships this unit.

## Release channels

The repository uses three packaging channels:

- Stable releases come from stable `v*` tags. These are the only runs that sign
  RPMs, publish GitHub release artifacts as the official release, and
  optionally push AUR and external package repositories.
- Maintainers create prereleases by hand with the `Package` workflow's
  `workflow_dispatch` inputs. They build from an explicit ref, upload unsigned
  artifacts to a GitHub prerelease, and do not publish to AUR or external
  repositories.

- Nightlies run through the `Nightly` workflow at 12:17 Europe/Berlin daily,
  including daylight-saving changes. GitHub may delay scheduled runs. A manual
  dispatch uses the same change detection. A build runs only when master's SHA
  differs from the last successfully published nightly. Failed builds and draft
  releases do not advance that marker, so a later run retries pending changes.

### Nightly builds

The nightly workflow snapshots master's full commit SHA and calls the shared
`Package` workflow. All package builds and installation checks use that same
commit. Pull requests affecting the nightly setup run the same builds against
master without publishing, so workflow changes can be verified before merging.

Nightlies appear only as GitHub prereleases with tags such as
`nightly-20260909100000`. Downloads include the AppImage, Debian, Arch, Fedora,
openSUSE, source archive, and checksums. RPMs are unsigned. GitHub records
build attestations separately. See
[Build attestations](security.md#build-attestations) for
`gh attestation verify` instructions. The release stays a draft until all files
have uploaded and downloaded copies pass checksum verification. Nightlies never
update AUR, COPR, the project package repositories, the stable AppImage update
manifest, or GitHub's latest stable release.

Versions use the next patch after the highest published stable version, with a
UTC build timestamp. For stable `0.19.0`, a nightly uses
`0.19.1.dev20260909100000` in Python and the AppImage,
`0.19.1~dev20260909100000` in Debian/RPM, and `0.19.1dev20260909100000` in
Arch. Each format sorts after `0.19.0` and before `0.19.1`. Version rewrites
happen only in the build checkout. GitHub download filenames replace `~` with
`.` before the workflow generates checksums, because GitHub normalizes asset
names. The versions inside Debian and RPM packages retain `~`.

Development versions link to <https://keymasq.tools/docs/master/> in the app
and release notes. These docs follow current master, including when reading
from an older nightly. Native packages replace the installed package, so
returning to an older stable release requires a package-manager downgrade.
Installing the nightly AppImage replaces the installed AppImage. Use
`keymasq --self-update --allow-downgrade` to return to the stable updater's
release. Source-archive users must rebuild or reinstall the desired stable
source.

## Release checklist

Before tagging a stable `v*` release, run the manual VM gates from
[vm-testing.md](vm-testing.md) in full, regardless of what changed since the
last tag:

- [ ] `./scripts/check.sh full`
- [ ] `./scripts/integration.sh daemon-session`
- [ ] `./scripts/integration.sh masking-behavior masking-recovery`
- [ ] `./scripts/integration.sh listeners`
- [ ] `scripts/check-doc-screenshots`
- [ ] `scripts/test-appimage-brotway <Keymasq.AppImage>` on the built AppImage
- [ ] `scripts/test-appimage-upgrade <Keymasq.AppImage>` on the built AppImage

These suites are manual gates, and CI does not run them. Prereleases should
pass the same gates unless the prerelease exists specifically to test packaging
changes.

## Version bump workflow

Use `scripts/release-version.py` for every release-version update:

```bash
python3 scripts/release-version.py 0.3.1
```

The script updates every file that carries the version and regenerates the
derived pacman packaging outputs from `packaging/pacman/templates/`. It
updates:

- `pyproject.toml`
- `flake.nix`
- `packaging/rpm/metadata.env`
- `debian/changelog`
- `CHANGELOG.md`
- `assets/tools.keymasq.keymasq.metainfo.xml`
- the generated pacman files: `PKGBUILD`, `keymasq.install`,
  `packaging/aur/PKGBUILD`, `packaging/aur/keymasq.install`, and
  `packaging/aur/.SRCINFO`

Do not edit the rendered pacman files directly. The release helper regenerates
them from `packaging/pacman/render.py`, and the package workflow later reruns
that renderer with the final release tarball checksum before publishing to AUR.

Before running the script for a release, update the top release notes content
that the script should preserve in place:

- the top `CHANGELOG.md` section body for the new version if you are writing it
  before the bump
- a new top entry in `debian/changelog` for the new version. The script
  rewrites the version and date of the first entry in place and never adds
  one, so without a new entry it renames the previous release's entry
- the top `<release>` description in `assets/tools.keymasq.keymasq.metainfo.xml`
  if you are writing it before the bump

The script then normalizes or inserts the top `CHANGELOG.md` section for the
requested version, updates the current release date in Debian changelog and
AppStream metadata, and refreshes the generated packaging files. Use
`--dry-run` to preview the file set, or `--release-date YYYY-MM-DD` when the
release date is not today. When it inserts a new AppStream release, its
description is the placeholder `Update release notes.`. Replace it before
tagging.

Commit the bump before pushing the tag. The package workflow takes the package
version from `pyproject.toml` and does not compare it with the tag, so a
`v1.0.0` tag on an unbumped commit publishes the previous version's packages
under the new tag.

When writing `CHANGELOG.md`, only include user-facing software changes:

- include new features, removed features, user-visible fixes, and meaningful
  changes in runtime behavior
- exclude docs, troubleshooting notes, tests, CI, refactors, release tooling,
  and packaging implementation changes
- do not treat broader test coverage as user-facing
- describe the user-visible outcome rather than the internal implementation

## Shared package payload

Most package formats reuse the same top-level asset directories. The packaging
metadata changes by distribution, but the installed payload stays as similar as
possible.

These directories provide the shared package contents:

- `systemd/`: system and user service units
- `udev/`: device access rules
- `sysusers.d/`: creation of the `keymasq` system user/group
- `tmpfiles.d/`: runtime and state directory creation
- `polkit/`: rule that lets the `keymasq` user start hardware jobs
- `assets/`: desktop file, AppStream metainfo, and SVG/PNG application icons
- `examples/`: sample configuration files
- `gnome-extension/`: optional GNOME bridge extension

The distro packages all install the same user-visible pieces:

- executable commands in `/usr/bin/`
- a system service for `keymasqd`
- a user service for `keymasq-session`
- udev, sysusers, tmpfiles, and polkit integration
- the desktop launcher and icon
- the AppStream metainfo file
- the GNOME Shell bridge extension files
- `/etc/keymasq/security.toml` as the default security configuration

## Service restart policy

Packages should not enable or start Keymasq services automatically on first
install. Users should explicitly enable `keymasqd` and `keymasq-session`.

On upgrades, Debian, Arch, Fedora, and openSUSE packages try to restart
`keymasqd` only if it is already running. The NixOS module uses systemd
`restartTriggers` for the same package-change behavior. The packaged
`keymasq-session` user unit exits after it loses an established `keymasqd`
connection. Systemd's `Restart=on-failure` then restarts the session service,
so root package scripts do not need to manage per-user systemd instances.

Packaging never restarts the GUI.

The Nix outputs split that payload slightly differently:

- the plain Nix package installs the application commands, desktop assets,
  and source-hiding udev rule files into the Nix store
- the NixOS module wires up the system daemon, user session service, udev ACLs
  and source-hiding rules, tmpfiles, the `keymasq` system user/group, and
  `/etc/keymasq/security.toml`
- the plain Nix package does not mutate `/etc`, systemd, or udev on its own

The main filesystem layout is:

```text
/usr/bin/keymasq
/usr/bin/keymasqd
/usr/bin/keymasq-session
/usr/bin/keymasq-helper
/usr/lib/systemd/system/keymasqd.service
/usr/lib/systemd/system/keymasq-hardware@.service
/usr/lib/systemd/user/keymasq-session.service
/usr/lib/sysusers.d/keymasq.conf
/usr/lib/tmpfiles.d/keymasq.conf
/usr/lib/udev/rules.d/91-keymasq-acl.rules
/usr/lib/udev/rules.d/99-keymasq-hide-grabbed.rules
/usr/share/polkit-1/rules.d/49-keymasq-hardware.rules
/usr/share/applications/tools.keymasq.keymasq.desktop
/usr/share/metainfo/tools.keymasq.keymasq.metainfo.xml
/usr/share/icons/hicolor/scalable/apps/tools.keymasq.keymasq.svg
/usr/share/icons/hicolor/<size>x<size>/apps/tools.keymasq.keymasq.png
/usr/share/gnome-shell/extensions/gnome-bridge@keymasq.tools/
/etc/keymasq/security.toml
```

The Python module path differs by package family:

- Debian packages install into `/usr/lib/python3/dist-packages/keymasq/`
- RPM packages install into the target distro `site-packages` path
- Arch packages follow Arch's Python package layout
- Nix packages install into the Nix store

`uvloop` is an optional Python speedup declared in the `speedups` extra of
`pyproject.toml`, not a required base dependency. Keymasq uses it as the
default `asyncio` policy for `keymasqd` and `keymasq-session` when available,
and falls back to the stdlib loop with a warning if it is missing or broken.
Most maintained packages still install it by default. It is a hard dependency
on Arch and Debian, bundled in the AppImage and Nix builds, and a weak
dependency on the RPM targets. See `docs/dependencies.md`.

Source-hiding udev rules call `setfacl` from the ACL utilities when hiding a
grabbed physical gamepad source. Source builds and downstream packages must
include the distro package that provides `setfacl` (`acl` on the maintained
Debian, Arch, Fedora, openSUSE, and Nix packaging paths).

## Available package definitions

### AnyLinux AppImage for SteamOS

The AppImage path lives under `packaging/appimage/`. It targets SteamOS first
and currently builds x86_64 only. The AppImage bundles Python, Keymasq, Python
dependencies, GTK4/libadwaita, GObject introspection data, and the pinned
gtk-brotway browser backend overlay using AnyLinux `quick-sharun`.

Build inside an Arch environment:

```bash
bash packaging/appimage/get-dependencies.sh
bash packaging/appimage/make-appimage.sh
bash packaging/appimage/verify-appimage.sh "$(echo dist/appimage/Keymasq-*.AppImage)"
```

The build writes its output to `dist/appimage/`. The GitHub Actions package
workflow does this in `archlinux:base-devel`, installing dependencies with
`pacman` and downloading the pinned AnyLinux `quick-sharun` helper from
`pkgforge-dev/Anylinux-AppImages`. The helper's `sharun`, `appimagetool`, and
`uruntime`, `mkdwarfs`, and `anylinux.c` inputs are separately
version/checksum-pinned and prepared before the helper runs, so release builds
do not let those helpers fetch optional transitive inputs. The
`archlinux:base-devel` image and packages installed from Arch's rolling
repositories are not snapshot-pinned. They supply the bundled libraries,
gtk-brotway ELF dependencies, `adwaita-icon-theme`, and `rsvg-convert` used for
the private raster icon payload.

The dedicated `nyrda/gtk-brotway` repository builds the gtk-brotway overlay
against Arch. Keymasq consumes its minimal release archive, verifies the pinned
SHA-256, and keeps its `libgtk-4` under `lib/gtk4-brotway`. Stock GTK remains
the default for every other AppImage command.

Brotway mode puts that overlay ahead of the bundled stock GTK, so the stock
libadwaita and the GTK, GDK, and GSK typelibs resolve their `libgtk-4.so.1`
symbols from the overlay. After dependency collection, `make-appimage.sh` runs
`packaging/appimage/check-brotway-gtk-abi.sh`, which fails the build and lists
every stock GTK symbol a bundled library or typelib imports that the overlay
does not export. `verify-appimage.sh` additionally loads libadwaita with
`RTLD_NOW` and imports `Adw` against the overlay. When either check fails, the
Arch container has moved to a newer GTK than the pinned overlay: publish a
gtk-brotway release built against that GTK and update `BROTWAY_BUNDLE_VERSION`
and its SHA-256 in `make-appimage.sh`.

The AppImage also contains a private rasterized `Keymasq` icon theme covering
every GTK icon name in `packaging/appimage/assets/gui-icon-names.txt`, plus PNG
input-picker artwork. AppImage GUI startup selects it from `$APPDIR`, while
other package formats continue using the host icon theme. This avoids depending
on a SteamOS icon theme or SVG/Glycin loader. The extracted-runtime verifier
decodes every manifest icon with the bundled GTK, and the Brotway VM gate
renders the matching one-shot gallery in Chromium.

The AppImage installs the signed payload at `/opt/keymasq/Keymasq.AppImage`,
extracts it once into `/opt/keymasq/runtime/<sha256>`, points
`/opt/keymasq/runtime/current` at that extracted runtime, installs stable
wrappers in `/opt/keymasq/bin` and the target user's `~/.local/bin`, writes
system integration under `/etc`, and creates
`/etc/atomic-update.conf.d/keymasq.conf` so SteamOS keeps the `/etc`
integration files across atomic OS updates. `/opt/keymasq`
lives under SteamOS' persistent `/opt` offload mount, and the atomic update
keep-list does not manage it. The installer runs `systemd-sysusers` and
`systemd-tmpfiles --create` once during install. After SteamOS updates, the
normal boot-time systemd units reapply the persisted sysusers/tmpfiles
configuration. Installed services and CLI wrappers run from
`/opt/keymasq/runtime/current`, so daemon restarts do not re-extract the
AppImage into a private temp directory. See `docs/steamos.md` for the full
layout and update semantics.

Stable repository publishing copies the AppImage to
`https://repo.keymasq.tools/appimage/`, writes `latest-x86_64.json`, and signs
that manifest with the same GitHub Actions-only package signing key used for
repository metadata and RPM packages. The self-updater refuses signed manifest
replays that would downgrade the installed version unless you pass
`--allow-downgrade`.

### Nix package and NixOS module

`flake.nix` exposes two outputs:

- `packages.<system>.default`: a build of the Keymasq package itself
- `nixosModules.default`: a NixOS module that installs the package and wires up
  the system daemon, user session service, udev access, tmpfiles, and the
  generated `/etc/keymasq/security.toml`

This is the most self-contained packaging path in the repository. It serves Nix
users and developers who want a reproducible build shell.

The flake currently exports Linux builds for:

- `x86_64-linux`
- `aarch64-linux`

Build the package with:

```bash
nix build .#default
```

The Python distribution is named `keymasq`, matching the Nix package's `pname`.
AppImages bundle `keymasq-*.dist-info` and use that metadata for version detection.

Open the development shell with:

```bash
nix develop
```

The dev shell provides the repo's standard quality tools and local packaging
helpers, including `pytest`, `ruff`, `basedpyright`, RPM build tools, Python
wheel build tools, `git`, and `ssh`.

On NixOS, use the module. It exposes:

- `services.keymasq.enable`
- `services.keymasq.package`
- `services.keymasq.installPackage`
- `services.keymasq.securityConfig`

Functional module usage:

```nix
{
  inputs.keymasq.url = "github:nyrda/keymasq";

  outputs = { self, nixpkgs, keymasq, ... }: {
    nixosConfigurations.my-host = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        keymasq.nixosModules.default
        ({ pkgs, ... }: {
          services.keymasq = {
            enable = true;
            installPackage = true;
          };
        })
      ];
    };
  };
}
```

### Arch Linux

This command generates the pacman packaging from shared templates under
`packaging/pacman/templates/`:

```bash
python3 packaging/pacman/render.py
```

This produces two Arch-facing outputs with the same install payload:

- `PKGBUILD` and `keymasq.install` at the repo root for local worktree
  installs
- `packaging/aur/PKGBUILD`, `packaging/aur/keymasq.install`, and
  `packaging/aur/.SRCINFO` for the AUR package repo

The root `PKGBUILD` is for `git clone ... && makepkg -sif` testing. It copies
the current checkout into `$srcdir`, builds a wheel from that local snapshot,
and does not fetch an external archive or VCS source.

The `packaging/aur/` subtree is for release publishing. It expects the
`https://repo.keymasq.tools/releases/keymasq-$pkgver.tar.gz` release tarball
URL and checksum. Use the GitHub release workflow to update that subtree and
push it to the AUR repo.

The workflow also builds the rendered Arch package from the release tarball and
installs that exact artifact in a fresh Arch environment for smoke testing.
Real AUR publication happens only when the repository variable
`ENABLE_AUR_PUBLISH=true` is set.

Both variants build a Python wheel, install the shared service and integration
files, and produce the same pacman package payload.

Local build from the current checkout:

```bash
makepkg -sif
```

### Debian and Ubuntu

Debian packaging is native to Debian tooling and lives under `debian/`.

Important files include:

- `debian/control`: package metadata and runtime dependencies
- `debian/rules`: build rules
- `debian/keymasq.install`: install manifest for the shared payload
- `debian/tests/`: installed-package smoke tests and CLI tests

The Debian package builds the Python package with `pybuild`, stages the shared
payload, and preserves `/etc/keymasq/security.toml` as a Debian conffile so
local edits survive upgrades.

Build the binary package with:

```bash
dpkg-buildpackage -us -uc -b
```

Typical output:

```text
../keymasq_0.1.0-1_all.deb
```

Inspect the resulting package with:

```bash
dpkg-deb -I ../keymasq_0.1.0-1_all.deb
dpkg-deb -c ../keymasq_0.1.0-1_all.deb
```

#### Manual current-worktree build via Debian container

Unlike the RPM flow, the Debian package does not currently support a host-side
`nix develop` build. The supported local dev path is to run the same Debian
container job used in GitHub Actions against the current worktree:

```bash
docker run --rm \
  -v "$PWD:/workspace" \
  -w /workspace \
  debian:trixie \
  bash -lc '
    set -euo pipefail
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y \
      ca-certificates \
      debhelper \
      dh-sequence-python3 \
      lintian \
      pybuild-plugin-pyproject \
      python3-all \
      python3-build \
      python3-installer \
      python3-setuptools \
      python3-wheel
    bash packaging/debian/ci-build.sh
  '
```

This also builds from the current worktree, so it includes local uncommitted
changes in the packaged files. The build copies output artifacts into:

```text
dist/debian/
```

`packaging/debian/ci-build.sh` and the `build-deb` GitHub Actions job use the
same path.

### Fedora COPR and project-hosted RPMs

Fedora COPR is the preferred Fedora release channel. The project-hosted Fedora
repository at `https://repo.keymasq.tools/fedora/$releasever` remains supported
as an alternate install path for users who do not want to enable COPR.

### Fedora and openSUSE RPMs

RPM packaging uses `packaging/rpm/metadata.env`, `scripts/build-packages.sh`,
and separate distro-native build paths for Fedora and openSUSE.

This packaging path exists because the payload is mostly identical across the
RPM-based targets, while dependency names, Python library paths, and build
tooling differ.

That includes the new `uvloop` runtime package recommendation:

- Fedora resolves it through `python3dist(uvloop)` metadata, provided by the
  `python3-uvloop` package
- openSUSE follows the versioned Python package pattern used elsewhere in the
  script, for example `python313-uvloop`

For RPMs this is a weak dependency rather than a hard one, so the package
remains installable on Fedora releases where `uvloop` is not yet available in
the tested repositories. At runtime, Keymasq still prefers `uvloop` and logs a
warning before falling back to the stdlib `asyncio` loop.

The RPM build flow now splits by distro:

1. Fedora builds a release-specific source tarball and runs a Fedora spec with
   `%pyproject_buildrequires`, `%pyproject_wheel`, `%pyproject_install`, and
   `%pyproject_save_files`
2. openSUSE builds a wheel, stages the shared payload, resolves the target
   Python `site-packages` path, and runs its own rpmbuild wrapper

`scripts/build-packages.sh` builds from the current working tree. It emits
Fedora RPMs per Fedora release, for example `fc44` and `fc45`, rather than as a
single generic Fedora artifact. The Fedora package itself is
architecture-independent and builds as `noarch`. The target Fedora architecture
still resolves runtime dependencies.

Repository publishing keeps those Fedora artifacts in matching release-specific
RPM repositories:

- `https://repo.keymasq.tools/fedora/43`
- `https://repo.keymasq.tools/fedora/44`
- `https://repo.keymasq.tools/fedora/45`

Fedora and Fedora-based Atomic desktops should configure the repository with
`$releasever` in the base URL so DNF or `rpm-ostree` only sees the RPM built
for the running Fedora base.

Build RPMs with:

```bash
FEDORA_BUILD_HOST=<fedora-builder> \
OPENSUSE_BUILD_HOST=<opensuse-builder> \
bash scripts/build-packages.sh
```

From the Nix dev shell, the same flow is:

```bash
nix develop -c bash -lc '
  FEDORA_BUILD_HOST=<fedora-builder> \
  OPENSUSE_BUILD_HOST=<opensuse-builder> \
  bash scripts/build-packages.sh
'
```

Common current-worktree examples:

Build only the Fedora RPM using a reachable Fedora host for the actual Fedora
build:

```bash
nix develop -c bash -lc '
  FEDORA_BUILD_HOST=<user@fedora-builder> \
  bash scripts/build-packages.sh
'
```

Build only the openSUSE RPM:

```bash
nix develop -c bash -lc '
  OPENSUSE_BUILD_HOST=<opensuse-builder> \
  bash scripts/build-packages.sh
'
```

If you run the command on Fedora or openSUSE directly, the script can infer the
local target and build that distro's RPM without a remote build host:

```bash
nix develop -c bash -lc 'bash scripts/build-packages.sh'
```

Typical output:

```text
dist/keymasq-0.1.0-1.fc43.noarch.rpm
dist/keymasq-0.1.0-1.opensuse.x86_64.rpm
```

If you only provide one compatible build host, the script builds only that RPM
variant.

The workflow signs release RPMs after the Fedora and openSUSE build jobs
complete. GitHub Actions imports the armored private key from the
`RPM_SIGNING_KEY_PRIVATE_ASC` secret, signs the generated `.rpm`
files with `rpmsign`, verifies the resulting signatures, and publishes the
matching armored public key as `rpm-signing-key.asc` alongside the release
artifacts. The intended mirror location for the public key is:

```text
https://keymasq.tools/keys/keymasq-rpm-signing-key.asc
```

## Build environments

For general repository work, use the Nix dev shell:

```bash
nix develop
```

That shell covers source checks and the local current-worktree
`scripts/build-packages.sh` RPM flow. Native distro packaging still requires
access to the target distro's metadata when dependency names or Python paths
must be resolved against Fedora or openSUSE.

For Debian package work on Debian or Ubuntu, install:

```bash
sudo apt-get install -y \
  autopkgtest \
  debhelper \
  dh-sequence-python3 \
  lintian \
  pybuild-plugin-pyproject \
  python3-all \
  python3-build \
  python3-installer \
  python3-setuptools \
  python3-wheel \
  qemu-system-x86 \
  qemu-utils \
  virtinst
```

RPM builds also require access to a Fedora or openSUSE environment with the
right Python and RPM metadata available. In this repository
`scripts/build-packages.sh` usually handles that.

## Testing and verification

Package validation happens at two levels: source checks and installed-package
checks.

Run the standard source checks first:

```bash
./scripts/check.sh full
```

This wrapper runs `ruff`, `basedpyright`, and the selected pytest scope in the
Nix dev shell. `./scripts/check.sh` defaults to auto-selection from pending and
untracked source changes. Use `./scripts/check.sh keymasqd`,
`./scripts/check.sh session`, or `./scripts/check.sh gui` for focused local
validation, and keep `full` for packaging work, shared-code changes, and broad
refactors.

When the host does not have usable `uinput` access, the same entrypoint can use
the VM backend:

```bash
./scripts/check.sh --vm full
```

### Debian package tests

The Debian package defines two `autopkgtest` tests in `debian/tests/`:

- `pkg-smoke`: validates installed files, services, sockets, and basic runtime
  behavior
- `installed-cli`: runs a curated pytest subset against the installed package

Typical Debian verification flow:

```bash
dpkg-buildpackage -us -uc -b
lintian ../keymasq_0.1.0-1_all.deb
autopkgtest . -- qemu /path/to/debian-autopkgtest.qcow2
```

For libvirt-backed local testing, the repository also provides:

- `packaging/debian/create-libvirt-autopkgtest-vm.sh`
- `packaging/debian/run-autopkgtest-libvirt.sh`

If you need to debug the package inside a guest, install the built `.deb` and
run the test scripts directly:

```bash
sudo apt-get install -y ../keymasq_0.1.0-1_all.deb
sudo sh debian/tests/pkg-smoke
sh debian/tests/installed-cli
```

## CI and release artifacts

The package workflow lives in `.github/workflows/package.yml`.

Source checks run in `.github/workflows/tests.yml`, not in the package
workflow. The package workflow does the following:

1. Builds the source tarball
2. Builds the rendered Arch package from the release tarball
3. Installs and smoke-tests that Arch package in a clean Arch environment
4. Builds the AppImage
5. Builds the Debian package
6. Tests the exact built `.deb` in a clean Debian environment
7. Builds Fedora and openSUSE RPMs in distro-native environments, and signs
   them for stable releases
8. Installs and smoke-tests those RPMs in fresh environments
9. Publishes a GitHub release for stable `v*` tags, or a prerelease for manual
   dispatches
10. Publishes the package repositories, COPR, and AUR after a stable release,
    when the matching `ENABLE_*_PUBLISH` repository variable is `true`

The signing and publishing jobs run in the `release` GitHub environment.
Restrict that environment to `v*` tags and store `RPM_SIGNING_KEY_PRIVATE_ASC`,
`REPO_DISPATCH_TOKEN`, `COPR_CONFIG` and `AUR_SSH_PRIVATE_KEY` there, not as
repository secrets. A workflow on a branch or pull request then cannot read
them.

A stable release publishes:

- the AppImage
- `.deb`, `.changes`, and `.buildinfo`
- Fedora and openSUSE RPMs
- the source tarball
- `rpm-signing-key.asc`
- `SHA256SUMS`

Pushing a tag that contains `-`, such as `v1.0.0-rc1`, builds and tests every
package but publishes nothing. Create release candidates through the
workflow's manual dispatch, with `prerelease_tag` and `prerelease_version`.

You can exercise parts of the workflow locally with `act`:

```bash
act -j build-deb -W .github/workflows/package.yml
act -j test-deb -W .github/workflows/package.yml
act -j build-rpm-fedora -W .github/workflows/package.yml
act -j test-rpm -W .github/workflows/package.yml
```

## Known packaging notes

- Fedora and openSUSE RPMs now have separate build paths. Fedora uses a
  Fedora-native spec and release-specific buildroots, while openSUSE keeps its
  own rpmbuild wrapper around the shared staged payload.
- Packages install the GNOME bridge extension files, but they do not enable the
  GNOME Shell extension on the user's behalf. GNOME users must enable it after
  installation.
- Debian packaging is native and repo-local under `debian/`, while RPM
  packaging stays under `packaging/rpm/` with distro-specific rpmbuild
  wrappers. This split is intentional.
