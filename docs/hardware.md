# Hardware configuration

A hardware definition describes the physical device Keymasq can grab and the
source IDs that profiles map. The two stay separate on purpose. Hardware says
*where* a source ID comes from, and a profile says *what to do* with it.

Hardware files live in:

```text
~/.config/keymasq/hardware/<hardware_id>.toml
```

Use the GUI for normal setup. The TOML files are plain text, so you can
inspect them, back them up, and hand-edit them for an advanced fix.

For some device models, **Add New Device** offers a
[hardware preset](hardware-presets.md) that names the controls and groups the
axes correctly. Keymasq ships one for the Steam Deck.

## Mental model

A hardware definition has three parts:

- a hardware ID, used as the profile/config key
- one or more attached evdev event devices
- source controls, which are buttons and keys plus analog inputs like sticks
  and axes

The hardware ID is usually the USB vendor/product pair, such as `046d:c08b`.
When you have two of the same model, the second gets a numbered ID like
`046d:c08b@2`. These IDs are profile keys, so changing one means the matching
profile device layer has to use the new ID too.

Each attached event device has its own `id`, such as `mouse`, `kbd`, or
`if02_kbd`. Buttons and analog inputs point back at that `id` through their
`source` field, which is how a single hardware ID can gather controls from
several event devices without mixing them up.

## Event device detection

Every attached evdev device has a `path`, and the GUI offers two ways to find
it again after a reboot or reconnect.

### Stable Path

Stable Path detection stores a kernel-provided link such as:

```text
/dev/input/by-id/usb-Example_Device-event-mouse
```

This is the preferred method when Linux exposes a useful `/dev/input/by-id`
link, because it points at one specific interface and is easy to read.

Keymasq checks the opened input device's vendor and product IDs against the
hardware configuration before using it. Another device or controller mode can
reuse a stable path, so the path alone does not establish a match. When the
IDs differ, that configuration waits for its matching device without grabbing
the replacement. This also applies to readers already acquired by masking.

Two hardware configurations with different vendor/product IDs can use the same
stable path. Each connects only when the device at that path reports its IDs.
Add each controller mode separately through hardware setup. The check uses the
input device's IDs, which can differ from those of its USB receiver.

### Product ID

Product ID detection stores a logical Keymasq path instead:

```text
keymasq:046d:c08b
```

That isn't a real file. At runtime, `keymasqd` matches live devices by
vendor/product ID plus interface metadata (type, topology hint, capabilities).
Use it when a device doesn't expose a stable `/dev/input/by-id` link.

If you own two of the same model, set the second one up through the normal Add
Device flow so it gets its own hardware ID. The hardware settings dialog won't
switch an event device to Product ID detection while another definition already
uses that vendor/product pair, since that would also need a fresh hardware ID.

## Hardware Settings in the GUI

Open hardware settings from the gear button in a device tab.

![Hardware settings dialog showing attached event devices](assets/screenshots/keymasq_hardware_settings.png)

The dialog lists the hardware name and ID, every attached event device with its
detection control, and the rename, delete, and add/remove actions.

**Device masking** appears below the hardware name and on the final hardware
setup page. In setup, switches take effect after **Save**. When masking is
requested, the page stays open for confirmation or retry, and **Done** closes
it. Cancelling setup before saving does not change device access. Hardware
Settings applies masking changes immediately, using the same saved choice as
the global Device masking overview. Shared receiver interfaces use one switch.
Connection and masking scope appear under **Hardware → Device details**. Errors
offer **Copy diagnostics** there. The masking switches do not open another dialog.

The optional `[hardware].masking_devices` list stores physical attachment IDs so
Hardware Settings can show previously associated masks while disconnected. It
does not enable masking or grant access. The helper still owns mask policy.
Exact device paths and physical connection identifiers take precedence over model
IDs. Ambiguous model-only configurations do not select an arbitrary controller.
The live input's vendor and product IDs must also match the configuration, so a
reused path in another controller mode does not add that mode's masking switch.
See [Device masking](hardware-masking.md) for scope and recovery behavior.

Clicking the identity row (or `Rename`) opens the same rename dialog as the
device tab. Renaming only changes the display name. Hardware IDs, mappings, and
device identity stay the same. `Delete Hardware` uses the normal delete flow and
leaves your global profiles alone unless you also choose to remove the matching
profile layers.

## Connection macros

A device can play one saved macro when it connects and another when it
disconnects. With a **Run Command** action, this runs a command at that moment,
for example to set lighting or DPI, or to turn a virtual gamepad on only while
its controller is there. Set them under **Connection macros** in Hardware
Settings:

- **Connect Macro** plays once when the device connects.
- **Disconnect Macro** plays once when the device has been gone for the
  **Disconnect Delay**.
- **Disconnect Delay** is 10 seconds by default. If the device returns sooner,
  neither macro plays, which covers a loose cable or a Bluetooth controller that
  briefly loses its connection. Even at 0, Keymasq waits about 2 seconds, because
  turning device masking on or off can reconnect the device for a moment.
- **Play Disconnect Macro at Startup** is on by default. If the device is absent
  when `keymasq-session` starts, the disconnect macro plays after the delay, but
  not before 10 seconds. The device may have left while Keymasq was not running,
  for example after a shutdown, a crash or a power loss. Turn this off for a macro
  that should only play when you really disconnect the device, such as one that
  shows a notification.

Click a macro row to search the Macro Library and choose a saved macro. The clear
button on the row removes it.

Both macros work without any mappings or active profile for the device. They use
the same queue as
[profile activation macros](profiles.md#run-a-command-when-an-app-gets-focus),
so the 100 ms gap and the advice about slow commands apply here too. Unlike
those, they can contain profile actions.

### Example: a virtual gamepad that follows its controller

Some games only look for controllers at launch, so virtual gamepads normally
stay connected all the time. To connect one only while its controller is there:

1. In **Macro Manager**, create a macro with a **Run Command** action that runs
   `keymasq virtual-devices enable <output_id>`, and a second one that runs
   `keymasq virtual-devices disable <output_id>`.
2. Choose them as the controller's **Connect Macro** and **Disconnect Macro**.
3. Set the delay longer than your controller usually sleeps. Keymasq cannot tell
   a sleeping controller from one you put away. When the disconnect macro plays,
   a running game loses its controller.

### What counts as connecting

- A device that is already connected when `keymasq-session` starts counts as
  connecting. This includes login and restarting the session yourself.
- Restarting `keymasqd` or reloading the configuration does not count for a
  device that stays connected. If a device connects or disconnects while
  `keymasqd` is away, its macro plays afterwards.
- Choosing a macro for a device that is already connected does not play it. It
  plays the next time the device connects.
- Grabbing or releasing a device, switching profiles, hiding its original input
  and [device masking](hardware-masking.md) do not count.
- No disconnect macro plays when you log out or stop the session. With **Play
  Disconnect Macro at Startup**, it plays at the next start if the device is gone.
- After waking from sleep, a device that has not returned within the delay
  counts as disconnected.

### Limits

- Keymasq sees input devices, not batteries or radio links. A wireless receiver
  that keeps its input devices while the mouse or controller is off stays
  connected until you unplug the receiver.
- Several devices of the same model
  [cannot be told apart reliably](troubleshooting.md#duplicate-hardware-cannot-be-identified-reliably).
  The first one to connect takes the first free hardware ID, starting with those
  that active profiles use, and keeps it until it disconnects. `045e:028e@2` is
  therefore not a specific controller, and two identical controllers can swap
  macros after a reconnect or a restart. Devices that use Stable Path with
  distinct links always keep their own.
- If two identical controllers connect before a profile maps them, remapping can
  assign their hardware IDs the other way round. Unplugging one then plays the
  macro of the other.
- If two identical controllers each have several event devices, such as a gamepad
  and a motion sensor, these can get mixed up between the two. A connect or
  disconnect macro can then be missed while the other controller is connected.
- If only one hardware ID exists for several identical devices, it stays
  connected until the last of them is gone.

## Adding and removing event devices

`Add Event Device` attaches another raw evdev device to the same hardware ID
through the Add Device dialog in raw evdev mode. Use this for hardware that
exposes more than one interface, like a mouse with an extra keyboard endpoint.
Selecting a controller motion interface also adds its gyroscope and
accelerometer axes to the hardware layout, so it appears under Motion
Normalization as soon as the hardware is saved.

Each device row has a remove button. Removing a device drops its evdev entry and
the controls whose `source` points at it, including an attached motion sensor.
It can also clear the profile mappings for those controls. Controls from the
other attached devices are untouched.

## Switching detection methods

Each event device row has a compact toggle:

```text
Stable | Product
```

![Product ID detection selected for a hardware event device](assets/screenshots/keymasq_hardware_product_id_detection.png)

`Stable` uses the `/dev/input/by-id` path, and `Product` uses the logical
`keymasq:<vendor_id>:<product_id>` path. If a device is on Product detection and
no stable by-id link is known, `Stable` is greyed out, and the tooltip explains
whether the device is disconnected or simply has no `/dev/input/by-id` link.

Switching saves the hardware file and reloads the session. Existing mappings
keep working because they refer to the hardware ID and source control IDs, never
to the evdev path string.

## Keyboard LEDs and other output feedback

Keymasq creates a dedicated passthrough virtual device for each grabbed evdev
interface. The passthrough device keeps the source interface's LED and sound
capabilities. Keymasq forwards output events written to that virtual interface
only to its corresponding physical interface, so applications can still
control device indicators and bells.

The shared synthetic keyboard does not advertise LED or sound capabilities.
Synthetic mouse and gamepad outputs do not advertise force feedback. Force
feedback is available only through a passthrough clone backed by compatible
physical hardware.

## TOML reference

```toml
[hardware]
name = "Logitech G502 Hero"
vendor_id = "046d"
product_id = "c08b"

[hardware.evdev]
devices = [
  { path = "/dev/input/by-id/usb-Logitech_G502_Hero-event-mouse", id = "mouse", type = "mouse" },
]

[[hardware.layout.buttons]]
id = "btn_back"
label = "Back"
evdev = "btn_side"
source = "mouse"

[[hardware.layout.buttons]]
id = "wheel_up"
label = "Scroll Up"
evdev = "rel_wheel"
evdev_code = 8
evdev_value = 1
type = "wheel"
source = "mouse"

[[hardware.layout.analogs]]
id = "left_stick"
label = "Left Stick"
type = "stick"
source = "joystick"

[[hardware.layout.analogs.axes]]
role = "x"
evdev = "abs_x"
evdev_code = 0
```

`[hardware]`

- `name`: display name
- `vendor_id` / `product_id`: ID strings
- `hardware_id`: optional explicit profile/config key, usually for duplicates
  such as `046d:c08b@2`
- `image`: optional image filename
- `connect_macro` / `disconnect_macro`: optional saved macro names, see
  [Connection macros](#connection-macros)
- `disconnect_delay_s`: whole seconds a device must be gone before
  `disconnect_macro` plays, from 0 to 3600. Defaults to 10
- `disconnect_macro_at_start`: play `disconnect_macro` when the device is absent
  at session start. Defaults to `true`

`[hardware.evdev].devices`

- `path`: `/dev/input/by-id/...`, `/dev/input/by-path/...`,
  `/dev/input/eventN`, or logical `keymasq:<vendor_id>:<product_id>`
- `id`: source interface ID used by controls
- `type`: `keyboard`, `mouse`, `gamepad`, or `other`
- `phys`: optional kernel physical/topology hint
- `capabilities`: optional capability list used for Product ID matching

A `mouse` event device, or one whose capabilities include `rel_x` and `rel_y`, adds the
`pointer` source for [Pointer Movement](pointer-movement.md). It needs no layout entry.
Don't use `pointer` as the ID of a button, analog input, or motion sensor. If a control
already has that ID, it keeps its mappings and the hardware has no Pointer Movement.

`[[hardware.layout.buttons]]`

- `id`: source ID used in profile mappings
- `label`: display label
- `evdev`: evdev name such as `btn_side`, `key_f13`, or `rel_wheel`
- `evdev_code`: optional numeric evdev code
- `evdev_value`: optional value, used for wheel direction
- `source`: optional event device or native source `id`
- `zone`, `row`, `col`, `type`: optional UI/layout metadata

`[[hardware.layout.analogs]]`

- `id`: source ID used in profile mappings
- `label`: display label
- `type`: `stick` or `axis`
- `source`: optional event device `id`
- `axes`: axis definitions with `role`, `evdev`, optional `evdev_code`, and
  optional calibration fields. `invert = true` reverses a stick axis for every
  mapping that uses it. The same setting is the **Invert** switch in
  [Edit Analog Input](gamepad.md#editing-an-existing-analog-input).

`[[hardware.input_sources]]`

- `id`: source ID used by controls, like an event device `id`
- `driver`: bundled native driver, `8bitdo-ultimate2` or `steam-deck-touch`
- `companion_of`: optional event device `id` that selects the physical controller
- `phys`: optional kernel physical/topology hint
- `backend`: `hidraw` (default) or `hid-bpf`
- `enabled`: `false` turns the source off without removing its controls

Steam Deck touch buttons use `evdev = "btn_touch_ls"`, `"btn_touch_rs"`,
`"btn_touch_lp"`, or `"btn_touch_rp"` with the native source as `source`. See
[Native input drivers](input-driver-design.md).

## Profile interaction

Profiles map hardware source IDs:

```toml
[devices."046d:c08b".mapping.btn_back]
action = "keyboard"
target = "key_1"
```

Here `046d:c08b` is the hardware ID and `btn_back` is the button ID. Event
device paths never appear as profile keys. See [Profiles](profiles.md) for
layering and merge behavior.

## Controller output

Choose passthrough or a virtual controller during setup or in Hardware Settings.
Hover over the Controller output group for routing guidance.
In `[hardware]`, `default_output` defaults to `"passthrough"` and accepts virtual
output IDs such as `"virtual-gamepad-1"`. This setting applies across profiles,
even with none active. Virtual routing forwards
matching button and axis codes, scales axis bounds, and drops unsupported inputs.
Mappings override individual inputs. See [Controller output](gamepad.md#default-controller-output).
