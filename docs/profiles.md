# Profile system

The profile system is how Keymasq stores and applies remaps. A profile is a
named set of mappings that can include layers for one device or several
devices.
Keymasq can activate more than one profile at the same time, then merge those
profiles into the final mapping for each device based on profile type,
priority, and active window rules.

When editing an existing key or button mapping, the selector highlights the
bound target. Adjust Rapidfire or Tap options and click **Save changes** to keep
that target. Selecting another key or button still replaces the mapping directly.
Gamepad axes use their existing **Map Analog** or **Map axis** button to commit
the displayed axis value and options. Bound buttons are also highlighted in
template and physical-output pickers, including controls loaded after opening
the selector.

> **Profiles are global, not per-device.** A single profile can contain
> mappings for your keyboard, mouse, and gamepad together.

## Mental model

The easiest way to think about profiles is:

- a profile is a named layer of remaps
- more than one profile can be active at once
- for each device, Keymasq merges the matching layers from the active profiles

```mermaid
flowchart LR
    subgraph stack["Profile merge stack"]
        direction TB
        B["<b>Gaming</b> (conditional)<br/>🖱 extra → key_1"]
        A["<b>Base</b> (permanent)<br/>⌨ caps → esc<br/>🖱 extra → key_m"]
    end

    stack --> keyboard["⌨ Keyboard<br/>caps → <b>esc</b><br/>(Base only)"]
    stack --> mouse["🖱 Mouse<br/>extra → <b>key_1</b><br/>(Gaming wins)"]

    classDef permanent stroke:#2563eb,stroke-width:2px
    classDef conditional stroke:#d97706,stroke-width:2px
    classDef result stroke:#059669,stroke-width:2px

    class A permanent
    class B conditional
    class keyboard,mouse result
```

What "matching layers" means:

- a profile can contain a keyboard layer, a mouse layer, a gamepad layer, or
  any combination of them
- when input comes from your mouse, Keymasq only looks at the mouse parts of
  the active profiles
- when input comes from your keyboard, Keymasq only looks at the keyboard
  parts of the active profiles

Gamepad actions can route to a specific output with `output_id`:

```toml
[devices."046d:c548".mapping.btn_back]
action = "gamepad"
target = "btn_a"
output_id = "virtual-gamepad-2"
```

Valid output IDs are `virtual-gamepad-1` through `virtual-gamepad-4`, or a
configured hardware gamepad ID. Explicit output IDs are strict. For an
unavailable output, the daemon logs a warning and emits nothing.

Simple example:

- `Base` is your normal everyday profile
- `Gaming` is a profile that should only apply while a game window is focused
- `Base` contains keyboard and mouse mappings
- `Gaming` contains only mouse mappings

When you are on the desktop:

- only `Base` is active
- your keyboard uses the keyboard layer from `Base`
- your mouse uses the mouse layer from `Base`

When you focus the game window:

- `Base` is still active
- `Gaming` becomes active too
- your keyboard still uses only `Base`, because `Gaming` has no keyboard layer
- your mouse uses the merged result of `Base` and `Gaming`

So the system is not "one profile per device". It is "one or more active
profiles, each of which may contribute a layer to each device".

## Where profiles live

Profiles are stored in:

```text
~/.config/keymasq/profiles/<profile_name>.toml
```

The visible profile name can contain arbitrary characters. The on-disk filename is derived from that name by replacing unsafe filename characters so the file always stays inside `profiles/`.

Keymasq keeps at least one editable profile. On startup when no valid profile can
be loaded, and whenever the session reloads an empty profiles directory,
`keymasq-session` seeds a permanent profile named `Default` so new devices can
be remapped immediately. Keymasq never overwrites existing files. Filename
collisions use `Default_2.toml`, `Default_3.toml`, and so on.

Hardware definitions are still separate:

```text
~/.config/keymasq/hardware/<hardware_id>.toml
```

See [Hardware Configuration](hardware.md) for hardware IDs, attached evdev
devices, detection methods, and source button/key IDs.

## Profile types

There are two runtime profile types. In the GUI, the type is derived from
Window Rules:

- no window rules means the profile is permanent
- one or more window rules means the profile is conditional

To make a profile permanent again, remove its window rules.

The Window Rules summary displays every rule pattern as plain text, including
characters such as `&` and `<`.

### Permanent profiles

- Always active when enabled
- Applied before all conditional profiles
- Good for your baseline remaps

### Conditional profiles

- Active only when their window rules match the focused window
- Applied after permanent profiles
- Good for app-specific or game-specific overlays

## Activation and merge rules

Keymasq can have more than one active profile at once.

For each device, Keymasq resolves the final mapping by layering active profiles in this order:

1. Enabled permanent profiles
2. Enabled conditional profiles whose window rules match
3. Runtime profile activations created by profile actions with a temporary activation mode

Within the permanent and conditional groups, profiles are applied in ascending:

1. `priority`
2. `created_at`
3. profile name, case-insensitive

The last applied mapping wins. In practice:

- higher `priority` overrides lower `priority`
- if priorities are equal, newer `created_at` overrides older
- if both are equal, name order is the tiebreaker

`created_at` is internal ordering bookkeeping. Keymasq stores it as a quoted,
timezone-naive ISO timestamp. When the profile loads, Keymasq replaces missing,
malformed, timezone-aware, or native TOML datetime values with the current time
and repairs them to that canonical form.

Conditional profiles always override permanent profiles, even if the permanent profile has a higher numeric priority.

Runtime profile activations are temporary overlays. They do not write
`enabled` to the profile TOML file. If a runtime-activated profile is already
active through normal permanent or window-rule resolution, Keymasq includes it
once at the runtime overlay position. When the runtime activation expires, the
profile falls back to its normal active position if it is still enabled and
matches the current window.

Action-count activations behave like one-shot keyboard layers. Each grabbed
input press consumes one count, even when that input falls through to a lower
profile or has no mapping. Combo completions, wheel ticks, and top-level
superkey activations each consume one count.

Only one runtime activation can own a profile at a time. A new runtime
activation for the same profile replaces the previous activation, and the
session ignores stale expiry events from the daemon.

[Rollover groups](rollover.md) layer in the same order. A group from a later
profile replaces every earlier group that shares a member with it.

## Unmapped buttons and overrides

Buttons not listed in a device layer pass through unchanged.

If a higher-priority profile does not map a button, lower-priority profiles can
still map it. To override a lower-priority remap and restore the button's
original behavior, bind the button to its own original key or button.

## Exclusive input capture

`always_grab_all` is a per-device layer setting that makes Keymasq capture all
input from the device, even buttons that are not remapped. This prevents the
original input from reaching your apps.

For a given device, this is enabled if any active layer for that device sets it
to `true`.

## Window rules

Conditional profiles use window rules to decide when to activate. All rules in
a profile must match for it to become active.

Typical fields are:

- `class` — the application identifier your compositor assigns (e.g.
  `steam_app_730`, `firefox`). The GUI fills this in automatically when you
  pick a window.
- `title` — the window title text.
- `tag` — the workspace or tag name (compositor-dependent).
- `layer` — the namespace of a layer-shell surface with keyboard focus, such as
  a launcher. See [Layers](#layers).

### Layers

Launchers and other layer-shell surfaces are not windows. When one takes
keyboard focus, Keymasq reports an empty window with no class, title, or tags,
so `class`, `title`, and `tag` rules stop matching until a window has focus
again. Where the compositor reports the focused layer, a `layer` rule matches
its namespace:

```toml
[[profile.window_rules]]
field = "layer"
pattern = "^(launcher|walker)$"
```

fuzzel uses the namespace `launcher` by default. On Hyprland,
`hyprctl layers` lists the namespace of each open layer. **Capture Window** in
the Window Rules dialog also records the layer when you open the launcher
during the capture delay.

`layer` rules work on Hyprland (with a Lua config) and in Gamescope sessions.
In Gamescope, Steam overlays (Steam menu and Quick Access Menu) report the layer
`steam-overlay`, and the on-screen keyboard reports `steam-osk`, pausing
game-specific window rules so menus use your default mappings. On Hyprland with
a hyprlang config and on other compositors, profiles with `layer` rules show as
unsupported and never activate.

## TOML format

Each profile file contains:

- one `[profile]` section for global profile metadata
- one `[devices."<hardware_id>"]` section per device layer. Hardware IDs are
  USB vendor:product IDs such as `046d:c548` for the first configured device of
  a model. Additional identical devices use numbered internal IDs such as
  `046d:c548@2`.
- one `[devices."<hardware_id>".mapping.<button_id>]` section per mapped button
- optional top-level `[[rollover_groups]]` entries, which can span devices,
  described in [Rollover groups](rollover.md)

Example:

```toml
[profile]
name = "Gaming"
enabled = true
is_permanent = false
priority = 50
notify_on_activation = true
activation_macro = "game_enter"
deactivation_macro = "game_leave"
created_at = "2026-03-09T12:34:56"

[[profile.window_rules]]
field = "class"
pattern = "steam_app_730"

[devices."1234:5678"]
always_grab_all = false

[devices."1234:5678".mapping.btn_back]
action = "keyboard"
target = "key_1"

[devices."1234:5678".mapping.btn_forward]
action = "keyboard"
target = "key_2"

[devices."abcd:ef01"]
always_grab_all = true

[devices."abcd:ef01".mapping.key_f13]
action = "mpris"
command = "play_pause"
```

Window-rule fields are `class`, `title`, `tag`, and `layer`. Keymasq accepts the
hand-edited alias `tags` and normalizes it to `tag` on the next save. Unknown
fields and unexpected non-string class/title values fail to match and do not
interrupt profile resolution.

`keymasq-session` tracks the full window state for display, but it only
re-runs profile resolution when an enabled conditional profile uses a changed
field. Rapid title-only changes (music players, browser tabs, terminals)
therefore skip the grab/mapping reevaluation unless some enabled conditional
profile has a `title` rule.

`activation_macro` and `deactivation_macro` are optional stored macro names.
When set, `keymasq-session` asks `keymasqd` to play the macro after the global
active profile set changes. They fire once when a profile enters or leaves the
active set, not on unchanged reevaluations, device reconnects, or mapping-only
refreshes. See [Run a command when an app gets focus](#run-a-command-when-an-app-gets-focus)
for an example and the start order.

## Common patterns

### Base profile plus app overlay

- Create a permanent `Base` profile for your normal remaps
- Create a conditional `Gaming` profile with window rules for the game
- Put only the buttons you want to change in `Gaming`

When the game window is focused, `Gaming` overlays `Base`.

### One profile across multiple devices

Use one profile when a workflow spans several devices. Example:

- mouse side buttons for push-to-talk and weapon swap
- keyboard function keys for overlays
- keypad buttons for OBS or Discord

All of those can live in one `Streaming` profile.

### Restoring a button's original behavior

If `Base` maps `btn_extra` to `key_m`, a higher conditional profile can restore
normal behavior by mapping that button to its own original input:

```toml
[devices."1234:5678".mapping.btn_extra]
action = "mouse"
target = "btn_extra"
```

### Run a command when an app gets focus

A profile can play one macro when it becomes active and another when it stops
being active. With window rules, this runs a command when an app gains or loses
focus, for example to switch lighting or DPI:

1. In **Macro Manager**, create a macro that contains only a **Run Command**
   action. Create a second one for the command to run when the app loses focus.
2. Select the profile for the app, or create one with
   [window rules](#window-rules). It does not need any mappings.
3. Open the profile settings and choose the macros under **Activation Macro**
   and **Deactivation Macro**. Each opens the searchable Macro Library.

When you switch directly between two apps that both have such a profile,
Keymasq starts the deactivation macro first and the activation macro at least
100 ms later. The same gap applies between separate switches. A macro that does
not closely follow another one starts immediately, and your mappings never wait
for these macros.

The activation macro does not wait for the deactivation macro to finish, so slow
commands can overlap. If they must not, let them share a lock:

```sh
flock "$XDG_RUNTIME_DIR/rgb.lock" openrgb --profile Default   # deactivation
flock "$XDG_RUNTIME_DIR/rgb.lock" openrgb --profile Game      # activation
```

The gap gives the first command time to take the lock. Limits to keep in mind:

- The order and the gap cover when macros start, not when a command inside them
  runs. Put the command first in the macro. On a heavily loaded system a shell
  can take longer than the gap to start.
- `flock` does not serve waiting commands in order. If switches come faster than
  the commands finish and several are waiting, the last one to run may not
  belong to the app you ended on.
- If you switch back before a queued macro has started, Keymasq skips it along
  with the macro for the opposite change. Stopping all macros also drops queued
  ones.

To run a command when a device connects or disconnects instead, see
[Connection macros](hardware.md#connection-macros).

## GUI behavior

In the GUI:

- profiles are global
- each device tab edits that device's layer inside the selected profile
- enabling or disabling a profile affects every device layer in that profile
- active-state displays show the active profiles contributing to that device
- device tabs show live runtime status from keymasq-session/keymasqd: green means
  connected and grabbed, yellow means connected but not fully grabbed, red means
  configured but not connected, and neutral means runtime status is unavailable
- when live runtime status is available, the device header lists the configured
  interface count, connected count, grabbed count, and selected-profile mapping count
- `Passthrough` removes the mapping from the selected profile so lower profiles can still apply one
- the app remembers the last selected device or combo tab and restores it on launch
- selecting a profile in a device or combo tab remembers it and restores it
  the next time the GUI opens
- hardware settings are covered in [Hardware Configuration](hardware.md)
- deleting a hardware control can clear saved mappings for that control across profiles

Deleting a hardware definition does not delete global profiles. Any layers for that hardware remain in the profile file and stay dormant until that hardware exists again.

## CLI

Profile commands operate on profile names:

```bash
keymasq profiles list
keymasq profiles enable Gaming
keymasq profiles disable Gaming
keymasq profiles toggle Gaming
```

`list` shows:

- global profile metadata
- which devices each profile has layers for
- active profiles per device

## Profile actions

Profile control actions inside mappings now target only a profile name:

- enable profile
- disable profile
- toggle profile

With **Persistent** mode, these actions keep the traditional saved-profile
behavior: enable/toggle writes `enabled = true`, disable/toggle off writes
`enabled = false`, and disable also cancels any runtime activation for the
profile.

With a temporary activation mode, Enable creates a runtime-only profile
activation. Toggle with a temporary activation mode is also runtime-only. It
creates the activation when the profile is not temporarily active, and cancels
the current activation when it is. Disable does not use temporary activation
modes and also cancels any runtime activation for the profile.

## Combos

Profiles can also contain combo definitions.

Combos follow the same active-profile ordering rules as mappings, but the combo matcher resolves runtime prefix conflicts, not the GUI.

See `docs/combos.md` for combo behavior, timeouts, storage, and shadowing rules.
