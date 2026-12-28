# CLI reference

The `keymasq` command-line interface provides quick access to status, macros,
profiles, hardware masking, and diagnostics without opening the GUI.

## Global options

```
keymasq [--json] [--version] <command>
```

| Option | Description |
|---|---|
| `--json` | Print raw session response as JSON |
| `--version` | Show version number |
| `-h, --help` | Show help |

Each command also accepts `--json` after its name, for example
`keymasq status --json`.

## Commands

### status

Show Keymasq runtime status.

```bash
keymasq status
keymasq --json status
```

### type

Submit text as a temporary keyboard macro. Requests can run concurrently. Use
`--ordered` to serialize with other requests that opt in, and `--wait` to wait
for completion and cancel this request on interruption.

```bash
keymasq type "hello"
echo "hello" | keymasq type
keymasq type --speed 1.5 "hello"
keymasq type "café"
keymasq type "user<tab>password<enter>"
keymasq type "user<tab><wait:100:250>password<enter>"
keymasq type "<shortcut:ctrl+l><delete>query<enter>"
keymasq type "<down:5><enter>"
keymasq type "<move:420:180><click>"
keymasq type "<click:420:180><doubleclick>"
keymasq type "<macro:open_chat>hello<enter>"
keymasq type --no-unicode "café"
keymasq type --layout de "Straße"
keymasq type --print-json "hello"
```

| Option | Description |
|---|---|
| `--down-ms MS` | Key down duration for each typed key. Use `0` for no hold delay. Default: `5` |
| `--pause-ms MS` | Pause between typed characters. Use `0` for no inter-key delay. Default: `10` |
| `--speed SPEED` | Playback speed multiplier for event timestamps. Explicit wait controls keep their wall-clock duration. Default: `1.0` |
| `--no-unicode` | Fail on unsupported characters instead of using Linux Ctrl+Shift+U input |
| `--layout LAYOUT` | XKB layout to type for, such as `de` or `us(dvorak)`. Default: the Keymasq keyboard layout setting |
| `--ordered` | Serialize with other requests that opt into ordering |
| `--wait` | Wait for completion. SIGINT or SIGTERM cancels this request |
| `--print-json` | Print the compiled macro JSON instead of playing it |

When no text argument is given, `type` reads the full text from stdin. By
default, unsupported characters fall back to Linux Unicode input
(`Ctrl+Shift+U`). Use `--no-unicode` when you want direct key events only.

Keys are chosen for the keyboard layout in **Settings > Keyboard layout**, so
`z` presses the physical Y key on a German layout. `--layout` overrides the
setting for one command. See [Keyboard layout](macros.md#keyboard-layout).

Type text supports inline controls such as `<tab>`, `<shortcut:ctrl+l>`,
`<move:X:Y>`, `<click:X:Y>`, and `<wait:MS>`. See
[Type Macro Inline Controls](macros.md#type-macro-inline-controls) for the
full reference.

### profiles

Manage profile state.

```bash
keymasq profiles list
keymasq profiles enable <profile_name>
keymasq profiles disable <profile_name>
keymasq profiles toggle <profile_name>
```

| Subcommand | Description |
|---|---|
| `list` | Show devices and profiles overview |
| `enable <name>` | Enable a profile |
| `disable <name>` | Disable a profile |
| `toggle <name>` | Toggle profile enabled state |

### virtual-devices

Switch custom virtual devices and set the number of standard virtual gamepads.

```bash
keymasq virtual-devices list
keymasq virtual-devices enable <output_id>
keymasq virtual-devices disable <output_id>
keymasq virtual-devices toggle <output_id>
keymasq virtual-devices count
keymasq virtual-devices count 2
```

| Subcommand | Description |
|---|---|
| `list` | Show the standard gamepad count and each custom output with its state |
| `enable <output_id>` | Create a custom virtual device |
| `disable <output_id>` | Remove a custom virtual device and keep its configuration and mappings |
| `toggle <output_id>` | Switch a custom virtual device to the other state |
| `count [0-4]` | Show or set the number of standard virtual gamepads |

Changes apply immediately and persist across restarts. `enable` returns after
the virtual device exists, so you can run it right before starting a game. If
`keymasqd` is not connected, the command saves the change and prints a warning. The
standard `virtual-gamepad-N` outputs have no individual switch. Use `count` for
them. See [Switching an output off](gamepad.md#switching-an-output-off).

### mpris

Control tracked MPRIS media players with Keymasq's media policy.

```bash
keymasq mpris play-pause
keymasq mpris play
keymasq mpris pause
keymasq mpris next
keymasq mpris previous
keymasq mpris stop
keymasq mpris status
keymasq mpris status --json
```

| Subcommand | Description |
|---|---|
| `play-pause` | Pause all playing players, or play the latest started inactive player when nothing is playing |
| `play` | Play the latest user-started player, falling back to the latest detected player |
| `pause` | Pause all currently playing players |
| `next` | Send Next to the latest detected player that supports it |
| `previous` | Send Previous to the latest detected player that supports it |
| `stop` | Stop all currently playing players |
| `status` | Show tracked players, playback state, current metadata, capabilities, and action targets |

`mpris status --json` prints the same MPRIS tracking snapshot Keymasq uses for
actions. It includes raw player IDs for debugging, plus playback state, current
track metadata when the player exposes it, capabilities, and routing order.

### macros

Control macro playback.

```bash
keymasq macros list
keymasq macros create <name> [--force] [JSON]
keymasq macros play <name> [--speed SPEED] [--wait] [--ordered]
keymasq macros delete <name>
keymasq macros cancel
```

| Subcommand | Description |
|---|---|
| `list` | List available macros |
| `create <name>` | Create a stored timeline macro from JSON |
| `play <name>` | Play a macro by name |
| `delete <name>` | Delete a stored macro |
| `cancel` | Cancel all running macro playback |

**Options for `play`:**

| Option | Description |
|---|---|
| `--speed SPEED` | Playback speed multiplier for event timestamps. Explicit wait controls are not scaled. Default: `1.0` |
| `--wait` | Wait for the terminal playback result. Interruption cancels this request |
| `--ordered` | Opt into the shared FIFO with other ordered requests. Concurrent playback is the default |

**Options for `create`:**

| Option | Description |
|---|---|
| `-f, --force` | Overwrite an existing macro by updating it |

`macros create` reads canonical macro JSON from stdin when no JSON argument is
provided. It accepts either a macro object with an `events` field or a raw
event list. The stored macro always uses the name given on the command line.
These are normal timeline macros. They can contain the complete event schema,
and you can open and edit them in the GUI. keymasqd writes stored macros as
compressed `.kmacro.xz` files.

```bash
keymasq type "test123üäß<tab><wait:20>12345<tab><wait:20>" --print-json \
  | keymasq macros create type_stuff

cat macro.json | keymasq macros create imported_macro
```

`--print-json` emits the compiled event timeline only, so a macro stored this
way is a plain event macro for the layout in effect (or `--layout`). It keeps
those key events when the keyboard layout setting changes and does not open
as a type macro in the editor. Create type macros with editable text in the
GUI.

### masking

Manage [hardware masking](hardware-masking.md) from a terminal or over SSH.

```bash
keymasq masking list
keymasq masking show <device>
keymasq masking enable <device> [--yes | --no-prompt]
keymasq masking confirm <device>
keymasq masking disable <device> [--no-wait]
keymasq masking disable --all
keymasq masking resume
```

| Subcommand | Description |
|---|---|
| `list` | List maskable devices, including saved masks for unplugged devices, with their state |
| `show <device>` | Show the state, scope, and last error of one device |
| `enable <device>` | Mask a device and wait until it is masked, confirmed, or waiting to reconnect |
| `confirm <device>` | Keep a mask that is waiting for confirmation |
| `disable <device>` | Turn masking off, restore access, and forget the saved choice |
| `disable --all` | Turn masking off for every device |
| `resume` | Enable remapping after an administrative recovery |

`<device>` accepts any of these. Each form must match exactly one device.
If it matches several, the command lists them and exits with status 2.

| Form | Example |
|---|---|
| Device ID, or a unique prefix of at least 4 characters | `3f9a0c1e2b4d` |
| Connection, such as the USB port | `3-2.1` |
| Vendor and product ID | `28de:1205` |
| Device name, ignoring case | `"Steam Deck Controller"` |

Device IDs stay the same across reconnects and reboots. Use them in scripts.
`list` shows the first 12 characters.

When you mask a device for the first time, `enable` waits for the replacement
input and then asks whether your input still works. Type `y` to keep masking.
Any other answer, pressing Ctrl+C, or no answer before the confirmation
deadline restores access. With `--no-prompt`, without a terminal, or with
`--json`, `enable` stops at the confirmation step. Run
`keymasq masking confirm <device>` before the deadline, or access is restored.
With `--yes`, `enable` keeps the mask without asking. That also skips the
automatic restore, so use it only when you know masking works for the device.
A device you confirmed before is masked again without asking.

| Option | Description |
|---|---|
| `-y`, `--yes` | `enable`: keep the mask without asking |
| `--no-prompt` | `enable`: stop at the confirmation step instead of asking |
| `--no-wait` | `disable <device>`: return without waiting until access is restored |
| `--json` | Print the masking state as JSON |

`resume` succeeds when remapping is not paused, changes nothing, prints
`Remapping is not paused`, and exits with status 0. It fails while a paused
device still waits for recovery.

`list --json` prints `available`, `remapping_suspended`, `message`, and a
`devices` array. `resume --json` prints `status` and `resumed`, which is
`false` when remapping was not paused. The other subcommands print a single
`device` object. Each device has its `id`, `name`, `vendor`, `product`,
`transport`, `connection`, `supported`, `scope`, `warning`, the displayed
`summary`, and a `mask` object with `state`, `lifecycle`, `enabled`,
`persist`, `failure`, and retry and confirmation countdowns.

### diagnostics

Toggle keymasqd latency diagnostics.

```bash
keymasq diagnostics on [--interval SECONDS] [--include CATEGORY] [--exclude CATEGORY]
keymasq diagnostics off
```

When enabled, keymasqd logs periodic latency percentiles (p50, p95, p99, max).
View them with:

```bash
journalctl -u keymasqd -f
```

| Option | Description |
|---|---|
| `--interval SECONDS` | Logging interval in seconds. Default: `5` |
| `--include CATEGORY` | Add a diagnostics category: `mainline`, `combo`, `macro`, `internal`, or `all`. Repeat to add several |
| `--exclude CATEGORY` | Hide a diagnostics category after includes are applied: `mainline`, `combo`, `macro`, or `internal`. Repeat to hide several |

The default category is `mainline`, which shows the normal passthrough and
remap-action paths. Use `--include combo` for combo-specific timing and
`--include macro` for stored-macro loading and playback timing, or
`--include internal` for low-level daemon details.

See [Playback requests](playback-requests.md) for completion results, exit codes,
and the session protocol for third-party clients.
