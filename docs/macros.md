# Macro system

## Overview

In Keymasq, a macro is a saved sequence of input actions that you can replay
later. A macro can type text, press keys, click mouse buttons, move the mouse,
or combine several of those actions with recorded timing.

Keymasq saves macros centrally, and you can reuse them from profiles,
superkeys, combos, or the CLI. You create and edit them in the GUI, and
Keymasq plays them back by macro name.

Macros are also one of the ways to build a Linux autoclicker in Keymasq. For
simple repeated clicks, a rapidfire mouse action is usually the fastest setup.
Use a macro when you need more control over timing, double-click patterns,
cursor movement, mixed keyboard and mouse input, or toggle/count playback.

## Quick start: your first macro

The fastest way to get started is to create an empty macro, add a few events
by hand, and assign it to a key. This doesn't require recording anything.

1. Open the Keymasq GUI and go to **Macro Manager**.
2. Click **Empty** and give it a name.
3. The macro editor opens with a blank timeline. Add the key presses or mouse
   actions you want. See [Add and edit actions](macro-editor.md#add-and-edit-actions)
   for a Ctrl+C example.
4. Save the macro.
5. Go to the **Device** tab for your keyboard, pick a key, and set its action
   to **Play Macro**. Choose the macro you just created.
6. Press that key. Your macro plays back exactly as you built it.

This guide covers recording, type templates, and playback. Use the
[Macro timeline editor guide](macro-editor.md) to build and refine the sequence.

![Macro Manager with saved macros and the Empty and Type creation buttons](assets/screenshots/keymasq_macros.png)

![A key bound to a macro appears with the macro name underneath](assets/screenshots/keymasq_macro_bound.png)

## Creating macros

There are three ways to create a macro:

- **Live recording** — capture what you do in real time.
- **Empty macro** — start from a blank timeline and add events by hand.
- **Type macro template** — enter text and let Keymasq build the keystrokes
  for you.

### Live recording

Raw gyro and accelerometer sources cannot be selected for macro recording, and
their sensor samples are excluded from recordings. To record motion mapped to
a stick or mouse, select the corresponding Keymasq gamepad or mouse output.
Enable mouse movement recording when recording motion mapped to mouse movement.

Live recording captures your actual keyboard, mouse, and movement inputs as
you perform them. This is the most accurate option. Use it when:

- You need exact timing (for example, a game combo or an app shortcut).
- Your macro involves mouse movement or clicks.
- You use a keyboard layout that XKB does not describe.
- The target application is sensitive to input speed.

**Before you start:** bind **Toggle Recording** to a specific temporary slot
(1-4) on your device.
Toggle Recording starts and stops that slot from whatever window you're in, so
you can record in the target application without switching back to the GUI.
Bind **Play Slot** for the same slot if you want to replay the temporary
recording before saving it.
The GUI does not need to stay open while you record. You should also
bind **Cancel Macro Playback**, which stops every running macro immediately.

When Keymasq has grabbed a keyboard, `Ctrl+Alt+Esc` is also reserved as an
emergency combo. Tap it once to cancel all macro playback and release tracked
held outputs after a 200 ms double-tap window. Double-tap it to run a full
daemon runtime reset, release grabbed devices, and let the session reapply
active profiles. `keymasqd` injects it, so you do not need to add it to
your profiles.

**How to record:**

1. Switch to the application you want to record in.
2. Press your **Toggle Recording** key for the chosen slot to start capturing.
3. Perform the inputs you want to capture.
4. Press the same **Toggle Recording** key again to stop.
5. Save the temporary slot from the save dialog, or click **Later** and save it
   from Macro Manager.
6. Open the saved macro to [edit its timeline](macro-editor.md).

The session sends desktop notifications when a recording starts and when it
stops, including the temporary slot number.

Temporary recording slots live in daemon-private slot storage until they are
overwritten or deleted. They survive `keymasqd` restarts and can be relisted by
Macro Manager after the session reconnects. Saving a slot duplicates it into a
regular macro and keeps the slot available for playback. Closing the save
dialog keeps the slot for Macro Manager. Deleting a slot from Macro Manager
removes it. If slot metadata is temporarily unreadable during daemon startup,
Keymasq preserves every possibly related event file and retries on a later
restart. Malformed temporary-slot metadata is discarded, and its unreferenced
event data is removed during orphan cleanup. You cannot play the slot that is
currently recording until recording stops. Keymasq ignores its **Play Slot**
action and sends a desktop notification. Completed recordings in other slots
remain playable. Starting a new recording in the same slot replaces that slot.
Starting a different slot requires a binding that explicitly names that
different slot. Keymasq never round-robins or infers a recording slot for
mapped recording triggers.

Recordings stop after 10 minutes by default. You can change the limit in
`/etc/keymasq/security.toml`, or set it to `0` to disable automatic stopping:

```toml
[recording_guard]
macro_recording_time_limit = 10
```

Restart the daemon after changing this setting:

```sh
sudo systemctl restart keymasqd
```

Starting and stopping from a hotkey keeps the recording clean. If you click
buttons in the GUI to start or stop, those clicks and any mouse movement to
reach them will be captured too, which is rarely what you want.

> **Fallback:** you can also select a slot and click **Record** in Macro
> Manager, then **Stop** in the GUI, but the recording captures any input you
> make in the GUI.

**Recording and save options:**

| Option | What it does |
|---|---|
| Record initial mouse position | When enabled before recording starts, Keymasq records the cursor position automatically and stores it as an editable first cursor move event. The save dialog only reports whether a start position was recorded. |
| Block mouse movement | Prevent accidental mouse movement during playback (requires a grabbed mouse device). |
| Block keyboard | Ignore key presses from grabbed keyboards and remapped keys during playback. See [Blocking physical input](#blocking-physical-input). |

**Recording sources:** the recording settings dialog separates Keymasq output
devices from direct physical input sources.

- Prefer **Recommended: Remapped Output** if you want the macro to capture what
  Keymasq emits after your mappings, combos, and passthrough handling.
- Use **Direct Input Sources** only when you explicitly need raw hardware events
  before Keymasq remapping.
- **Selected sources below are authoritative.** The quick-selection buttons for
  keyboards, mice, and gamepads only update the source list below. They are not
  separate recording state.
- If both a managed physical device and its matching Keymasq passthrough device
  are selected, Keymasq records the passthrough stream and skips the matching
  raw stream to avoid duplicate events.

Keymasq stores recording preferences in
`~/.config/keymasq/recording_settings.toml`. Device-specific overrides use
stable recording IDs instead of volatile `/dev/input/eventN` paths.
If the preferences cannot be written to disk, they remain active for the
current session and Keymasq warns that they may revert after a restart.

![Recording settings with initial mouse position and source options](assets/screenshots/keymasq_macro_recording_settings.png)

![Save dialog for naming your recorded macro before saving](assets/screenshots/keymasq_save_macro_dialog.png)

### Empty macro

An empty macro gives you a blank timeline that you build up manually in the
editor. It needs no recording. Open the editor and add the
events you need.

**How to create one:**

1. Open **Macro Manager**.
2. Click **Empty**.
3. Enter a name for the macro.
4. The editor opens with an empty timeline. Add key presses, mouse clicks, or
   movement events and arrange their timing.
5. Save.

**When to use it:** when you know exactly which inputs you want and don't need
to capture live timing. Examples are a simple keyboard shortcut, a short
button sequence, or a starting point you plan to refine in the editor.

Continue with [Add and edit actions](macro-editor.md#add-and-edit-actions) in
the editor guide. It explains the tracks, input picker, and timing fields.

### Type macro template

Type macro templates are a shortcut for creating simple text-typing macros
without recording. You type the text you want, choose a delay between
keystrokes, and Keymasq builds the macro automatically.

If the text contains characters the keyboard layout cannot type, the dialog
shows an optional Unicode input mode. When enabled, Keymasq emits those
characters by pressing `Ctrl+Shift+U`, releasing all three keys, typing the
hexadecimal codepoint, then pressing `Space` to confirm. Space avoids sending
Enter if the target does not recognize Unicode input. This is best-effort. It
works in many text fields, but some apps, games, terminals, remote sessions, or
input method setups may not accept it.

The selected layout must also provide the Latin `u` chord used to start this
input method and the hexadecimal digits used for the codepoint. Keymasq marks
the option unavailable when it cannot generate a verified chord for that
layout. This commonly applies to layouts that contain only non-Latin letters.

Previously saved macros keep their compiled key events. Recreate a type macro
to use this sequence, or edit its events to release the activation chord before
the codepoint and use Space to confirm.

#### Keyboard layout

Keymasq sends physical key presses, and your desktop turns them into
characters with its keyboard layout. A type macro therefore has to press
different keys for the same text on different layouts: `z` is the physical Y
key on a German layout, and `a` is the physical Q key on a French one.

Set the layout your desktop uses under **Settings > Keyboard layout**. The
default is `us`. The list offers every layout and variant the system's XKB
rules describe, including the "extras" set (`de`, `de(nodeadkeys)`,
`us(dvorak)`, `de(bone)`, and so on), and Keymasq reads the
character tables from that data through libxkbcommon, so AltGr characters
follow the layout. The modifier keys come from the keymap too: most layouts
reach their third level with Right Alt, Neo and Bone with Caps Lock or the
key left of Backspace, and Keymasq holds whichever key the layout defines.
Dead keys are typed the way a person types them: the dead
key, then the base letter (`ê` on a French layout is the `^` key followed by
`e`). The accent character itself is also a compose sequence, and Keymasq
picks the cheapest one the table offers, such as the dead key twice or the
dead key followed by Space. The sequences come from the system's compose
table for your locale, which is what GTK and Qt applications use to combine
them. Characters that neither a key nor a compose sequence produces use the
Unicode input mode above.

The layout is applied when a type macro is created or saved. The stored events
are ordinary key presses and are not changed afterwards, so a type macro made
under one layout keeps typing those physical keys after you switch to another.
Each type macro records the layout it was compiled for in `type_layout`. To
adapt an existing type macro to a new layout, open it and save it again.

Keymasq keeps the layout exactly as written in `settings.toml`. If the value
is not a layout the system's XKB data knows, or libxkbcommon cannot be
loaded, the session logs a warning at startup, the type macro dialogs show
the reason instead of a layout name, and creating a type macro fails with
that reason. Every other feature keeps working. Pick a layout in Settings to
fix it.

Recorded macros and single key mappings are not affected. They store physical
keys, so they follow whatever layout is active when they play.

**How to create one:**

1. Open **Macro Manager**.
2. Click **Type**.
3. Enter the text and adjust the delay settings.
4. Save.

**When to use it:** quick typed phrases, email signatures, chat responses, or
any short text that doesn't need precise timing.

**When to prefer live recording instead:** if your layout is not in the XKB
data, if the target app does not accept Unicode input sequences, or if you
need exact control over timing, live recording gives more reliable results.

![Type Macro dialog with text entry and key-down and pause timing](assets/screenshots/keymasq_type_macro_creation.png)

### Type binding

When mapping a key or button, use the **Type** tab to bind typed text directly.
This creates a normal type macro with a generated `type_text_*` name and maps it
in one step. The macro appears in the Macro Library and can be edited, renamed,
reused, or deleted like any other macro.

Use the Macro Manager's **Type** button instead when you want a named,
reusable macro that can be edited and selected from multiple mappings.

### Type macro inline controls

Type macro text supports inline controls. These work from the Macro Manager's
**Type** dialog, the key selector's **Type** tab, and `keymasq type`.

| Control | Description |
|---|---|
| `<tab>` | Press Tab |
| `<enter>` | Press Enter |
| `<space>` | Press Space |
| `<esc>` | Press Escape |
| `<backspace>` | Press Backspace |
| `<delete>` | Press Delete |
| `<up>` / `<down>` / `<left>` / `<right>` | Press an arrow key |
| `<home>` / `<end>` | Press Home or End |
| `<pageup>` / `<pagedown>` | Press Page Up or Page Down |
| `<KEY:COUNT>` | Repeat a named key control up to 100 times, for example `<tab:3>` or `<down:5>` |
| `<shortcut:MOD+KEY>` | Press a keyboard shortcut, for example `<shortcut:ctrl+l>` or `<shortcut:ctrl+shift+v>` |
| `<move:X:Y>` | Move the pointer to absolute coordinates using the fast natural-move defaults |
| `<click>` / `<lclick>` / `<leftclick>` | Left click |
| `<rclick>` / `<rightclick>` | Right click |
| `<doubleclick>` | Double left click |
| `<click:X:Y>` / `<rclick:X:Y>` / `<doubleclick:X:Y>` | Move to absolute coordinates, then click if the move succeeds |
| `<settle>` | Wait 300 ms |
| `<wait:MS>` | Wait a fixed number of milliseconds |
| `<wait:MIN:MAX>` | Wait a random number of milliseconds in the inclusive range |
| `<macro:NAME>` | Run the saved macro `NAME` and wait for it to finish, for example `<macro:open_chat>` |

Shortcut modifiers are `ctrl`, `shift`, `alt`, and `super`, with `control`,
`meta`, and `win` accepted as modifier aliases.

`<move:X:Y>` uses the normal timeline's natural cursor movement engine with
the fast defaults: `100000` px/s, zero jitter, linear curve, `2` px tolerance,
`3000` ms timeout, and `stop_on_failure=false`. The type syntax does not expose
tuning arguments for this control.

`<macro:NAME>` adds a **Run and wait** call, the same as a
[macro call](#calling-macros-from-macros) added in the timeline editor. The
child plays once at normal speed with mouse movement and clicks replayed, and
typing continues after it finishes. The usual pause between keystrokes applies
before and after the call. The name ends at the first `>`, and surrounding
spaces are ignored. Keymasq looks it up the same way it names macro files:
characters other than letters, digits, `_`, `.`, and `-` become `_`, so
`<macro:open chat>` runs `open_chat`. The name is resolved when playback
reaches the call, so a missing macro stops the type macro there.

Use `\<` to type a literal `<`. Backslashes are otherwise treated as normal
text, so `\\<tab>` types `\<tab>`.

## Using macros

### Playback triggers

Once a macro is saved, you can trigger it in several ways:

| Trigger | Where to set it up |
|---|---|
| Mapped key or button | Device tab → pick a key → set action to **Play Macro** |
| Superkey action | Superkey editor → add a macro action |
| Combo | Combo tab → set the combo's action to **Play Macro** |
| CLI command | In a terminal, run `keymasq macros play <name> [--speed SPEED] [--wait] [--ordered]` |
| GUI button | Macro Manager → click **Play** next to a macro |

`keymasq macros play` accepts a `--speed` multiplier, `--wait` to wait for
completion, and `--ordered` to queue playback with other ordered requests.
See the [CLI reference](cli.md#macros) for details. Mapped macro actions expose
these playback options in the mapping dialog:

- **Speed multiplier** — make the macro faster or slower than it was recorded.
- **Replay mouse movement** — on or off.
- **Replay mouse clicks** — on or off.

These three options belong to the mapping, so two keys can play the same macro
at different speeds. Everything else is a setting of the saved macro and is
edited in the macro editor: loop mode and count, **Finish current run before
stopping**, **Pause on release** and its discard timeout, **Block physical
mouse movement**, and **Block physical keyboard**. Every key, superkey slot, combo, and
analog threshold that plays the macro uses these saved settings, and saving the
macro updates all of them. Mappings cannot override them.

If Keymasq cannot read the saved macro's settings when a profile is applied,
the mapping uses the default settings (play once, no input blocking) instead,
until the macro is saved again or the profile is reapplied. Settings from older
profile files are never used. The mapping still plays the macro's events only
if the macro can be read when it is triggered.

![Mapping dialog for picking a macro and setting speed and replay options](assets/screenshots/keymasq_map_macro_1.png)

### Example: build a Linux autoclicker with a macro

If you want Keymasq to act as a Linux autoclicker, a looped macro is the
better choice when you need a specific click pattern instead of a simple
"repeat while held" pulse.

One straightforward setup:

1. Open **Macro Manager** and create an **Empty Macro**.
2. Right-click the mouse track and add a click, such as left click.
3. Select the click and set its hold duration. The editor creates the press and
   release together.
4. If needed, [adjust the timing](macro-editor.md#adjust-timing) between clicks.
5. Set **Loop** to **While Held** if you want clicking only while the trigger is held, or **Toggle** if you want one press to start and another to stop.
6. Save the macro with a clear name such as `auto_left_click`.
7. Go to the **Device** tab and bind a key or mouse button to **Play Macro**.

Use this approach when you want:

- a repeated click pattern with exact timing
- double-click or burst-click behavior
- a click sequence that also moves the cursor
- a trigger that starts and stops on toggle instead of only while held

For a simpler autoclicker, map a mouse button action and enable
[Rapidfire](actions.md#rapidfire) instead.

### Loop modes

By default a macro plays once and stops. Loop modes let you repeat it
automatically. The loop mode and the release options below are saved with the
macro and apply to every trigger that plays it.

| Mode | Behavior |
|---|---|
| **Once** | Play once and stop. Stored as `none`. |
| **Count** | Play a fixed number of times, then stop. |
| **While Held** | Keep replaying for as long as you hold the trigger key down. Release stops after the current run by default. |
| **Toggle** | Press the trigger once to start looping. Press it again to stop after the current run by default. |

**While Held** and **Toggle** suit repeated actions such as auto-fire
in a game, continuous scrolling, or any workflow where you want the macro to
keep running without pressing the trigger again and again.

For **While Held** and **Toggle** macros, the editor has a **Finish current run
before stopping** option. When it is enabled, releasing a held trigger or
pressing a toggle trigger again lets the current macro pass complete and only
prevents the next repeat. When it is disabled, stop input cancels playback
immediately.

**Pause on release** is available for Once, Count, and While Held. Releasing
the trigger pauses the timeline and releases this instance's held keys,
mouse buttons, and gamepad controls. Holding the same trigger again resumes
the saved position. Outputs released by cleanup are not pressed again, and
their corresponding later release events are skipped. A fresh press event
for the same output starts a new hold normally.

Superkey taps and wheel ticks also send a release, so **Pause on release**
applies to them too. A superkey tap pauses playback after its brief synthetic
press; a wheel tick releases immediately and may pause before any macro events
play. Playback then stays paused until the same trigger resumes it or the
discard timeout expires. With **Never**, it does not expire. Disable **Pause
on release** if you want a Once or Count macro triggered by a tap or wheel tick
to run to completion.

Ordinary timeline gaps retain their remaining duration. An explicit wait
already in progress keeps counting real time while paused. For example, a
10-second wait paused after 2 seconds and resumed 5 seconds later has 3
seconds left. A wait not yet reached receives no credit for earlier pauses.
Active commands and natural mouse moves continue, including command timeouts.
Finishing them does not advance a paused timeline until you hold the trigger
again. Cancel All still cancels playback, including paused instances and
waitable commands.

Once finishes after one pass, Count preserves its repetition count, and While
Held continues repeating while held. After completion, the next press starts
fresh. Toggle does not offer pause on release. Playback without a trigger
lifecycle, such as GUI or CLI playback, ignores pause on release.

With pause enabled, **Discard paused playback after** sets a timeout in
seconds. **Never** disables expiry. Newly enabling pause starts with 60
seconds. Existing pause configurations without a timeout retain Never.

The timeout counts real time from trigger release, including time spent in
an active wait, command, or mouse move. Resuming clears it, and another release
starts a fresh timer. Expiry discards that instance's progress and cancels it
and its descendants, including their active natural mouse moves and waitable
commands. Its parent, siblings, and unrelated invocations keep their own
behavior. After a top-level macro expires, the next press starts fresh.

Each child call can set its own timeout. If a child expires while its parent
is paused with Never, the parent stays paused and retains its position. On
resume, a synchronous parent continues after the expired child call without
restarting it. An ordinary parent without pause enabled can continue as soon
as its synchronous child expires. Never disables an instance's own timeout, but
it does not protect children from cancellation when their ancestor expires.
A child reached after release counts from that release,
not from when the child was created. The JSON field is `pause_timeout_s`, with
`0` meaning Never. Mapping payloads use `macro_pause_timeout_s` internally.

Macro duration is the minimum timeline length of one pass. If the pass reaches
the end of its events before `duration_us`, playback waits until that duration
has elapsed before looping or finishing. Macro speed scales this trailing
duration. Explicit wait controls keep their own wall-clock duration.

Editing, renaming, or deleting a macro stops any looped playback of that macro
before its next repetition. A repetition already in progress finishes using
the version with which it started.

![Loop mode dropdown with Once, Count, While Held, and Toggle](assets/screenshots/keymasq_macro_edit_loop_modes.png)

### Concurrency

Multiple macros can run at the same time. Here's how overlapping playback
works:

- **Once** and **Count** macros can overlap with other running macros. If the
  same mapping has paused playback, including a paused child, pressing it
  resumes those invocations instead of starting another copy.
- **While Held** macros will not start a second copy from the same trigger while one
  is already running. Releasing the trigger finishes, cancels, or pauses the
  current run, depending on the macro's release behavior. A paused run of a
  different macro on the same trigger, such as another superkey slot or the
  previous binding of a remapped key, does not block a new While Held macro.
  The paused run keeps its position until its own macro resumes it, its
  discard timeout expires, or you use Cancel All.
- **Toggle** macros use the trigger as an on/off switch. Pressing it while
  the macro is running either finishes the current run or cancels it
  immediately, depending on the macro's loop stop behavior.
- **Cancel All** (from the GUI or CLI) stops every running macro at once, not
  just one.

There is no built-in limit on how many macros can run at once or how long they
can be. If you create a very long macro or trigger many simultaneously, you're
responsible for the result.

The GUI does not report playback failures during a sequence, such as a missing
target device.

### Blocking physical input

Two macro settings keep your own input from mixing into playback. Both only
affect devices that Keymasq has grabbed.

- **Block physical mouse movement** stops pointer movement from grabbed mice
  while the macro plays.
- **Block physical keyboard** holds back keyboard key presses while the macro
  plays. The rule applies to the key Keymasq would output, not the physical
  input: a gamepad button mapped to a keyboard key is blocked, while a keyboard
  key mapped to a mouse click is not. Passthrough keys, remaps, superkeys,
  combos, and analog thresholds are all covered. Mouse button, wheel, and
  gamepad output is never blocked.

Keyboard blocking follows these rules:

- Keys typed by macros are never blocked. This includes other macros that
  start while the block is active.
- Keys that were already held when playback started stay held, and releasing
  them still works. When a rollover group hands such a key to another member
  that sends the same key, releasing that member lets the key go.
- A key pressed during playback sends nothing, and its release is dropped too.
  A plain key still held when playback ends needs to be pressed again.
- Features that press keys on their own, such as rapidfire, rollover groups,
  superkey taps and holds, and combos, work normally again once playback ends,
  even for a key that was pressed during playback.
- Actions that do not output keys still run, such as commands, profile
  switches, and macro triggers. The macro's own trigger and the emergency
  cancel combo keep working.
- Every macro applies its own setting, including macros called from another
  macro. The keyboard stays blocked while any running macro blocks it.
  **Pause on release** lifts the block until playback resumes.

### Wait controls

A Wait pauses playback for a fixed duration. A Random Wait chooses a duration
between its configured minimum and maximum. Both are explicit macro events.
They keep their configured wall-clock duration when macro speed changes.

An empty timeline gap is different: its elapsed playback time scales with macro
speed. Inserting a Wait leaves later event timestamps unchanged in the editor.
During playback, the wait delays those later events. Use this when an
application needs a fixed pause even if the surrounding key sequence runs
faster.

See [adding and editing waits](macro-editor.md#waits-commands-and-macro-calls).

### Mouse movement

Natural mouse move events are stored at a single timestamp. During playback,
`keymasqd` runs the movement to completion, then shifts later event deadlines
back by the actual elapsed move time. Enable **Stop macro if target can't be
reached** on a natural move when later clicks or key presses should not run
after a timeout or missing cursor feedback.

Use natural movement for fixed screen targets when realtime cursor feedback is
available. Relative moves use offsets from the current position. The older
absolute move is a fallback when natural movement is unavailable. See
[editing mouse movement](macro-editor.md#mouse-movement) for the controls.

### Commands and compositor actions

Waitable Exec events (**Wait for completion** and **Run in parallel**) use the
configured timeout. The session process kills a command that reaches it.
Detached commands instead use the session's default 300-second command timeout.
The three execution modes are:

- **Wait for completion** pauses the timeline at the command until it exits or
  times out.
- **Run in parallel** continues the timeline, then joins the command before the
  parent iteration finishes. The next loop iteration does not start until all
  parallel commands finish. Canceling the macro kills the command.
- **Run detached** continues the timeline and does not join or cancel the
  command. The command can outlive the macro.

Exec events are the recommended way to call existing hardware/vendor tooling
from a macro. For example, you can delegate DPI changes to OpenRazer or
ratbagd tooling:

```sh
razer-cli --device 'Razer DeathAdder V2' --dpi 800
ratbagctl 'Logitech G502 HERO Gaming Mouse' dpi set 800
```

Compositor events fire at their timestamp and macro playback continues
immediately. They are available only when the current session has a supported
compositor listener with compositor dispatch enabled.

See the [editor guide](macro-editor.md#waits-commands-and-macro-calls) to insert
and configure these actions.

### Calling macros from macros

A macro can call another saved macro at a timestamp in its timeline. The call
may wait for the child or run it in parallel. See the
[editor guide](macro-editor.md#waits-commands-and-macro-calls) to add a call.

- **Run and wait** pauses the parent at the marker until the child completes.
  Later parent deadlines move back by the time spent in the child.
- **Run in parallel** lets the parent timeline continue. It is still a child,
  not a detached task. The parent iteration waits for it at the end before the
  next Count/Hold/Toggle iteration can start.
- Each call chooses its own Once, Count, or While Held playback, speed, and
  mouse replay options. Toggle is intentionally a top-level trigger mode and
  is not offered for child calls.
- While Held children share the original trigger's lifecycle. If that key was
  released before the call marker is reached, the child is skipped. Without a
  key lifecycle, such as playback from the GUI or CLI, While Held runs once.
- A child configured to cancel its current run also cancels its descendants.
  Emergency macro cancellation cancels and reaps the entire call tree.

Child calls can select **Pause and resume** under **On release**, independently
of the parent's setting. Every child shares the original trigger's state and
applies its own release behavior. Pausing the parent does not pause ordinary
children or release their outputs. A synchronous parent waits for its child.
A parallel parent can continue its timeline but still joins its children at
the end of the pass. A child with pause enabled that is reached after release
starts paused instead of being skipped.

Pressing the original mapping again resumes all its invocations with paused
instances, including paused children of ordinary parents. That press does not
also start another parent. A pause requested during an active command or mouse
move also reserves the next press for resumption. A child that has already
finished or been cancelled is not restarted by resuming its parent.

Child names are resolved when the marker is reached, so edits to a saved child
take effect without rebuilding the parent. Renaming or deleting a child does
not rewrite callers. A missing or failed child aborts the parent call tree,
even while a parent is paused, releases the remaining children's held outputs,
and logs the full call chain. A child's discard-timeout cancellation is not a
playback failure. The parent and siblings retain their own policies.
If a macro tries to call a name already present in
its active parent chain, Keymasq stops the call tree and logs the attempted
cycle. This runtime check does not scan or rewrite saved macros.

### Profile actions

A macro can enable, disable, or toggle a profile at a timestamp in its
timeline. Profile actions offer the same choices as
[profile actions on mappings](actions.md#profile), including the temporary
activation modes. Playback continues immediately and does not wait for the
profile change. See the
[editor guide](macro-editor.md#waits-commands-and-macro-calls) to add one.

- The trigger is the mapped input that started the top-level macro. Called
  child macros share it.
- **While trigger is held** activates the profile until that trigger is
  released. If the trigger was released before playback reaches the action,
  nothing happens. Playback without a trigger, such as from the GUI or CLI,
  skips these actions as well. When a looping macro repeats the action while
  the trigger stays held, the running activation is kept as it is.
- **Persistent**, **One-shot**, and timeout modes also work without a trigger.
  Persistent actions write `enabled` to the profile file, as mapping actions do.
- Profile activation and deactivation macros skip profile actions, including
  in the macros they call. Otherwise a profile switch could start these macros
  again in an endless loop. A device's
  [connect and disconnect macros](hardware.md#connection-macros) can use them.
- Profiles remap physical input only. A profile enabled by a macro never
  remaps that macro's own output.

Profile names are resolved when the action plays. Renaming a profile does not
rewrite macros that use it.

## Editing macros

Open **Macro Manager** and click a saved macro's row or pencil button to edit
it. Temporary recording slots must be saved as regular macros first. You can
also open the editor from a profile's macro action context menu.

The separate [Macro timeline editor guide](macro-editor.md) covers the timeline,
adding actions, selecting time, moving groups, copying and pasting, deleting or
erasing, timing tools, and saving changes.

In Macro Manager, start typing or press Ctrl+F to filter by name, device type,
or event count. Right-click a saved macro for **Copy Name**, **Play**, **Edit**,
**Duplicate**, and **Delete**. Copy Name gives you its exact name for use in
profiles, superkeys, combos, or the CLI.

## CLI usage

The `keymasq` CLI lets you work with macros from a terminal. It's best for
quick operations. Use the GUI for creating and editing.

| Command | What it does |
|---|---|
| `keymasq macros list` | Show all saved macros with basic info. |
| `keymasq macros play <name>` | Play a macro by name. |
| `keymasq macros cancel` | Stop all currently running macros. |

## Storage

Keymasq stores macros in `/var/lib/keymasq/macros/`, owned by the `keymasq`
system user. Persistent macros use compressed `.kmacro.xz` files. Do not edit
these files by hand. Use the GUI or CLI instead.

During live recording, Keymasq keeps unsaved recordings in temporary slots
backed by daemon-owned private files instead of sending the full event list
through the session. Saving a slot copies that pending recording into
compressed macro storage and leaves the slot in place. Deleting or overwriting
the slot removes the temporary recording.

### Deleting macros

To delete a macro, open **Macro Manager** and click the delete button next to
it.

Deleting a macro does **not** automatically unbind it from keys, superkeys, or
combos that reference it. Those mappings stay in place but stop working.
Pressing the trigger does nothing because the macro no longer exists.
Renaming a macro has the same effect on references to its old name, including
macro calls and `<macro:NAME>` in type macros.

## Security notes

Recording captures raw input, so the normal workflow keeps it explicit.

- **Recording is started explicitly.** It is started from a
  **Toggle Recording** mapping or the **Record** button, the session sends a
  desktop notification when it starts and stops, the daemon stops it at the
  configured time limit, and it writes into the slot you chose. See the
  [Security model](security.md#threat-model) for why Keymasq does not add an
  authentication prompt in front of it.

- **Slots and saved macros are shared.** Keymasq keeps one set of slots and one
  macro library for every user who can own the daemon. See
  [Stored recordings and macros](security.md#stored-recordings-and-macros).

- **Temporary slots are not macro bodies.** Recording creates an opaque
  pending slot. It can be replayed only through an explicit **Play Slot**
  action for that slot. It cannot be fetched, inspected, or edited as a macro
  until it is saved into normal macro storage. Slot storage is daemon-private
  and exists so slots survive daemon restarts, not as a macro library API.

- **Macros are stored in `/var/lib/keymasq/macros/`**, owned by the `keymasq`
  system user, not mixed into your profile files. They are compressed on disk.
  The GUI asks Keymasq to save or play them. It does not write files there
  directly.

- **Emergency playback cancellation** is enabled by default. Tap `Ctrl+Alt+Esc`
  on a keyboard grabbed by Keymasq to cancel all running macro playback and
  release tracked held outputs after a 200 ms double-tap window. Double-tap it
  to release all grabbed devices and rebuild the active runtime mappings.

**Optional security settings** (in `/etc/keymasq/security.toml`). These are
intended for system administrators, and most users do not need to change them:

- **Disable macro recording.** Keymasq then refuses to start recordings,
  shows a "Macro recording disabled" notification when a recording trigger
  fires, and disables the record controls in the GUI. Existing slots and saved
  macros can still be played. This only turns off the built-in recorder; live
  capture, the Device Inspector, and command actions keep working:

  ```toml
  [recording_guard]
  macro_recording_allowed = false
  ```

- **Change the maximum recording duration.** The default is 10 minutes, and `0`
  disables automatic stopping:

  ```toml
  [recording_guard]
  macro_recording_time_limit = 10
  ```

- **Disable the emergency combo** (not recommended):

  ```toml
  [gui]
  emergency_cancel_combo_enabled = false
  ```

Restart `keymasqd` and `keymasq-session` after changing these settings.

## Best practices

- **Name macros clearly.** Use descriptive, stable names like
  `fps_loot_cycle` or `email_signature`. Profiles and combos refer to macros
  by name, so renaming means updating every reference.
- **Reuse, don't duplicate.** If you need the same sequence in multiple
  places, point them all at one saved macro instead of recreating it.
- **Slow down for fragile UIs.** If a target app drops inputs, lower the speed
  multiplier. Explicit wait controls keep their configured wall-clock duration.
- **Set the keyboard layout first.** Type macro templates are compiled for
  the layout in **Settings**. Optional Unicode input can preserve characters
  the layout cannot type, but record the macro live if the target app does
  not accept those sequences.
- **Use wait controls for runtime pauses.** They keep the recorded timeline
  intact while still delaying later playback.
