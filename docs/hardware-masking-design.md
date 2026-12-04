# Hardware masking design

This is the engineering reference for [hardware masking](hardware-masking.md).
It records how the privileged transaction, the daemon-side coordination, and
recovery behave. [security.md](security.md) describes the trust boundary of the
root job.

## Components

`keymasqd` owns masking reservations, confirmation deadlines, saved preferences,
and reconnect handling. There is no separate masking daemon. For privileged
operations it starts a short-lived `keymasq-hardware@.service` job through
systemd. The job invokes the existing `keymasq-helper hardware-operation` entry
point, resolves the selected attachment again, records permissions and driver
bindings, and installs runtime udev rules. The root process exits when the
operation ends. Listing hardware and monitoring unchanged masks do not start
privileged jobs.

Source hiding for grabbed gamepads uses the same job path for its
`udevadm trigger` calls. The daemon owns the hiding flags under
`/run/keymasq/hidden` and `/run/keymasq/hidden-hardware`. A `trigger` job only
re-runs udev rules for validated `event*`/`js*` names or for the whole input
subsystem, which is why `keymasqd` needs no capability of its own.

Within the daemon, `HardwareMasking` owns the monitor loop and lifecycle
cleanup. `MaskCoordinator` manages independent `MaskReservation` policies,
deadlines, and transaction locks. `MaskRuntime` owns each reservation's readers
and remapping retries. `MaskRegistry` tracks runtime path ownership as
interfaces move between reservations and hardware configurations. The
coordinator uses a narrow backend interface. `SystemdMaskBackend` submits
privileged jobs, while `LinuxMaskBackend` implements the root transactions. Both
use the same read-only inventory helpers. The daemon and GUI share the mask
phase and lifecycle definitions.

## Request budgets

Activation allows 90 seconds to quiesce input, complete the bounded hardware
job, and acquire replacement readers. A manual trial then has a separate
30-second confirmation window, and refreshing interfaces during a manual trial
does not extend it. The daemon allows 75 seconds for a systemd job request.
Session requests allow 160 seconds so an in-flight job can finish before a
recovery job runs. The GUI allows 165 seconds for the session response.
Inventory requests use the same allowance because they can queue behind
administrative work.

## Access rules

The rules reserve the selected device's hidraw, usbfs, evdev, and legacy
joystick nodes for root and the dedicated `keymasq` account. They remove desktop
ACLs and match the USB port, model, and serial when present, or the specific
non-USB HID instance. The final rule strips ACLs before applying the mode. On a
node that an earlier rule left with an ACL mask, `chmod` changes only the mask
entry, so stripping afterwards would re-expose the earlier group entry and the
node would verify as mode 0600. They exclude virtual outputs. Bluetooth and
other HID reservations cover hidraw and input nodes. Rule filenames include the
attachment ID, so restoring one mask cannot remove another mask's rules.

The rules apply to driver bind and unbind events as well as add and change
events, so later driver events cannot reapply the ordinary desktop access
policy. Temporary USB connection numbers remain part of transaction validation,
but are not permission-rule matches.

The job sandbox permits writes to its own records, hardware request files,
runtime udev rules, and the existing `hidden` and `hidden-hardware` directories
under `/run/keymasq`. Recovery removes stale evdev hiding markers there before
restoring permissions. The rest of `/run/keymasq` remains read-only in the job.

## Permission baselines

Before arming rules for a connected device, the helper records its ownership and
static ACLs. Recovery restores and reads back that baseline, then lets current
udev policy grant desktop access. Saved ACLs never overwrite the result of that
policy pass. On nodes tagged `uaccess`, current desktop policy manages
named-user grants, and recovery does not replay them from the snapshot.
Configure permanent user grants on those nodes through udev rules so recovery
reapplies them. Recovery preserves static group ACLs and ACLs on nodes without
`uaccess`. Removing a desktop grant also preserves any ACL mask restriction on
the owning group's effective permissions.

Nodes first created while a saved mask is already armed have no earlier
permission record. Recovery resets them to `root:root`, mode `0600`, without
extended ACLs, then applies current udev policy. Permission restoration failures
retain the recovery journal and report an error for retry.

## Takeover

Permissions alone cannot revoke existing raw handles. The helper first waits for
the daemon to release this attachment's physical and native readers. It then
applies access restrictions and unbinds and binds the actual HID drivers
discovered in sysfs. A HID interface that no driver has claimed, such as the
second interface of a Logitech G29 wheel, publishes no endpoints and is left
as it is. If the bound drivers differ from the recorded ones once the rules
apply, the takeover stops with an error, because endpoints published in between
would not be replaced. USB input interfaces without a HID layer, such as those
managed by `xpad`, use the same handshake, journal, and driver rebind on the USB
bus. Discovery follows input ancestry rather than a model or driver allowlist.
The helper does not rebind sibling audio and storage interfaces. USB hubs,
including composite devices with a hub interface, cannot be masked. Discovery
does not include input interfaces belonging to downstream USB devices.

The removed endpoints invalidate existing application handles, and ordinary
applications cannot reopen the replacements. Unrelated readers keep running
during takeover. The helper records every binding for recovery and verifies that
the expected interfaces return. If they cannot be recreated, the trial restores
access with an error. Before verifying ownership, the helper triggers a change
event for the attachment and waits for it. It does so because devtmpfs publishes
replacement nodes as root before udev applies the rules, and a bare settle after
the driver bind can return before udevd has queued their add events. A fast
single-interface rebind, typical for Bluetooth, exposes that window.

When an existing direct USB handle prevents a HID rebind from completing
takeover, the helper cycles the selected device's individual USB port. It
installs the access rules first, then records the port path and its filesystem
identity before disabling it. Re-enumeration invalidates old usbfs handles and
recreates the HID and input drivers under the armed rules. The helper updates
the reservation to the new connection generation before handing it back to the
daemon. This also handles applications that detached the kernel HID driver.

A port cycle interrupts all functions on that USB device. The helper refuses
hubs as targets and hubs with ganged power switching, and never falls back to
cycling a parent hub. Cancellation and crash recovery re-enable the recorded
port before restoring access. Recovery does not operate on a replacement hub at
the same path.

The built-in Deck controller retains its tested main `hid-steam` interface
transition. The helper disables hid-steam's lizard mode for the reservation,
then restores its previous value during recovery. That setting is module-wide,
so other hid-steam controllers without a client such as Steam also lose their
firmware mouse and keyboard emulation while the Deck is masked. The inventory
reports this so the GUI can warn. Only one Deck reservation may own the saved
mode at a time. A lock serializes Deck admission across concurrent jobs, and
masking a Deck is refused while another Deck reservation journal exists or a
sibling journal cannot be read. For that Deck transition, existing auxiliary HID handles require
the USB port takeover because only the main interface is rebound in the ordinary
path. Other devices do not read or change lizard mode.

## Disconnects and interface changes

Confirmed USB masks keep their rules armed while the device is unplugged. The
next connection receives the restrictions during initial udev processing, before
the desktop is granted access. Normal disconnection does not suspend the saved
USB mask or remove its rules. The saved selector also allows enabling an already
confirmed mask while unplugged. Without a serial number, that saved selection
identifies the port and model.

The rules stay armed when a wireless controller connects to or disconnects from
a confirmed USB receiver while Keymasq reacquires its changed input interfaces.
For interface changes on the same USB connection, Keymasq verifies the existing
mask and reacquires readers without rebinding drivers or cycling the receiver.
This preserves gamepad nodes that the kernel creates when a wireless controller
returns.

The helper removes armed rules on unmasking, owner failure, or service shutdown,
including when all masked devices are offline. While Keymasq is stopped, the
original devices remain available. Startup arms saved rules for the
authenticated session and performs takeover if applications already opened a
connected device. If a USB reconnect returns without its input drivers, recovery
still removes masking rules, restores permissions, and applies current udev
policy. The journal remains for retrying driver repair. Recovery never applies
bindings from the old connection to a replacement connection.

## Reconciliation of saved masks

Automatic startup is a reconciler, not a retry loop. Each heartbeat the
coordinator scans sysfs once for all reservations and compares each saved policy
with observed presence. A presence transition resets that reservation's backoff.
The coordinator classifies failures by the helper's error code.
`selector_missing` and `selector_invalid` mean the record cannot be armed
offline, and the coordinator parks it until the device is connected and
confirmed. Every other failure backs off from two seconds, doubling to one
minute. An explicit switch-on or Retry resets the delay. The daemon checks for
the root-recorded selector before submitting an arm job, so an incomplete record
never starts privileged work.

The daemon subscribes to kernel uevents over an unprivileged netlink socket and
rescans immediately when USB, HID, input, hidraw, or Bluetooth devices change.
The same events decide when an active mask rechecks that its attachment,
generation, and interfaces are unchanged. With that subscription the periodic
rescan and recheck run once a minute as a safety net. Without it, or after the
socket fails or overflows, the daemon rescans every heartbeat. Deadlines still
tick every second. Policy files record when the device was last seen.

## Runtime readiness

`keymasqd` acquires the resulting input interfaces through its normal runtime.
For evdev sources, Keep becomes available after every reserved interface has a
live reader and each emitting interface has a passthrough output or its
configured virtual output. A deliberately disabled virtual output and motion
observation do not require an output. A missing interface, stopped reader, or
failed configured output restores access. Readiness checks wait for routing
transactions to finish. The existing session reevaluation applies saved hardware
routes after takeover, including during automatic startup.

A device with only hidraw endpoints can be reserved without a decoder or virtual
output. That reserves access, but interpreting proprietary reports still
requires an input driver. The daemon monitors endpoint disappearance or changes,
including for hidraw-only masks. Turning off or unplugging a controller, changes
to its interfaces, and ordinary trial expiry release only the affected readers.

When masking quiesces or restores the interfaces of an ordinary hardware
configuration, that release does not arm the model's hotplug-hiding flag, unlike
a normal disconnect of a still-desired gamepad. The reservation's access rules
own the replacement nodes, recovery clears stale hiding markers, and the
session's reapply re-derives hiding for the configuration afterwards.

Removing a profile preserves the hardware's default route. Removing the hardware
configuration returns its reserved interfaces to ordinary setup passthrough.
Changing the default output releases held output state and keeps the physical
interfaces grabbed throughout the change. Disabling or removing a virtual output
keeps the physical mask and input readers active, and the daemon drops inputs
routed to the absent output. Button and analog learning use the reserved input
stream with output suppressed and do not release the mask.

## Failure recovery

Runtime failure restores physical access before retrying remapping. The daemon
releases the affected reservation's readers, and unrelated readers stay running.
Retry starts after two seconds, doubling up to one minute. Thirty seconds of
healthy masking resets it. Invalid saved masking state disables automatic
masking for that attachment while physical recovery still runs.

Emergency reset first prevents new grabs, neutralizes ordinary output, and
releases input devices. A controller cleanup failure does not skip other
devices, and physical masking recovery runs afterward, including for masks with
no runtime readers. When physical recovery completes, the session reapplies
profiles even if the device list has not changed. This does not clear an
existing global remapping stop. Before system suspend, the daemon attempts
ordinary output neutralization before masking cleanup, and both steps run even
if either fails. With no active masking state or pending recovery records,
emergency reset behaves like an ordinary reset.

Systemd watches `keymasqd` with a 20-second watchdog. Heartbeats run on the
input event loop and stop if that loop blocks. Waiting for a bounded hardware
job or its coordinator lock does not suppress them. On watchdog expiry systemd
kills the daemon, releasing every evdev grab and virtual output, then runs
`keymasq-helper recover-hardware`. The same cleanup runs after normal service
shutdown, and stopping the daemon stops its outstanding hardware jobs first.
Startup also runs recovery before opening input devices, and fails if recovery
is incomplete. Unexpected masking monitor errors stop remapping and attempt
physical recovery. The daemon logs cleanup errors and the monitor keeps running.

`systemctl stop` reports success even when `ExecStopPost` recovery fails, so
package removal does not rely on it. Every package format runs
`keymasq-helper prepare-removal` before deleting files: the Debian `prerm`, the
RPM `%preun`, an Arch `PreTransaction` alpm hook with `AbortOnFail` (pacman
ignores install script failures), and the AppImage uninstaller. The command
stops `keymasqd`, requires the unit to be inactive or failed, and runs the same
recovery. If recovery is incomplete, it fails, and the package manager keeps the
package so the helper remains available. After recovery succeeds, it removes
only the `u:keymasq` ACL entry from uinput, input, and hidraw nodes. The
post-removal scripts then retrigger udev so the remaining rules set owner,
group, and mode.

## Saved state

The daemon stores the confirmed startup preference in
`/var/lib/keymasq/masking/reservations/<attachment-id>/policy.json`, bound to
the authenticated desktop UID. The root job stores the selector it discovered
during activation in `/var/lib/keymasq-masking/reservations/<attachment-id>/`.
Undo journals and ACL restore files live under
`/run/keymasq-masking/reservations/<attachment-id>/`. The journal restores an
interrupted operation. It does not authorize startup. Each reservation has its
own `suspended` file. The top-level `suspended` file is reserved for an explicit
emergency stop of all remapping.

If an undo journal is damaged, recovery still removes that reservation's runtime
rules. Separately saved attachment records must agree and match the current
physical device before recovery removes hidden markers, restores a valid saved
permission baseline, or reapplies current udev policy. A missing or conflicting
identity never authorizes changes to a replacement device. The damaged journal
and supporting records remain in place for diagnosis and retry. Restoring access
permissions does not establish the lost USB-port or original driver state, so
recovery still reports an error and daemon startup remains blocked. The error
identifies the journal and any access-restoration steps that failed.

## Trying a worktree build

Install the branch's hardware job unit and Polkit rule, then run
`./scripts/dev.sh`. The development launcher runs the daemon in the foreground
as `keymasq` (see `DEVELOPMENT.md`). It installs no service overrides or rules
and has no watchdog. The installed hardware job unit also supports a foreground
daemon, and starting a job does not start the installed daemon service. A clean
foreground exit restores hardware access through those jobs.

Open Device masking, turn a device on, and try its controls during the first
confirmation countdown. Without Keep masking, access restores automatically.
Daemon logs appear directly in its terminal. Inspect hardware job failures with
`journalctl -u 'keymasq-hardware@*'`. After stopping the development workspace,
start `keymasqd` to use the installed code.
