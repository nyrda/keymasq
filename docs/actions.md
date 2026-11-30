# Actions

## Overview

An action is what Keymasq does when a mapped key, combo, or super key fires.
Every mapping in Keymasq points to one action, whether it is a single key
remap, a combo trigger, or a super key slot.

After setting up your input devices, you can reassign every key to any action
Keymasq supports, such as a different key, a mouse button, a macro, or a shell
command.

## Quick start: remapping a key

1. Open the Keymasq GUI and go to the **Device** tab for the device you want
   to remap.
2. Click the key or button you want to change.
3. The action chooser dialog opens. Pick the action you want from the tabs.
4. Click **Map** (or the equivalent button for your chosen action).
5. The key now performs the new action instead of its original one.

The rest of this document covers every tab and action type available in the
chooser.

<!-- 📸 SCREENSHOT: Device tab with a key selected, about to open the action chooser -->

## Special

The Special tab contains actions that don't send input to apps.

### Passthrough

Clear the mapping from the current profile. If no lower-priority profile maps
the key, the original input passes through unchanged. If a lower-priority
profile does map the key, that lower-priority mapping still applies.

### Suppress

Block the key entirely. Keymasq consumes the key press and sends nothing.
Use this to disable a key you never want to fire.

### Repeat Last Action

Repeat the most recent repeatable action Keymasq handled. This can be a normal
mapping action or original passthrough input. Choose **Repeat Last Action** in
the Special tab, then use the category toggle buttons to choose what kinds of
remembered actions it may replay:

| Toggle | What Repeat can replay |
|---|---|
| **Keys** | Keyboard key actions and passthrough keyboard key presses. |
| **Mouse** | Mouse button and wheel actions, including passthrough mouse clicks and wheel events. |
| **Gamepad** | Gamepad button and axis actions, including passthrough gamepad buttons. |
| **Macros** | Macro playback actions. |
| **Other** | Configured mouse movement actions, command/compositor actions, macro control actions, and resolved Super Key paths. |

All five toggles are enabled by default. If every toggle is off, the dialog
will not let you map the Repeat action.

Repeat never records itself, passthrough mapping actions, suppress actions,
profile actions, or the emergency reset action. It also does not record
original passthrough mouse movement.
Repeating a remembered action also refreshes Repeat's history, so pressing
Repeat several times in a row keeps replaying the same resolved action until
another repeatable action takes its place.

Repeat has its own Rapidfire control, but rapidfire only applies when the
remembered action is a keyboard key, mouse button, mouse wheel action, or
gamepad button. Remembered configured mouse movement, macro, and other special
actions run once.

Super Key actions are remembered by the path they resolved to. For example, a
pattern super key that fired its double-tap slot is remembered as that super key's
double-tap path, and an overload super key is remembered as its overload path.
Repeating it runs that saved path once instead of replaying only the last child
action. Super Key paths that contain profile actions are not remembered.

### Execute Shell Command

Run a shell command when the key is pressed. Keymasq delegates the command to
keymasq-session, so it runs inside your user session and not in the privileged
daemon. Keymasq launches it in the background and continues handling later
input.

Enter the command text and click **Map**.

![Special tab with Passthrough, Suppress, and Execute Shell Command](assets/screenshots/key_selector_special.png)

Exec actions are also the preferred way to integrate device/vendor tools that
already solve their own hardware protocols. For example, a mouse button can
switch DPI through OpenRazer or ratbagd with commands such as:

```sh
razer-cli --device 'Razer DeathAdder V2' --dpi 1600
ratbagctl 'Logitech G502 HERO Gaming Mouse' dpi set 1600
```

On PipeWire systems, `wpctl` is useful for exact audio commands such as fixed
volume steps or explicit mute toggles:

```sh
# volume down
wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-

# volume up, clamped to 100%
wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%+

# toggle sound mute
wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle

# toggle mic mute
wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle
```

## Keyboard

Pick a keyboard key from the visual layout (up to F12). The mapped button
will send that key press instead of its original input.

The keys are labeled for the layout in **Settings > Keyboard layout** (see
[Keyboard layout](macros.md#keyboard-layout)). On a German layout, the key
right of T reads Z, and non-letter keys show their shifted character above the
unshifted one. The labels only change what you see: a mapping stores the
physical key, and your desktop's layout decides which character it types.
Hover a key to see its evdev name, such as `KEY_Y`.

US layouts, and the Chinese, Korean, Taiwanese, and Thai layouts, show an ANSI
keyboard. Every other layout shows an ISO keyboard, which adds the key between
left Shift and Z (`KEY_102ND`) and moves `KEY_BACKSLASH` next to a two-row
Enter. If the layout can't be loaded, the tab shows the US keyboard. Keys
that neither grid has, such as the extra keys on Japanese and Brazilian
keyboards, can be mapped with **Capture Key** or **Key code**.

The Keyboard tab also includes a compact **System Keys** row:

- Volume Up, Volume Down, and Mute
- Microphone Mute
- Brightness Up and Brightness Down

These are regular keyboard actions, so the shared Keyboard-tab options apply
when you enable them.

You can also use **Capture Key** to press any key on your keyboard and have
Keymasq detect it automatically. It records the physical key, so on a German
layout pressing the key labeled Z maps `KEY_Y`, the same key the grid shows.
In the browser-based Broadway GUI, which doesn't report physical keys, it
falls back to the typed character and only recognizes US key names. You can
also enter a raw evdev code directly (e.g. `125` or `key_leftmeta`). The
virtual keyboard advertises every usable `KEY_*` code known to the installed
evdev table. For a full list, see the
[Linux input event codes header](https://github.com/torvalds/linux/blob/master/include/uapi/linux/input-event-codes.h).

![Keyboard tab with the visual layout, Capture Key, and raw code entry](assets/screenshots/key_selector_keyboard.png)

## Navigation

A focused set of navigation and function keys for quick access:

- Arrow keys (Up, Down, Left, Right)
- Home, End, Page Up, Page Down
- Insert, Delete
- Extended function keys F13–F24 (via dropdown)

These are the same as Keyboard actions. The Navigation tab only makes these
keys faster to find.

![Navigation tab with arrow keys, Home/End, Page Up/Down, Insert, and Delete](assets/screenshots/key_selector_navigation.png)

## Media

The Media tab gives quick access to player controls and raw transport keys.

### Player Controls

Keymasq tracks MPRIS media players and applies one consistent playback policy
across applications. Two notions of "most recent" drive that policy:

- **the player you most recently started** — the player whose playback you last
  began, and
- **the most recently detected player** — the most recent player Keymasq saw
  appear on the bus.

The `play`, `next`, and `previous` commands skip any player that reports it
can't honor the request, so a player that can't change tracks never receives a
`next`.

Supported commands:

| Command | Behavior |
| --- | --- |
| `play_pause` | If any players are playing, pause all of them. Otherwise resume the player you most recently started, falling back to the most recently detected player that can play. |
| `pause` | Pause every currently playing player. |
| `play` | Resume the player you most recently started, falling back to the most recently detected player that can play. |
| `next` | Skip forward on the most recently detected player that can change tracks. |
| `previous` | Skip back on the most recently detected player that can change tracks. |
| `stop` | Stop every currently playing player. |

Pausing and stopping are intentionally **cross-application**. Browsers and
many other apps register as MPRIS players, so `play_pause`, `pause`, and `stop`
act on every matching player at once, not just one. Track controls (`next` /
`previous`) target the most recently detected capable player, which may not be
the same player that `play` or `play_pause` would resume.

### Raw Transport Keys

The Media tab also offers standard playback key actions:

- Play/Pause, Play, Pause, Stop
- Previous Track and Next Track

Playback media keys remain useful when you want to emit standard
Linux input key codes such as `key_playpause`, `key_play`, or `key_nextsong`.

![Media tab with MPRIS controls and raw transport key actions](assets/screenshots/key_selector_media.png)

## Mouse

### Mouse buttons

Map to a mouse button press: Left, Right, Middle, Side, Extra, Forward, Back,
or Task (`btn_task`).

Mouse wheel directions can also be remapped from the device tab when the
hardware profile contains wheel inputs. Keymasq treats each wheel tick as a
pulse input, so `Scroll Up`, `Scroll Down`, and supported horizontal scroll
directions can trigger normal actions without exposing raw evdev values in the
GUI.

Mouse actions can output wheel movement too. Select a wheel target such as
Scroll Up or Scroll Down to emit a virtual `REL_WHEEL` pulse.

### Mouse Move

Move the cursor when the key is pressed. Three modes are available. The GUI
shows **Natural** first because it is the preferred mode for fixed cursor
positioning on supported desktops.

| Mode | What it does |
|---|---|
| **Natural** | Move toward an absolute screen position by emitting normal relative mouse events over time, checking realtime cursor feedback, and correcting the route until the pointer reaches the configured tolerance or times out. |
| **Relative** | Move the cursor by a pixel offset from its current position (e.g. 100 px right, 50 px down). |
| **Absolute** | Attempt to move the cursor to a screen position by first sending a large upper-left reset through the virtual mouse, then sending the configured X/Y offset. |

Set the X and Y values with the spin buttons, or use **Capture** to select a
point on screen. On supported platforms (Wayland compositors with slurp),
Capture opens a crosshair overlay. Click anywhere to set the coordinates.
On other platforms, Capture gives you 2 seconds to move your cursor to the
desired position, then reads the coordinates automatically.

`keymasqd` emits Absolute and Natural mouse moves through Keymasq's virtual
mouse device as relative `REL_X`/`REL_Y` events. This keeps them visible
as normal input to games or other windows that lock the pointer and ignore
compositor cursor warps. Because these are not native compositor cursor warps,
the final position can still depend on how the desktop processes relative
pointer motion.

For reliable fixed-position cursor movement, use **Natural** with a high speed
and low jitter when realtime feedback is available. The feedback loop corrects
the path while the pointer moves, so it handles desktop scaling and multi-monitor
layouts better than the one-shot Absolute mode.

**Absolute** is a compatibility fallback, not an exact cursor warp. It does not
reliably work with desktop scaling, fractional or per-monitor scaling, or
multi-monitor layouts, and pointer acceleration or sensitivity can also shift the
final position. It is mainly useful when realtime feedback is unavailable or when
you intentionally want a simple virtual-mouse reset-and-offset action.

Natural movement requires realtime, low-latency cursor feedback while the
virtual mouse is moving. Keymasq currently supports that feedback on GNOME,
Hyprland, KDE Plasma, X11, and Wayland compositors that expose both
`zwlr_layer_shell_v1` and `zxdg_output_manager_v1`. Slurp can still be used by
**Capture** to fill the target coordinates. Configure speed, curve, jitter,
tolerance, and timeout from the Mouse tab or profile TOML:

```toml
action = "mouse_move_natural_abs"
x = 640
y = 480
speed = 12000.0
curve = "natural" # linear or natural
jitter = 0.3
tolerance = 2
max_duration_ms = 3000
```

A Natural move runs in the background. Other keys on the same device keep
working while the cursor moves, releasing the key does not stop the move, and an
emergency reset stops it right away. A Natural move started while another one is
still running starts once the first one ends. Inside a Super Key or an analog
threshold, the actions after a Natural move wait until it ends, while other input
keeps working. The key's own release, or a new press of the same key, takes
effect after those actions, so a key they press is never released before it was
pressed. An emergency reset, releasing the device, or remapping that key stops
the waiting actions and releases the keys they pressed.

The GUI shows natural movement speed as `kpx/s` (thousands of pixels per
second), so `12 kpx/s` is stored as `speed = 12000.0` in TOML and macro
payloads.

For desktop automation on GNOME or Hyprland, the compositor action **Set
Cursor** preset is also available when you specifically need the compositor to
place the pointer at an absolute desktop coordinate.

![Mouse tab with buttons and Move Cursor in Natural/Relative/Absolute mode](assets/screenshots/key_selector_mouse.png)

## Gamepad

Map to a gamepad button, trigger axis, or stick axis. Available inputs include:

- Face buttons (A, B, X, Y)
- Shoulder buttons (LB, RB)
- Triggers (LT, RT), which output analog values, not simple on/off
- Stick axes (left/right X and Y), which set a specific analog value while held
- Stick clicks (LS, RS)
- D-Pad (Up, Down, Left, Right)
- Select, Start, Guide

![Gamepad tab with face buttons, shoulders, triggers, D-pad, and sticks](assets/screenshots/key_selector_gamepad.png)

To map a button outside the template, use the **Button code** field below the
controller diagram. It accepts an evdev button name (such as `btn_c` or
`btn_trigger_happy1`) or a numeric key code (decimal or `0x`-prefixed), and
routes through the same output selected above. This is an advanced option. The
chosen output must support the button code for it to emit. Hardware
gamepad outputs expose whatever buttons the physical device advertises. The
built-in Xbox outputs advertise the standard Xbox 360 button set, while
template-backed outputs advertise their declared buttons and show their
control labels in the mapper.

Gamepad actions can route to a specific output with `output_id`. Use
`virtual-gamepad-1` through `virtual-gamepad-4` for configured virtual Xbox
360 outputs, or a configured hardware gamepad ID such as `045e:028e@2`.
Omitting `output_id` uses the default output, `virtual-gamepad-1` when it
exists. Explicit targets never fall back. If the daemon cannot route to the
configured output, it logs a warning and drops the gamepad event.

Analog axis actions use `action = "gamepad_axis"`, a target such as `abs_x`
or `abs_rz`, and a raw evdev `value`. Built-in Xbox stick axes accept
`-32768..32767`, and trigger axes accept `0..255`. Other virtual outputs use
their template's ranges. Releasing the source input returns a virtual axis to
the selected output's declared rest value. The built-in Xbox axes declare `0`.
Direct axis actions targeting physical hardware currently release to `0`.
When several keys drive one axis, releasing any of them returns the axis to
rest. Put them in a [rollover group](rollover.md) so the axis follows the key
that is still held.
[Analog-control mappings](gamepad.md#analog-output) support learned or
advertised target metadata.
LT and RT are axis actions (`abs_z` and `abs_rz`). `gamepad` actions are button-only.

To target an axis outside the template, pick **Custom** in the axis dropdown
and enter an evdev axis name (such as `abs_hat0x`, `abs_hat0y`, `abs_throttle`,
or `abs_rudder`) or a numeric code, then enter the raw value to send. As with
custom buttons, the chosen output must support the axis for it to emit. The
built-in Xbox outputs include the standard stick, trigger, and `abs_hat0`
axes. Template-backed outputs include exactly the axes declared by their
template.

## Analog Controls

Analog Controls map an analog source, such as `left_stick`, `right_stick`,
`left_trigger`, or `right_trigger`, to a saved analog config. A config can:

- turn stick position or a 1D axis into continuous relative mouse movement
- turn stick or 1D axis ranges into normal digital actions
- route sticks or triggers to a selected gamepad output with an analog deadzone
  and optional left/right output side
- tune analog output and mouse movement with sensitivity and response curve
- split stick mouse movement into separate horizontal and vertical speeds

Create configs from **Analog Controls** in the app menu, then map an analog card
in a gamepad device tab to the saved config. Profile TOML uses:

```toml
[devices."045e:028e".mapping.left_stick]
action = "analog_control"
analog_control_name = "FPS Mouse"
```

An analog source can also run multiple saved configs at the same time:

```toml
[devices."045e:028e".mapping.left_stick]
action = "analog_control"
analog_control_names = ["FPS Mouse", "WASD"]
```

Action ranges can overlap, and Keymasq evaluates each one independently. Mouse
wheel and WASD-style behavior are templates over normal threshold actions, not
separate runtime modes.

## Compositor

Send a command to your window compositor. Currently Keymasq supports
Hyprland, Niri, Sway, KDE Plasma, and GNOME.

### Hyprland

Choose from a preset dropdown of common Hyprland 0.55 Lua dispatchers, or enter
a custom `hl.dsp.*` dispatcher expression manually.

**Preset examples:**

| Preset | What it does |
|---|---|
| Toggle Floating | Float or unfloat the focused window. |
| Fullscreen | Toggle fullscreen on the focused window. |
| Close Window | Close the focused window. |
| Workspace Next / Previous | Switch to the next or previous workspace. |
| Workspace 1-6 | Switch to a numbered workspace. |
| Focus Left / Right / Up / Down | Move window focus in a direction. |
| Move Left / Right / Up / Down | Move the focused window in a direction. |
| Center Window | Center the focused window on screen. |
| Pin Window | Pin the focused window (stays visible across workspaces). |

For custom dispatchers, enter the Lua dispatcher expression in the dispatcher
field and leave args empty, for example `hl.dsp.focus({ workspace = "3" })`.

![Hyprland tab with the preset dropdown](assets/screenshots/key_selector_hyprland.png)

### Niri

Choose from presets or enter a raw Niri action using the same syntax as
`niri msg action`.

**Preset examples:**

| Preset | What it does |
|---|---|
| Close Window | Close the focused window. |
| Fullscreen / Fake Fullscreen | Toggle fullscreen or windowed fullscreen on the focused window. |
| Toggle Floating | Toggle floating mode for the focused window. |
| Previous Window / Next Window | Cycle horizontally through Niri's scrolling window strip. |
| Focus Left / Right / Up / Down | Move focus between columns and windows. |
| Move Column Left / Right | Move the focused column horizontally. |
| Move Window Up / Down | Reorder the focused window inside its column. |
| Workspace Up / Down / Previous | Switch between workspaces. |
| Workspace 1 / 2 | Focus a specific workspace by index. |
| Move To Workspace 1 / 2 | Move the focused window to a workspace and follow it. |
| Send To Workspace 1 / 2 | Move the focused window to a workspace without following it. |

Custom Niri actions use the same action name and argument style as
`niri msg action`. For example, use dispatcher `focus-workspace` with args `2`,
or dispatcher `focus-window` with args `--id 17`.
Keymasq still keeps a direct socket fast path for the common preset actions,
and the "Previous Window" / "Next Window" presets follow Niri's scrolling
model by using the looping horizontal focus actions.

### Sway

Keymasq sends the command over Sway's IPC socket, the same way `swaymsg`
would.

**Preset examples:**

| Preset | What it does |
|---|---|
| Close Window | Close the focused window (`kill`). |
| Fullscreen / Toggle Floating / Toggle Sticky | Toggle that state on the focused window. |
| Focus Left / Right / Up / Down / Parent | Move focus in a direction or to the parent container. |
| Move Left / Right / Up / Down | Move the focused window in a direction. |
| Split Horizontal / Vertical | Choose the split direction for the next window. |
| Layout Tabbed / Stacking / Toggle Split | Change the layout of the focused container. |
| Workspace Next / Previous / Back And Forth | Switch workspaces. |
| Workspace 1 / 2 | Switch to a numbered workspace (`workspace number 1`). |
| Move To Workspace 1 / 2 | Move the focused window to a numbered workspace. |
| Show Scratchpad / Move To Scratchpad | Use the scratchpad. |
| Set Cursor | Move the pointer to an absolute layout coordinate. |

For a custom command, put the command in the dispatcher field and its
arguments in the args field, for example dispatcher `move container to
workspace` with args `web`. Keymasq joins the two with a space. You can chain
commands with `;` or `,` and use criteria such as `[app_id="foot"] focus`.

Keymasq sends the command unchanged, so any Sway command works, including
`exec`.

### KDE Plasma

Choose from a preset dropdown of supported KWin actions.

**Preset examples:**

| Preset | What it does |
|---|---|
| Desktop Next / Previous | Switch to the next or previous virtual desktop. |
| Close Window | Close the focused window. |
| Fullscreen Toggle | Toggle fullscreen on the focused window. |
| Focus Left / Right / Up / Down | Move focus in a direction. |
| Move Left / Right / Up / Down | Move the focused window in a direction. |
| Tile Left / Right / Top / Bottom | Quick-tile the focused window to an edge. |
| All Desktops Toggle | Show or hide the focused window on all desktops. |
| Show Desktop Toggle | Toggle Plasma's show-desktop mode. |

Keymasq restricts KDE compositor actions to its supported KWin action IDs.
Unlike Hyprland dispatchers, they do not accept arbitrary arguments.

### GNOME

Keymasq routes GNOME compositor actions through the Keymasq GNOME Shell bridge
extension. Unlike Hyprland, GNOME does not expose a generic dispatcher socket,
so only a small allowlisted set of actions is available.

**Preset examples:**

| Preset | What it does |
|---|---|
| Workspace Next / Previous | Switch to the next or previous GNOME workspace. |
| Workspace 1 / 2 | Switch to a specific GNOME workspace number. |
| Move To Workspace 1 / 2 | Move the focused window to a specific workspace and switch there. |
| Close Window | Close the focused window. |
| Toggle Fullscreen | Toggle fullscreen on the focused window. |
| Toggle Maximize | Toggle maximized state on the focused window. |

**Supported custom dispatchers:**

| Dispatcher | Accepted args |
|---|---|
| `workspace` | `next`, `prev`, or a 1-based workspace number |
| `move_to_workspace` | `next`, `prev`, or a 1-based workspace number |
| `close_active` | no args |
| `fullscreen` | `toggle`, `on`, `off` |
| `maximize` | `toggle`, `on`, `off` |

## Super Keys

Assign a [super key](superkeys.md) to this button. Select one from the Super
Keys tab, then click **Map**.

On the Super Keys and Macro tabs, start typing to focus the visible search box
and filter the corresponding saved-action list immediately.

Use **Open Super Keys…** to create or edit reusable super keys. Right-click a
saved super key in the selector to open the Super Keys dialog with that super
key selected. On the device tab, right-click the action of a super key mapping
to open the same dialog with its super key selected.

Super keys have two modes:

- In **Pattern** mode, Tap, Double Tap, Hold, and Tap + Hold choose one slot,
  and each slot can run an ordered bundle of actions.
- In **Overload** mode, the source key behaves like a one-to-many normal mapping
  and forwards its down, repeat, and up cycle to multiple child actions.

![Super Keys tab for choosing a saved super key action](assets/screenshots/key_selector_superkeys.png)

## Macro

Trigger temporary macro recording slots, play temporary slots, cancel macro
playback, or play a saved macro.

Right-click a saved macro in the selector's Macro Library to open it in the
macro editor. On the device tab, right-click the action of a macro mapping to
open its macro in the macro editor.

### Macro controls

Recording slot buttons and playback controls appear in the Macro tab:

| Control | What it does |
|---|---|
| **Record slot** | Start or stop macro recording in that explicit temporary slot. Slots 1-4 are fixed controls. |
| **Play slot** | Play the current temporary recording in that explicit slot without saving it as a macro. |
| **Cancel Macro Playback** | Stop all currently running macros. |

Recording triggers must name a slot. Keymasq does not choose a slot
automatically for mapped recording controls. Slot playback triggers also name
the slot they play. If an administrator disabled macro recording, the key
selector disables the record buttons and explains why in their tooltip. Play
buttons keep working.

### Playing a macro

Select a macro from the list below the controls. When the mapped key is
pressed, the selected macro plays back.

**Playback options** (shown when a macro is selected):

| Option | What it controls |
|---|---|
| **Replay mouse movement** | Whether to replay recorded mouse movement. |
| **Replay mouse clicks** | Whether to replay recorded mouse clicks. |
| **Speed** | Playback speed multiplier (0.1× to 10×). |

Loop mode, release behavior, pause on release, and input blocking are settings
of the saved macro. Change them in the macro editor; they apply to every
mapping that plays the macro. See [Macros](macros.md#playback-triggers) for
details on creating macros, loop modes, and editing.

![Macro tab with recording slot controls, macro list, and playback options](assets/screenshots/key_selector_macro.png)

## Profile

Control which profiles are active by pressing a key.

| Action | What it does |
|---|---|
| **Toggle** | Switch the profile between enabled and disabled. |
| **Enable** | Enable the profile (no effect if already enabled). |
| **Disable** | Disable the profile (no effect if already disabled). |

Select the action type from the dropdown, then pick the target profile. The
hint label below shows what the mapping will do (e.g. "Toggle profile
'Gaming'").

Enable and Toggle can also use an activation mode when the target profile is disabled:

| Mode | Meaning |
|---|---|
| **Persistent** | Persistent behavior. Keymasq updates the profile file, as older versions did. |
| **While trigger is held** | Enable-only runtime layer that ends when the mapped key, combo, or superkey trigger ends. |
| **One-shot** | Runtime-only layer that ends after the next grabbed input press or top-level combo, wheel, or superkey action. A timeout can be enabled as a fallback. |
| **Custom** | Combine action count and timeout. Action counts are consumed by grabbed input presses and top-level combo, wheel, or superkey actions. Enable actions can also use trigger end. Timeout-only layers are configured here. |

The next key or button press consumes a one-shot layer. Combos inside a
one-shot layer usually cannot complete because the first combo input
deactivates the layer.

Toggle with **Persistent** mode is saved to the profile file. Toggle with any
temporary activation mode is runtime-only. Pressing it once activates the
temporary layer, and pressing it again cancels the same temporary layer before
its conditions expire. Disable is always persistent and also cancels any runtime
activation for that profile. Profile action deactivation conditions use "any"
semantics, so the first configured condition to happen deactivates the runtime
layer.

If the selected target profile is already enabled, the editor disables the
activation controls. Disable that profile first to use it as a temporary
layer. An existing action that you confirm with the same action and profile
keeps its saved activation mode.

TOML stores temporary activation settings under `deactivation` on profile actions:

```toml
[devices."046d:c548".mapping.btn_extra]
action = "profile_enable"
profile_name = "Nav Layer"

[devices."046d:c548".mapping.btn_extra.deactivation]
on_trigger_end = true
after_actions = 1
timeout_ms = 1500
```

For compatibility, Keymasq parses hand-edited `on_trigger_end` values with its
tolerant boolean coercion. Common strings such as `"false"` and `"true"`, and
numeric `0` and `1`, keep their expected meaning. A later save emits
`on_trigger_end = true` only when enabled. It omits coerced false values and
does not write them as `false`.

![Profile tab with the Toggle/Enable/Disable dropdown and profile selector](assets/screenshots/key_selector_profile.png)

## Action modifiers

Some action types support **rapidfire** and **tap**, two modifiers that
change how the action behaves when you hold the key. These appear in the
options area below the action chooser tabs.

Rapidfire and tap are mutually exclusive. Enabling one disables the other.

They are available in the shared options area for: Keyboard, Mouse, Navigation,
Media, Gamepad, and Mouse Move actions. Repeat has its own Rapidfire control in
the Special tab, limited to remembered keyboard keys, mouse buttons, mouse wheel
actions, and gamepad buttons. They are not available for other Special actions,
Super Keys, Macro, Profile, or Compositor actions. Natural mouse movement is an
exception within Mouse Move: it does not support rapidfire or tap.

### Rapidfire

When rapidfire is enabled, holding the key repeats the action automatically
in a continuous cycle: press → hold → release → wait → press → hold → …

This continues for as long as the key is physically held down.

The macro editor also uses this selector's Rapidfire option for keys and buttons.
Inside a macro, the block's duration controls the pulse lifetime, and Keymasq
adjusts the gaps to place the final release at the block's end. See
[macro rapidfire](macro-editor.md#rapidfire-keys-and-buttons).

| Setting | What it controls | Default | Range |
|---|---|---|---|
| **Hold (ms)** | How long each pulse is held. | 20 ms | 0–1000 ms |
| **Wait (ms)** | Pause between pulses. | 20 ms | 1–1000 ms |

`0 ms` hold with `1 ms` wait is the fastest supported rapidfire pattern.

Use rapidfire for auto-fire in games, Linux autoclicker setups, repeated key
presses, and continuous mouse movement.

With relative and absolute mouse move actions, rapidfire repeats the movement
offset on each cycle, which is useful for continuous scrolling or nudging.

If you want a simple autoclicker, map a key or mouse button to a mouse action
and enable Rapidfire. Use a [macro](macros.md) instead when you need a more
scripted pattern, such as double-clicks, cursor movement, mixed keyboard and
mouse input, or toggle/count playback.

### Tap

When tap is enabled, pressing the key sends a single short pulse regardless
of how long you hold the physical key. The action presses and releases
automatically after the configured duration.

| Setting | What it controls | Default | Range |
|---|---|---|---|
| **Hold (ms)** | How long the pulse lasts. | 10 ms | 10–500 ms |

Use tap to send a single key press from a button you might accidentally hold,
or to keep short inputs consistent.

With relative and absolute mouse move actions, tap emits the movement once and
ignores how long the key is held.

## Safety note

The GUI warns before editing left or right mouse click mappings. Remapping a
primary or secondary click can remove that click **everywhere**.

## See also

- [Macros](macros.md) — creating, editing, and playing back macros.
- [Super Keys](superkeys.md) — pattern and overload modes for a single key.
- [Combos](combos.md) — multi-key triggers that fire actions.
