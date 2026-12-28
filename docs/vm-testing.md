# Manual VM test gates

Keymasq's NixOS VM integration suites are manual gates by design. They are too
resource-heavy for the regular CI flow, so CI does not run them and there is no
plan to add them there. Instead, someone must run them by hand at three points:

- before opening a pull request (contributor)
- before merging a pull request (maintainer)
- before tagging a release (maintainer)

The person running the gate picks the suites from the matrix below based on
what the change touches. "Not required" never means "not allowed", so run more
when in doubt.

## The suites

| Suite | Command | Documented in |
| ----- | ------- | ------------- |
| Daemon/session runtime | `./scripts/integration.sh daemon-session` | [daemon-session-integration-test.md](daemon-session-integration-test.md) |
| Masking behavior | `./scripts/integration.sh masking-behavior` | [masking-vm-tests.md](masking-vm-tests.md) |
| Masking recovery | `./scripts/integration.sh masking-recovery` | [masking-vm-tests.md](masking-vm-tests.md) |
| AppImage/Brotway artifact | `scripts/test-appimage-brotway <Keymasq.AppImage>` | [AppImage/Brotway artifact gate](#appimagebrotway-artifact-gate) |
| AppImage upgrade from v0.20.0 | `scripts/test-appimage-upgrade <Keymasq.AppImage>` | [AppImage upgrade gate](#appimage-upgrade-gate) |
| Listener VM matrix (all compositors) | `./scripts/integration.sh listeners` | [listener-vm-tests.md](listener-vm-tests.md) |
| Single listener VM | `./scripts/integration.sh <gnome\|kde\|hyprland\|niri\|xfce\|cosmic\|sway\|mango\|gamescope\|gnome-bridge>` | [listener-vm-tests.md](listener-vm-tests.md) |
| Documentation screenshots | `scripts/check-doc-screenshots` | [screenshots.md](screenshots.md) |

List every integration shortcut with `./scripts/integration.sh --help`.
`./scripts/integration.sh all` runs the daemon/session suite, both masking suites,
and the full listener matrix. Run all VM suites on a Linux host with KVM acceleration.

The suites run Keymasq on the default Python version in nixpkgs. Add
`--python 3.15` to run them on another supported version. The AppImage and
screenshot gates have no such option.

## Which suites apply to which change

| Change category | Typical paths | Required manual gate |
| --------------- | ------------- | -------------------- |
| Daemon / remap runtime | `keymasq/keymasqd/**` | `daemon-session` |
| HID-BPF native input and root handoff | `keymasq/keymasqd/input_sources/bpf.py`, `keymasq/keymasqd/input_sources/hid_bpf_attach.py`, `keymasq/keymasqd/input_sources/transports/hid_bpf.py`, `keymasq/keymasqd/input_sources/drivers/steam_deck_touch.py`, `keymasq/keymasqd/fd_handoff.py`, `keymasq/masking/operations.py`, `systemd/keymasq-hardware@.service` | `daemon-session`. Its `hid-bpf-steam-deck-touch` scenario is the only VM coverage of this path; run it alone with `--scenario hid-bpf-steam-deck-touch` while iterating, then the full suite |
| Session broker, profiles, recording | `keymasq/session/manager/**`, `keymasq/session/*.py` | `daemon-session` |
| Hardware masking and recovery | `keymasq/masking/**`, `keymasq/keymasqd/hardware_masking.py`, `keymasq/keymasqd/masking_registry.py`, `keymasq/session/manager/command/hardware_masking.py` | `daemon-session`, `masking-behavior`, and `masking-recovery` |
| Masking VM fixtures and assertions | `nix/masking-*` | `masking-behavior` and `masking-recovery`, in addition to the Nix/VM infrastructure gates below |
| Compositor listeners | `keymasq/session/listeners/**`, `keymasq/session/wayland_protocols/**` | Listener VM test(s) for the affected compositor(s). Shared listener-path or Wayland-protocol changes need the full `listeners` matrix |
| Shared code, IPC, models | `keymasq/common/**` | `daemon-session` and the full `listeners` matrix |
| GUI and assets | `keymasq/gui/**`, `assets/**` | `scripts/check-doc-screenshots`, or include the regenerated screenshots in the PR |
| GNOME Shell extension | `gnome-extension/**` | `gnome-bridge` and `gnome` |
| Supported Python versions, Python dependencies | `pyproject.toml`, `flake.nix`, `flake.lock` | `all`, and `all --python <version>` for the newest supported version |
| Nix/VM infrastructure | `flake.nix`, `flake.lock`, `nix/**` | `daemon-session` and the full `listeners` matrix |
| Services, udev, packaging payload | `systemd/**`, `udev/**`, `sysusers.d/**`, `tmpfiles.d/**`, `polkit/**`, and packaged copies of these payloads (for example `packaging/appimage/assets/**`) | `daemon-session` |
| AppImage Brotway payload, runtime, or test harness | `packaging/appimage/**` Brotway artifact, dependency collection, launcher, installer/runtime layout, or GUI startup integration. Also `nix/appimage-brotway-integration-test.nix`, `nix/appimage-brotway-integration-test/**`, `nix/appimage-deck-node.nix`, and `scripts/test-appimage-brotway` | Build the candidate AppImage and run `scripts/test-appimage-brotway <artifact>` |
| AppImage installer, updater, or integration payload | `packaging/appimage/runtime/keymasq-appimage-runtime.sh`, `packaging/appimage/assets/**` units, polkit and udev rules, `nix/appimage-upgrade-integration-test.nix`, `nix/appimage-upgrade-integration-test/**`, `nix/appimage-deck-node.nix`, and `scripts/test-appimage-upgrade` | Build the candidate AppImage and run `scripts/test-appimage-upgrade <artifact>` |
| Gate harness scripts | `scripts/integration.sh`, `scripts/check-doc-screenshots`, `scripts/update-doc-screenshots` | Run the changed harness itself. For `integration.sh` that means `daemon-session`, `masking-behavior`, `masking-recovery`, and at least one listener suite. For the screenshot scripts it means `scripts/check-doc-screenshots` |
| Docs, packaging metadata, unrelated tooling only | `docs/**`, `.github/**`, `scripts/**` not listed above, and `packaging/**` metadata that does not ship service/udev payloads | None |

Multi-category changes take the union of the rows they touch. If a change does
not fit a row cleanly, treat it as shared code.

GUI changes only need a VM runtime suite when they also change session or
daemon behavior. The screenshot check is their dedicated gate because the
screenshot VM boots the real daemon and session stack.

## Pull request gate

Before opening a PR, run the suites the matrix requires and record them in the
PR template's Testing section. List any skipped suite with a reason (for
example "docs only").

The merging maintainer is the second gate. Verify that the recorded suites
match the matrix for the final diff, and rerun (or run additional) suites when
the diff grew beyond the original scope.

## Release gate

Before tagging a stable `v*` release, run the full set regardless of what
changed since the last tag:

```bash
./scripts/integration.sh daemon-session
./scripts/integration.sh masking-behavior masking-recovery
./scripts/integration.sh listeners
scripts/check-doc-screenshots
```

The full `daemon-session` run includes the HID-BPF Steam Deck touch scenario,
which emulates a Deck bound by the kernel's `hid-steam` driver. Do not replace
it with a `--scenario` selection for a release.

Prereleases built through the `Package` workflow's manual dispatch should pass
the same gates unless the prerelease exists specifically to test packaging
changes.

Every AppImage release candidate must also pass its artifact-specific gates
after the build:

```bash
scripts/test-appimage-brotway \
  "dist/appimage/Keymasq-0.21.0-x86_64.AppImage"
scripts/test-appimage-upgrade \
  "dist/appimage/Keymasq-0.21.0-x86_64.AppImage"
```

## AppImage/Brotway artifact gate

This gate tests the Brotway runtime bundled in the Keymasq AppImage. It runs
one exact local AppImage file. It does not build or install the Nix Keymasq
package and does not import the Keymasq NixOS module. The assertions live in
`nix/appimage-brotway-integration-test.nix` and the probes under
`nix/appimage-brotway-integration-test/`.

Always run it through the runner:

```bash
scripts/test-appimage-brotway dist/appimage/Keymasq-0.21.0-x86_64.AppImage
```

The flake only adds the AppImage checks when `KEYMASQ_APPIMAGE_TEST_ARTIFACT` is set
during impure evaluation, so plain `nix flake check` skips it. The runner sets
the variable and passes `--impure`. `builtins.path` copies the AppImage into
the Nix store and makes that store path a derivation input. A one-byte change
to the AppImage is therefore a new test input, and Nix cannot reuse an older
passing result.

The test is x86_64-linux only. The first run also builds or downloads the
NixOS VMs, Chromium, ChromeDriver, Selenium, and Pillow.

The design choices below are deliberate. Keep them when you change the test:

- The test uses two VMs. `deck` is a small systemd-based Steam Deck analogue
  with FUSE and uinput but no Nix-built Keymasq. `browser` runs Chromium and
  Selenium against Brotway's TCP listener on `deck`, so a local curl response
  cannot pass for browser rendering.
- The test installs the real Type-2 AppImage with `--install --user deck`. It
  sets neither `APPIMAGE_EXTRACT_AND_RUN` nor the installer's extracted-source
  test override. An import-only check, a direct `gtk4-broadwayd` HTTP probe, or
  an extracted AppDir launch does not replace it.
- `/proc/PID/maps` of the Keymasq GUI process must show the private
  `lib/gtk4-brotway/libgtk-4.so`. Seeing the library only in `gtk4-broadwayd`
  is not enough.
- The test binds Brotway to `0.0.0.0` so the second VM can reach it. Normal
  AppImage launches default to the loopback-only `127.0.0.1` listener.
- Input is tested as a round trip:

  ```text
  Chromium key events → Brotway WebSocket → gtk4-broadwayd
    → native debug-menu GTK window → Brotway render → Chromium screenshot
  ```

- A separate icon gallery checks that every name in
  `packaging/appimage/assets/gui-icon-names.txt` resolves to the AppImage's
  private theme and decodes.

The upstream Brotway launcher sets `GDK_BACKEND=broadway` only for its direct
GUI child. Keymasq uses that backend to select `Gio.ApplicationFlags.NON_UNIQUE`
so the browser-facing GUI does not activate or replace an existing desktop
Keymasq instance. The AppImage wrapper also forces `DISPLAY` to the resolved
Brotway display instead of inheriting a host display.

On failure, the test prints hashes, the runtime tree, process maps, service
journals, and both browser JSON results into the Nix log, so they survive a
failed derivation. Inside the browser VM, the screenshots and JSON results are
under `/tmp/keymasq-brotway` and `/tmp/keymasq-icon-gallery`.

## AppImage upgrade gate

This gate upgrades a real v0.20.0 AppImage install to one exact local
candidate AppImage, the way installed users update. It shares the impure
`KEYMASQ_APPIMAGE_TEST_ARTIFACT` input and the `deck` VM
(`nix/appimage-deck-node.nix`) with the Brotway gate. The assertions live in
`nix/appimage-upgrade-integration-test.nix` and the input and session probe in
`nix/appimage-upgrade-integration-test/`.

```bash
scripts/test-appimage-upgrade dist/appimage/Keymasq-0.21.0-x86_64.AppImage
```

The baseline is the released `Keymasq-0.20.0-x86_64.AppImage`, fetched from
the GitHub release and pinned by hash. The test runs these phases:

1. It installs v0.20.0 with `--install --user deck` and checks that the
   pre-rename integration exists: the `keymasq-record` wrappers, the
   `50-keymasq-record.rules` polkit rule, and the `com.keymasq.record-macro`
   action.
2. With v0.20.0 running, it creates user state through v0.20.0's own CLI and
   session: a saved macro, a hardware config and profile for an emulated
   gamepad, the enabled profile state, and global settings. It then sets the
   removed `[recording_guard]` keys `unlock_required` and
   `macro_edit_requires_unlock` to `true` in `/etc/keymasq/security.toml`.
3. It publishes the candidate as a signed update manifest under a test key and
   runs the installed `keymasq --self-update`. The v0.20.0 updater therefore
   verifies, stages, and activates the candidate and hands off to the
   candidate's `--refresh-integration`, as on a user's machine.

After the update, the test requires the following:

- The update reports success, and `keymasqd` and the user `keymasq-session`
  restart into the candidate runtime, which `/proc/PID/maps` confirms.
- The installed daemon, hardware job and session units, the hardware polkit
  rule, and the ACL and hide udev rules match the candidate's assets.
- The `keymasq-helper` wrappers call the candidate's launcher and run. The
  `keymasq-record` wrappers, the
  `/etc` copy of `50-keymasq-record.rules`, `50-keymasq-helper.rules`, and both
  helper polkit actions are gone. The candidate runtime still ships an inert
  `50-keymasq-record.rules` for the v0.19 updater.
- `security.toml` is unchanged. Both `keymasqd` and the session log a warning
  for each removed key and keep running, and macro editing works without an
  unlock.
- The profile is still enabled and remaps the gamepad end to end, the macro is
  still listed and plays from its mapping, and the settings are unchanged.
- Disabling and re-enabling the profile under the candidate unhides and hides
  the grabbed gamepad again, and the `keymasq-hardware@` jobs for that
  transition complete without failures.

Hardware masks are not part of this gate. Creating one needs a USB device and
the masking flow, which v0.20.0 does not expose on the CLI. The masking VM
suites cover masks with their own USB fixtures.

## Optional: running the gates on GitHub

The manually dispatched `VM Integration` workflow
(`.github/workflows/vm-integration.yml`) runs the same
`./scripts/integration.sh` suites on a GitHub-hosted runner with KVM. It only
runs via `workflow_dispatch` and is never part of push or PR CI. Use it when a
local KVM host is unavailable. Local runs remain the primary path.
