# Game controller support

Keymasq can remap game controller buttons, sticks, triggers, wheels, and
other analog axes. It can also map keyboard keys and mouse buttons to virtual
gamepad buttons and axis values for games that expect a controller. To drive
a virtual stick from mouse movement, see [Pointer Movement](pointer-movement.md).

## Adding a controller

When you add a game controller in the hardware setup flow, Keymasq detects
its buttons and analog axes from evdev capabilities and creates the hardware
profile automatically. Keymasq adds standard buttons (face, shoulders,
start/select/guide, stick clicks, digital D-pad) when the controller reports
them. The picker shows third-party uinput controllers and wheels when they
report gamepad capabilities. Keymasq's own virtual output devices stay hidden.
Keymasq recognizes them by their `phys` value, which starts with `keymasq/`
(for example `keymasq/keyboard`, `keymasq/virtual-gamepad-1`, or
`keymasq/passthrough/<hardware ID>/<interface>`). Devices created by other
python-evdev tools, such as input-remapper, are ordinary devices to Keymasq: you
can set them up, remap them, and Keymasq notices when they disappear and return.

By default, when Keymasq grabs a physical gamepad, it creates a passthrough
uinput clone for unmapped events. That clone reuses the source controller name
and input IDs, so Steam and other tools see it as the same controller model.
SDL and Steam identify a controller model by bus, vendor, product, version, and
name, not by `phys`, so the `keymasq/` marker does not affect controller
mappings.

If the physical controller reports force feedback, the passthrough clone
advertises the same force-feedback capability set and Keymasq proxies effect
upload, erase, play/stop, gain, and autocenter events back to the grabbed
controller. Hardware motor behavior still depends on the controller driver and
the physical device's own force-feedback support.

Keymasq's synthetic Xbox-style gamepad outputs do not advertise force feedback,
because they have no physical motor to drive. Use the physical controller's
passthrough clone when a game needs rumble.

While the grab is active, Keymasq hides the original physical gamepad source
and leaves the passthrough clone visible. This prevents Steam, SDL games, and
controller pickers from showing two identical controllers where one is the
grabbed-but-silent original. Keymasq restores the physical source when it
releases the grab or stops.

## Default controller output

Choose **Controller output → Default output** during hardware setup or in
**Hardware Settings**, directly below the hardware name. Choose passthrough or
a configured virtual controller, including custom template instances. Setup
starts with passthrough. Choosing a virtual destination opts this hardware into
routing. Existing hardware configurations retain passthrough.

The destination belongs to the hardware and stays the same across profiles.
Routing remains active with no profiles enabled.

Selecting a virtual output grabs the controller interfaces even without
explicit mappings. Those interfaces do not create passthrough clones.
Other interfaces on a composite device retain their normal behavior. The virtual
controller keeps its configured identity and capabilities.

Unmapped buttons use the same numeric evdev button code on the destination.
Unmapped absolute axes use the same axis code, with linear conversion between
the source and destination minimum and maximum values. Saved source bounds
override device-reported bounds. Inputs with no matching destination code, or
axes without usable source bounds, produce no output. Keymasq does not forward
relative and miscellaneous events to the controller output.
Keymasq sends current axis positions when routing starts or the virtual output
is recreated, even if the physical axes have not moved. Mapped axes keep their
explicit actions. Removing saved axis bounds restores the device-reported bounds.

Routing does not infer control roles or convert between buttons and axes. For
example, a digital `BTN_TL2` remains `BTN_TL2` and does not drive `ABS_Z`.
`ABS_RZ` remains `ABS_RZ` even when one device calls it twist and another calls
it a trigger. Use ordinary mappings for these exceptions.

Input cards show matching output controls or **No output**. Hover over the output
label for the destination and evdev codes. Click an input to override it.
Explicit mappings retain their own actions and output
destinations. A passthrough mapping cancels a lower-priority mapping and returns
the input to the default route. Analog controls using `same-device` follow the
hardware's default output. With normal passthrough, they use the source
controller's passthrough clone. Explicit physical-controller destinations still
require a passthrough clone.

In the hardware config:

```toml
[hardware]
# Existing identity and layout fields remain here.
default_output = "virtual-gamepad-1"
```

Omit `default_output` or set it to `"passthrough"` for normal passthrough.
Profiles only override individual inputs. They do not change this destination.

An unavailable virtual destination drops default output until it is configured
again. It does not fall back to a passthrough clone. Changing the route releases
the previous output and reopens the affected controller interfaces. Disconnects
and virtual-output reconfiguration also release tracked buttons and axes.
Default routing does not add force feedback to virtual controllers.

## Button mapping

When you add a controller, Keymasq creates controls from its advertised
capabilities, including joystick buttons, extra gamepad buttons, hats, and
individual axes. Familiar gamepad controls keep their standard labels. Flight
sticks use stick, twist, and throttle labels. Other controls use readable evdev
names. Keymasq does not change existing saved hardware configurations
automatically.

For masked or otherwise unreadable input nodes, setup uses the daemon's
capability inventory. Numeric names such as `EV_KEY_304` and symbolic names
such as `btn_south` describe the same button. Standard gamepad buttons take
precedence over extra joystick-style buttons when choosing the controller
layout, so the Steam Deck retains its gamepad layout and stick labels.

The device tab keeps the standard gamepad sections and lists remaining buttons
under Additional Controls. In the key selector, grab a physical controller to
load its available output controls and resolved axis calibration. Flight sticks
use the flight-stick picker, with additional buttons in its searchable list.
For hardware with multiple gamepad interfaces, the picker offers only controls
on the first grabbed interface with a passthrough output, matching the output
router. Choosing a different destination interface is not currently supported.
The picker does not offer axes without known ranges.

To remap a button, click it in the grid on the device tab and pick an
action. Each button supports the same options as keyboard/mouse mappings,
including rapidfire and tap (see [Actions](actions.md)).

![Gamepad device tab with buttons and analog controls](assets/screenshots/keymasq_gamepad_device.png)

### Axis output

You can map any key or button to a gamepad axis value. This is useful for
binding keyboard keys to stick or trigger output. The mapping sends a fixed
axis value while the source is held and returns to neutral on release.
Physical targets use their resolved center or rest value for release, tap,
rapidfire, and cleanup. Percentage shortcuts use the same calibration, including
the grab-time sample for an automatic rest. If rest is unavailable, percentage
shortcuts are disabled and exact raw-value entry remains available.

Triggers are analog axes, not buttons. Gamepad button mappings do not
produce trigger output. Use axis mappings instead.

![Gamepad action selector with buttons, triggers, and sticks](assets/screenshots/key_selector_gamepad.png)

### Steam Deck touch inputs

The Steam Deck's sticks have capacitive touch sensors, and its trackpads report
whether a finger rests on them. The kernel driver reports neither, so Keymasq
reads them through a small bundled in-kernel program. **LS Touch** and
**RS Touch** appear in the Sticks section next to the stick clicks, and
**LP Touch** and **RP Touch** in the Trackpads section. A touch behaves like a
held button: it presses while a thumb rests on the stick or pad and releases
when the thumb lifts. The controller never reports a stick and the trackpad on
the same side as touched at the same time: touching the stick releases that
side's pad touch, so a combo that holds both never triggers.

New Steam Deck setups include all four touch inputs. For an existing Steam Deck
configuration, open Hardware Settings, choose **Add Event Device**, and add
**Steam Deck touch**. It pairs with the controller and adds the touch inputs it
does not have yet. Touch inputs can be renamed but not deleted. Learn Buttons
ignores them, because a thumb touches a stick or pad before it clicks or moves.

Touch inputs accept the same actions as other buttons. A common use is gyro
aiming only while a thumb rests on the right stick or right pad; see
[Gyro while touching a stick](motion-controls.md#gyro-while-touching-a-stick).

Touch inputs need Linux 6.11 or later with `CONFIG_HID_BPF`, which SteamOS 3.7
and later provide. Debian 13 needs a trixie-backports kernel. When Steam takes
over the controller, the kernel driver removes the controller's input devices.
Use [hardware masking](hardware-masking.md) to keep the Steam Deck with Keymasq.
See [Native input drivers](input-driver-design.md) for details.

## Analog Controls

Analog Controls let you map sticks, triggers, and other analog axes to
mouse movement, keyboard/button actions, or gamepad output. They are
reusable configs. Create one and assign it to any analog input across
devices and profiles.

Keymasq saves configs in `~/.config/keymasq/analog_controls/`. Manage them
from the **Analog Controls** dialog in the main menu.

### Learning analog inputs

Setup pairs X/Y into a stick and, for gamepads, RX/RY into the right stick.
Each complete hat X/Y pair becomes a two-axis control. Pairs must come from
the same interface. Flight-stick rotation axes and all unmatched axes remain
individual controls. Motion sensor axes are handled separately.

Setup saves advertised minimum and maximum values. Centered sticks and
flight-stick rotation axes use the range midpoint as an initial center.
The current axis position is not saved as calibration. Use **Learn Analog**
to adjust calibration or change grouping, for example by deleting a stick
and re-adding its components as individual axes.

1. Open the **Device** tab for your controller.
2. Click **Learn Analog**.
3. Choose the input type:
   - **Stick** — a 2D input like a thumbstick (captures two axes)
   - **Generic Axis** — a 1D input like a trigger, slider, or pedal
4. Give it an ID and label (e.g. `left_stick` / "Left Stick").
5. Start the capture and move the physical control through its full range.
6. Review the detected axes: evdev code, min/max values, and center or rest
   position. Edit if needed.
7. Save. The input is now available for remapping.

Right-click a learned analog input label on the device tab to rename or
delete it.

### Editing an existing analog input

Right-click an analog input's name in the device tab to open **Edit Analog Input**.
You can rename it and edit each axis's minimum, maximum, and center for a stick
or rest position for a single axis. Values are raw axis units. Leaving a field
blank removes that override and lets runtime calibration supply it. Minimum must
be less than maximum, and an explicit center/rest must lie within the supplied
bounds. The dialog shows the source interface and axis codes for reference.

Each stick axis also has an **Invert** switch. It reverses that axis for every
mapping and analog control that uses the stick, which corrects a device that
reports an axis the wrong way round. Single-axis inputs do not have the switch.
To reverse one of those, use the invert option of its analog control.

Save preserves the input ID, axis assignments, and existing profile mappings.
Cancel leaves the configuration unchanged. Delete remains available in the same
dialog. To change stick grouping or source axes, use Learn Analog.

Blank calibration fields display device-reported bounds when the connected
interface can be identified. Automatic stick center shows the calculated
midpoint of the effective bounds. Automatic single-axis rest shows the daemon's
grab-time sample when available. The editor does not treat the current axis
position as rest or estimate unavailable values. These hints are not saved as
overrides unless you enter a value.

### Assigning an analog control

Open the **Device** tab and select the analog input. The mapping dialog opens
on the **Presets** tab when no analog controls exist yet.

For a quick start, click a preset row. Stick presets are Mouse Move, Mouse
Area, Touchpad Mouse, Scroll Wheel, and WASD Keys. Trigger presets are Trigger
Left Click, Trigger Right Click, Trigger Scroll Up, and Trigger Scroll Down.
Keymasq saves the preset as a normal analog control, maps it to the input, and
closes the dialog. Reopen the input later to fine-tune it or pick others.

![Analog presets tab for a gamepad stick](assets/screenshots/keymasq_gamepad_analog_presets.png)

To use saved controls, select one or more saved configs by name on the
**Analog Controls** tab. Right-click a config (or use **Open Analog Controls…**)
to edit it in the manager. One input can drive multiple configs. Each
receives the same normalized input and handles its output independently:

```toml
[devices."045e:028e".mapping.right_stick]
action = "analog_control"
analog_control_names = ["FPS Mouse", "WASD"]
```

### Input types

| Type | Axes | Normalized range | Use cases |
|------|------|-----------------|-----------|
| **Stick** | X + Y | `-1.0` to `1.0` per axis | Thumbsticks, flight sticks, analog D-pads |
| **Axis** | X only | `-1.0` to `1.0` for signed ranges | Triggers, sliders, pedals, throttles |

### Modes

Each analog control operates in one mode:

#### Mouse Movement

This mode converts analog input into continuous mouse cursor movement. The
stick or axis controls the speed and direction of movement. Tilt further to
move faster.

**Stick settings:**
- **Horizontal Speed** / **Vertical Speed** — maximum pixels per second for
  each axis (can be split or linked)
- **Invert Axes** — flip X or Y direction

**Axis settings:**
- **Speed** — maximum pixels per second
- **Direction** — which way the axis moves the cursor: `left`, `right`,
  `up`, `down`, `horizontal` (both left/right), or `vertical` (both
  up/down)
- **Invert Axis** — reverse the selected output direction

**Shared settings:**
- **Deadzone** — fraction of travel to ignore near center (0.0–0.95)
- **Sensitivity** — output multiplier (0.1–2.0), higher reaches full speed
  sooner
- **Response Curve** — exponent shaping the input-to-output curve
  (0.25–4.0), below 1.0 is faster near center, above 1.0 is slower near
  center

#### Mouse Area (paired analog axes)

Choose **Input Style: Stick** for a physical stick or **Touchpad** for a
controller touchpad. Both use the same position-based mouse movement.

##### Stick input style

Stick style maps the stick position directly to a cursor position within a 2D
area. The stick controls where the cursor is instead of how fast it moves. Push
right and the cursor moves right. Release and it returns to the origin.

- **Horizontal Radius** / **Vertical Radius** — size of the area in pixels
  from the center point
- **Anchor to a Start Position** — when enabled, the cursor jumps to a
  fixed screen coordinate when the stick first leaves rest, then moves
  relative to that anchor
- **Start Position** — the anchor coordinate. Use **Capture** to click a
  point on screen
- **Deadzone**, **Sensitivity**, **Response Curve** — same as Mouse
  Movement
- **Invert Axes** — flip X or Y

##### Touchpad input style

Choose **Touchpad** style for a controller touchpad whose axes return to exactly
normalized `(0.0, 0.0)` on release. Keymasq lists paired analog axes under
**Sticks**. Select the pad's existing analog input and choose **Mouse Area →
Input Style: Touchpad**, or apply the **Touchpad Mouse** preset to select those
settings.

Touching establishes a reference without moving the pointer. Slide a finger to
move it, then lift and touch elsewhere to continue without a jump. Holding still
keeps the pointer still. Release produces no return movement or inertia.

Changing the mapping starts a new stroke reference while retaining the pad's
current coordinates. If the input stream loses events, Keymasq reads the current
axes from the device. You must lift a finger that is still touching the pad
before movement resumes. A release found during recovery lets the next touch
start normally.

- **Horizontal Movement Scale** / **Vertical Movement Scale** control how far
  the pointer moves for the same finger movement. These can be linked or split.
- **Invert Axes** reverses X or Y movement.

Touchpad style uses linear movement without a stick-center deadzone, response curve,
or start-position anchor. Assign a separate button for clicks and dragging.
It supports controller pads exposed as analog axes, not multitouch gestures.

#### Digital Actions

This mode fires keyboard, mouse, or other actions when the analog input enters
an activation range. Use it to turn a stick into WASD or a trigger into a
button press.

Each threshold defines:
- **Axis** — `x` or `y` (sticks) or `x` (axes)
- **Activation Min / Activation Max (%)** — the input range that presses
  the action
- **Hysteresis (%)** — how far the input must move back out of the
  activation range before the action releases, which prevents flicker at the
  boundary
- **Advanced → Release Min / Release Max (%)** — the exact release range,
  for cases where you need to tune the hysteresis bounds directly
- **Actions** — one or more actions to fire (keyboard, mouse, gamepad, etc.)

The editor shows stick and 1D axis thresholds as percentages from `-100%` to
`100%`. Positive ranges cover one direction, and negative ranges cover the
opposite direction. Multiple thresholds can overlap, and Keymasq evaluates
each one independently. The saved TOML uses normalized `-1.0` to `1.0` values.
See [Analog Controls config format](analog-controls.md) for the field-level
reference.

**Templates** (stick only):
- **WASD** — maps stick to W/A/S/D keys
- **Arrow Keys** — maps stick to arrow keys
- **Mouse Wheel** — maps stick Y to scroll up/down and stick X to side-scroll
  left/right, all with rapidfire

Templates append thresholds to the existing list. You can edit them after
applying.

![Digital action range editor with the WASD template applied](assets/screenshots/keymasq_analog_control_wasd_thresholds.png)

#### Analog Output

For a 1D control, choose an **Output Axis** on the destination: a trigger,
an individual stick axis, a Hat 0 axis, or a learned hardware axis. Output uses
that axis's range and neutral value. **Use Axis Neutral** supplies the default
release value. Disable it for a manual override. Hat output uses three states
with hysteresis. See [Individual axis routing](analog-controls.md#individual-axis-routing)
for direction, scaling, and compatibility details.

This mode routes the analog source to a gamepad axis on a selected output
device. Use it to remap one stick to another, route a trigger to a different
controller, or pass through with adjusted tuning.

- **Output** — target device: a virtual gamepad, the same physical device
  (`same-device`), or another grabbed controller by hardware ID
- **Output Axis** — for 1D controls, choose `Same Axis` or an individual
  supported destination axis, including components of a stick
- **Output Control** — for sticks, preserve the source side, force `Left` or
  `Right`, or select a learned hardware or template stick
- Physical and template-backed virtual outputs use the target axis ranges and
  rest values when available. The built-in standard gamepad uses its standard
  stick range.
- **Output Deadzone** — values below this are sent as centered/released
- **Output Rest** — manual release value when **Use Axis Neutral** is disabled
- **Output Direction** — `Min`, `Max`, or `Both` (1D axes):
  - `Min` maps from rest toward the minimum endpoint.
  - `Max` maps from rest toward the maximum endpoint.
  - `Both` treats the input as signed across the full range.
- **Invert Output Axis** — for 1D axes using `Both`, reverse the signed
  output around the rest value
- **Invert Output Axes** — for stick output, flip X and/or Y independently
- **Sensitivity** — output multiplier (0.1–2.0)
- **Response Curve** — exponent for output shaping (0.25–4.0)

### Tuning: sensitivity and response curve

Mouse Movement, Stick-style Mouse Area, and Analog Output use input shaping.
Touchpad-style Mouse Area uses linear movement without deadzone, sensitivity,
or response-curve shaping. For modes that use shaping, Keymasq first normalizes
the analog input and removes the deadzone, then shapes the result:

```text
distance = magnitude of normalized input
shaped   = clamp((distance ^ response_curve) * sensitivity, 0, 1)
```

- **Sensitivity = 1.0, Response Curve = 1.0** — linear (default)
- **Higher sensitivity** — reaches full output before full physical travel
- **Response Curve < 1.0** — faster response near center, coarser at edges
- **Response Curve > 1.0** — finer control near center, faster at edges
  (good for aiming)

Stick Mouse Movement applies this radially and multiplies the shaped value by
speed. Stick-style Mouse Area shapes each axis independently. Analog Output
maps the shaped value to the target axis range.

### Creating and editing analog controls

Open **Analog Controls** from the GUI main menu. The dialog has two panels:

- The left panel lists all saved analog controls, grouped by type
  (sticks / axes). Use **+** to create or **Delete** to remove.
- In the right panel, edit the selected config's name, description, input
  type, mode, and mode-specific settings.

Start typing while focus is outside an editor field to search the saved Analog
Controls immediately. Ctrl+F and the search button provide the same filter.

![Analog Controls manager dialog](assets/screenshots/keymasq_analog_controls_manager.png)

Use **Save** to apply changes. If you switch selection or close the dialog
with unsaved edits, Keymasq asks whether to save, discard, or keep editing.

## Example profile

```toml
[profile]
name = "Controller Remap"
enabled = true
is_permanent = true
priority = 0

# Button remaps
[devices."045e:028e".mapping.btn_south]
action = "gamepad"
target = "btn_a"

[devices."045e:028e".mapping.btn_east]
action = "gamepad"
target = "btn_b"
rapidfire_enabled = true
rapidfire_hold_ms = 30
rapidfire_wait_ms = 20

# Button to trigger axis
[devices."046d:c548".mapping.btn_back]
action = "gamepad_axis"
target = "abs_z"
value = 255

# Analog control (stick to mouse)
[devices."045e:028e".mapping.right_stick]
action = "analog_control"
analog_control_name = "FPS Mouse"

# Multiple analog controls on one input
[devices."045e:028e".mapping.left_stick]
action = "analog_control"
analog_control_names = ["WASD", "Mouse Wheel"]
```

## Game compatibility

The built-in Xbox output appears as a standard Xbox 360 controller:

- **SDL2/SDL3** — full support
- **Steam Input** — full support
- **Wine/Proton** — works via evdev translation
- **Native Linux games** — works with evdev-compatible games

Template-backed joysticks are exposed through Linux evdev and SDL's joystick
API. Games launched through Steam can open them directly, including through
Wine/Proton when the game supports a joystick. Steam Input itself does not
provide remapping for flight sticks and wheels, so do not expect a joystick
template in Steam's gamepad configurator.

Use [jstest-gtk](https://github.com/Grumbel/jstest-gtk) to verify that
your virtual gamepad buttons and axes are working as expected.

## Technical details

### Virtual gamepads

When you map an input to a gamepad action, Keymasq creates virtual gaming
devices with Linux uinput. The existing virtual gamepads are instances of the
built-in Xbox 360 template.

Keymasq creates one virtual gamepad by default. You can configure 0–4 from
the GUI hamburger menu under **Settings**. Keymasq stores the setting in
`~/.config/keymasq/settings.toml`:

```toml
[gamepads]
virtual_count = 1

[keyboard]
layout = "us"
```

The `[keyboard]` table holds the keyboard layout used for type macros; see
[Type macro template](macros.md#type-macro-template).

You can also change the count with
[`keymasq virtual-devices count`](cli.md#virtual-devices).

If Keymasq cannot write the setting to disk, the requested count remains active
for the current session and Keymasq warns that it may revert after a restart.

Each standard numbered virtual gamepad uses Xbox 360 hardware IDs:

- **Name**: `keymasq-gamepad` (first), `keymasq-gamepad-2` through `-4`
- **Vendor**: `0x045e` (Microsoft)
- **Product**: `0x028e` (Xbox 360 controller)
- **Capabilities**: 11 digital buttons, 8 analog axes

The buttons and axes match a wired Xbox 360 controller on the Linux `xpad`
driver. Joystick nodes (`/dev/input/js*`) and SDL mappings keyed to these IDs
number buttons by evdev code, so any extra button would shift Select, Start,
Guide, or the stick clicks. X is `BTN_X` (`BTN_NORTH`) and Y is `BTN_Y`
(`BTN_WEST`), as `xpad` reports them. The triggers are only the `ABS_Z` and
`ABS_RZ` axes. The D-pad is only the `ABS_HAT0X` and `ABS_HAT0Y` hat, and the
gamepad picker maps D-pad directions to hat values of -1 or 1. Mappings and
macro steps saved with `btn_tl2`, `btn_tr2`, or `btn_dpad_*` targets on a
standard virtual gamepad produce no output.

### Template-backed virtual devices

Open **Settings → Custom virtual devices** to create stable output instances
from a template. Keymasq ships two built-in templates:

- **Standard gamepad**, used by the existing 0–4 **Virtual gamepads** setting,
  with two sticks, two triggers, and directional controls
- **Flight stick**, with 12 joystick buttons and six
  axes: X, Y, twist, throttle, and a two-axis hat

The standard gamepad uses the Xbox 360 identity (`045e:028e`). The flight stick
uses the Logitech Extreme 3D Pro identity (`046d:c215`) and Linux capability
layout. These model references describe the emulated identities used for game
detection. The GUI uses generic template names. Existing template IDs, Linux
device names, and vendor/product IDs remain unchanged.

An output instance keeps its configured `output_id` across restarts, so
profiles do not depend on discovery order.

The built-in flight stick has a dedicated mapping picker. Direction pads select
stick and hat directions. Twist selects left or right, and throttle shortcuts
select Idle, Half, or Full. Grip buttons and base buttons surround a joystick
illustration. Base buttons 7–12 correspond to the template's Base 1–6
controls. Tooltips show each control's Linux code.

The axis editor accepts exact values or percentages of travel from rest. Stick
and twist percentages range from -100 to 100, and throttle ranges from 0 at idle
to 100 at full travel. The throttle's raw range is reversed, so idle is 255 and
full is 0. Select **Map axis** to use the chosen value. Custom templates retain their
gamepad or flight stick layout, with shortcuts using the configured axis ranges.
Only controls defined by the template are available to map. Other buttons appear
in a numbered **Additional buttons** grid below the illustration and axis editor.
The shortcut above the illustration jumps to this grid. Search by label, number,
control ID, or Linux code to find a button.

Analog mappings to a virtual template resolve **Same**, **Left**, and **Right**
using the destination's event codes, ranges, and rest values. **Left** and
**Right** go to the stick the template declares for that side, if it declares
one. **Same** matches the source's event codes first and uses the declared side
only when the destination lacks those codes. A destination that does not contain
the requested control receives no axis events. Choose a named destination control
when the source and destination use different codes. Motion mappings also offer
the template's named sticks instead of assuming two gamepad sticks.

Use **Add output** on a template to create a controller from it. The output
dialog selects that template and suggests an unused output ID. Identity overrides
are optional and otherwise inherit the template's values.

#### Switching an output off

Each output has a switch in **Custom virtual devices**. While it is off, games
do not see the virtual device. Its template, identity overrides, mappings, and
default controller routes are kept and work again when you switch it back on.
The output pickers mark it as **(disabled)**.

Mappings to a disabled output send nothing. A controller whose default output is
disabled also sends nothing to games for its unmapped controls, and does not
fall back to passthrough. Disabled outputs count towards the limit of four
custom outputs. Other outputs stay connected when you switch one, but Keymasq
releases buttons and axes that are held at that moment.

Virtual devices stay connected when the physical controller disconnects or goes
to sleep, so a game keeps its controller. To have one only for certain games,
switch it from the command line. In Steam, set the game's launch options to:

```
keymasq virtual-devices enable flight-stick; %command%; keymasq virtual-devices disable flight-stick
```

You can also bind `keymasq virtual-devices toggle flight-stick` to a key with an
[Execute Shell Command](actions.md#execute-shell-command) action.

#### Applying changes

When applying changes, Keymasq prepares replacement outputs before removing the
old ones. If creating or initializing a replacement fails, the existing outputs
and their configuration remain available.

Applying changes from the GUI requires the session service. If the Apply response
is lost, the dialog checks the service's current configuration. It keeps the edits
unapplied when it cannot confirm them, instead of saving an unconfirmed candidate
to disk. Retry once the service responds.

Use **Customize** on a built-in template, or **Duplicate** on a custom template,
to create an editable copy. Copies receive an unused ID that can be changed before
saving. **New template** lets you start from the gamepad or flight stick. The
**Layout** choice controls the mapping illustration independently of the template
ID. Changing it preserves the configured buttons, axes, and device identity.

The template editor has **Identity**, **Buttons**, **Axes**, and **Sticks** tabs. Expand a
control to edit its label and select a Linux code from a searchable list. Axis
controls remain available in the mapping picker's axis selector. **Add numbered
buttons** adds a batch of buttons using unused `BTN_TRIGGER_HAPPY*` codes. All
40 TriggerHappy codes are available independently of ordinary buttons. The editor
counts unused codes, including changes made by editing or removing buttons.
Rename these buttons to describe their purpose.
Axis rows include minimum, maximum, and rest fields. Control IDs, fuzz, flat, and
resolution are under **Advanced**. The Linux device name, USB IDs, and bus type
are under **Device identity**. Validation errors keep the editor open with your
changes intact.
Axis metadata must fit signed 32-bit integers. Linux aliases for the same button
or axis count as one event code and cannot define separate controls.

The **Sticks** tab pairs two axes into one stick. `ABS_X` with `ABS_Y` and
`ABS_RX` with `ABS_RY` are sticks without an entry. Add a stick for any other
pair, such as `ABS_Z` with `ABS_RZ` on a DirectInput-style pad or two hat axes
given an analog range. A stick has a label, a horizontal axis, a vertical axis,
and an optional side. An axis can belong to one stick, and each side can be
declared once. A declared stick that uses `ABS_X`/`ABS_Y` or `ABS_RX`/`ABS_RY`
replaces the automatic one. Declared sticks appear as stick destinations in
Analog Controls and Motion Controls, and the mapping picker draws a direction pad
for each. In the gamepad layout, the **Left stick** and **Right stick** pads use
the stick declared for that side.
Output IDs cannot use the reserved `same-device` routing identifier or numbered
`virtual-gamepad-N` IDs. Axis IDs must also produce unique analog-control IDs.
For example, the generated X/Y stick ID `x__y` cannot also name a standalone
axis.

A template defines:

- A template ID, display label, Linux device name, bus type, vendor ID,
  product ID, and version
- One or more named buttons, each bound to a distinct Linux `BTN_*` code.
  Capacity is the number of distinct supported button codes, with aliases counted
  once. Ordinary buttons and the 40 TriggerHappy buttons can be used together.
- 2–16 named axes, each bound to an `ABS_*` code with minimum, maximum, rest,
  fuzz, flat, and resolution values
- Optional sticks, each pairing two of the template's axes by axis ID

Keymasq requires `ABS_X` and `ABS_Y` plus a joystick-classifying button or
axis. This prevents custom devices that Linux exposes through uinput but SDL
silently ignores. `BTN_TRIGGER_HAPPY*` controls are supported, but a template
made only from TriggerHappy buttons still needs a classifying axis such as
`ABS_RZ`.

**Use changes** returns edits to the virtual devices dialog. Changes are drafts
until you press **Apply**. If you close with unapplied changes, Keymasq asks
before discarding them. Applying reconnects affected uinput devices, so close
games that currently have them open first.

Named virtual outputs preserve raw axis values when mappings and superkeys are
saved. At runtime, Keymasq limits those values to the target template's axis
range and releases the axis to its declared rest value. The standard numbered
virtual gamepads retain their existing axis limits.

Keymasq stores the advanced format in
`~/.config/keymasq/virtual_devices.toml`. The file references built-in templates
by ID and does not contain copies of them. This creates a flight stick output:

```toml
[[devices]]
output_id = "flight-stick"
template = "logitech-extreme-3d-pro"
```

Add `enabled = false` to keep an output configured without creating its virtual
device.

Identity fields can be overridden per output:

```toml
[[devices]]
output_id = "left-seat-stick"
template = "logitech-extreme-3d-pro"
name = "Left Seat Stick"
vendor_id = "046d"
product_id = "c215"
version = "0110"
bustype = "usb"
```

A custom template and output use arrays of button and axis tables:

```toml
[[templates]]
id = "space-panel"
label = "Space Panel"
layout = "flight-stick"
name = "Keymasq Space Panel"
vendor_id = "4b4d"
product_id = "2001"
version = "0100"
bustype = "usb"

[[templates.buttons]]
id = "fire"
label = "Fire"
evdev = "btn_trigger_happy1"

[[templates.buttons]]
id = "mode"
label = "Mode"
evdev = "btn_trigger_happy2"

[[templates.axes]]
id = "x"
label = "Stick X"
evdev = "abs_x"
minimum = -32768
maximum = 32767
rest = 0

[[templates.axes]]
id = "y"
label = "Stick Y"
evdev = "abs_y"
minimum = -32768
maximum = 32767
rest = 0

[[templates.axes]]
id = "twist"
label = "Twist"
evdev = "abs_rz"
minimum = -32768
maximum = 32767
rest = 0

[[templates.sticks]]
id = "main-stick"
label = "Main stick"
x = "x"
y = "y"
side = "left"

[[devices]]
output_id = "space-rig"
template = "space-panel"
```

`x` and `y` name axis IDs from the same template. `side` is optional and accepts
`left` or `right`. The stick `id` is the analog-control ID that Analog Controls
store as the destination, so keep it stable. Without a `sticks` entry, the
automatic stick on `ABS_X`/`ABS_Y` has the ID `x__y`, built from its axis IDs.

The mapper shows the selected template's control labels and axis endpoints.
Profiles continue to store the corresponding evdev target, such as
`btn_trigger_happy1` or `abs_rz`, together with the stable `output_id`. Axis
actions return to the template's declared `rest` value when released.

### Output routing

Gamepad actions can set `output_id` to route output to a specific device.
Valid values:

| Value | Target |
|-------|--------|
| `virtual-gamepad-1` … `virtual-gamepad-4` | A configured virtual gamepad |
| A configured template output ID (for example `flight-stick`) | A template-backed virtual device |
| A hardware ID (e.g. `045e:028e@2`) | A grabbed physical controller |

If `output_id` is omitted, output goes to `virtual-gamepad-1`. If the
target is not configured, connected, or grabbed, `keymasqd` logs a warning
and drops the output with no fallback. Output to a disabled virtual device is
dropped without a warning.

Macro gamepad events use the same `output_id` routing. Events without
`output_id` play through the default gamepad.

### Linux Gamepad Specification

Keymasq follows the
[Linux Gamepad Specification](https://kernel.org/doc/html/latest/input/gamepad.html).
Button positions are based on physical location, not labels.

## Limitations

- **Touchpads.** Mouse Area with Touchpad style supports controller pads exposed
  as paired analog axes that return to normalized zero on release. Keymasq
  cannot remap separate touchpad interfaces or multitouch gestures.
- **Mouse movement as stick input.** Analog controls read absolute axes such
  as sticks and triggers. To turn relative mouse movement into stick or
  trigger output, use [Pointer Movement](pointer-movement.md) instead.
- **Dedicated drivers.** Vendor-specific features may still need their
  native driver or Steam Input.

## See also

- [Analog Controls config format](analog-controls.md) — TOML reference for
  analog control configs
- [Actions](actions.md)
- [Super Keys](superkeys.md)
