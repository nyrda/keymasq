# pyright: reportAttributeAccessIssue=false, reportUnusedFunction=false
from __future__ import annotations

import logging
from collections.abc import Mapping

import evdev
import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, Gtk  # pyright: ignore[reportAttributeAccessIssue]

from keymasq.common.controller_capabilities import (
    hardware_controller_template,
    routed_controller_template,
)
from keymasq.common.keyboard_layouts import KeyboardLayoutError, KeyLegend, key_legends
from keymasq.common.model.core import ActionType
from keymasq.common.model.hardware import HardwareConfig
from keymasq.common.types import JsonObject
from keymasq.common.virtual_device_templates import (
    XBOX_360_TEMPLATE_ID,
    ResolvedVirtualDevice,
    resolve_virtual_devices,
)
from keymasq.gui.session_client import GuiTaskResult, run_gui_task, session_request_async
from keymasq.gui.widgets import input_picker_shared
from keymasq.gui.widgets.gamepad_output_choices import (
    gamepad_output_choice_matches,
    gamepad_output_choices,
    gamepad_output_unavailable_message,
    load_gamepad_output_hardware_configs,
    virtual_device_config,
    virtual_gamepad_count,
)
from keymasq.gui.widgets.mouse_move_units import (
    NATURAL_MOVE_SPEED_MAX_KPX_S,
    speed_px_s_to_kpx_s,
)
from keymasq.gui.widgets.type_macro_layout import TypeMacroLayout
from keymasq.session.hardware import HardwareManager

from .targets import (
    ACTION_DOC_LINKS,
    F_EXTRA,
    KEY_TO_EVDEV,
    MEDIA_KEY_GROUPS,
    MPRIS_MEDIA_GROUPS,
    SYSTEM_KEY_GROUPS,
    _actions_docs_url,
    _keyboard_target_allows_rapidfire,
    _keyboard_target_allows_tap,
    _resolve_gamepad_button_target,
    keyboard_rows_for_layout,
)

log = logging.getLogger(__name__)

_compact_tabs_css_installed = False


def _unit_label(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("dim-label")
    label.set_halign(Gtk.Align.START)
    return label


def _create_actions_docs_button() -> Gtk.Button:
    btn = Gtk.Button(label="?")
    btn.add_css_class("flat")
    btn.add_css_class("actions-docs-button")
    btn.set_tooltip_text("Open documentation for this tab")
    return btn


def _ensure_compact_tabs_css() -> None:
    global _compact_tabs_css_installed
    if _compact_tabs_css_installed:
        return

    display = Gdk.Display.get_default()
    if display is None:
        return

    provider = Gtk.CssProvider()
    provider.load_from_string(
        """
        .compact-map-tabs button {
            padding-left: 7px;
            padding-right: 7px;
            min-height: 28px;
            font-size: 0.85em;
        }
        """
    )
    Gtk.StyleContext.add_provider_for_display(
        display,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
    _compact_tabs_css_installed = True


# X11 and Wayland keycodes are evdev codes plus 8; Broadway numbers keys differently.
_EVDEV_KEYCODE_DISPLAYS = frozenset({"GdkX11Display", "GdkWaylandDisplay"})
_EVDEV_KEYCODE_OFFSET = 8


def _keycode_to_evdev(controller: Gtk.EventController, keycode: int) -> str | None:
    widget = controller.get_widget()
    if widget is None or widget.get_display().__gtype__.name not in _EVDEV_KEYCODE_DISPLAYS:
        return None
    return _evdev_key_name(keycode - _EVDEV_KEYCODE_OFFSET)


def _evdev_key_name(code: int) -> str | None:
    key_name = evdev.ecodes.KEY.get(code)
    names = [key_name] if isinstance(key_name, str) else list(key_name or ())
    return next((name.lower() for name in names if name.startswith("KEY_")), None)


class SharedInputTabsMixin:
    _selection_emit_closes_dialog = False
    _include_keyboard_capture_controls = False
    _include_mpris_controls = True
    _include_mouse_button_controls = True
    _include_mouse_scroll_controls = True
    _include_mouse_move_controls = False
    _include_mouse_move_failure_controls = False
    _mouse_move_commit_label = "Map Move"

    def _close_after_selection_emit(self) -> None:
        if not self._selection_emit_closes_dialog:
            self.close()

    def _create_key_button(
        self, label: str, evdev: str, width: float = 1, large: bool = False, protected: bool = False
    ) -> Gtk.Button:
        btn = Gtk.Button(label=label)
        btn.add_css_class("key-button")

        if large:
            btn.set_size_request(200, 50)
        else:
            base_width = 36
            btn.set_size_request(int(base_width * width), 34)

        if protected:
            btn.add_css_class("protected-key")
            btn.set_tooltip_text("Protected - cannot remap")

        btn._evdev_name = evdev
        btn._protected = protected
        return btn

    def _build_keyboard_tab(self) -> Gtk.Widget:
        self._keyboard_rows = keyboard_rows_for_layout(None)
        scrolled = input_picker_shared.build_keyboard_tab(
            self,
            keyboard_rows=self._keyboard_rows,
            system_key_groups=SYSTEM_KEY_GROUPS,
        )
        self._keyboard_legends_generation = 0
        self._keyboard_layout_state = TypeMacroLayout(self._on_keyboard_layout_changed)
        self.connect("closed", self._on_keyboard_tab_closed)
        self._keyboard_layout_state.refresh()
        if not self._include_keyboard_capture_controls:
            return scrolled

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        scrolled.set_vexpand(True)
        outer.append(scrolled)

        toolbar_sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        toolbar_sep.set_margin_start(12)
        toolbar_sep.set_margin_end(12)
        outer.append(toolbar_sep)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_halign(Gtk.Align.CENTER)
        toolbar.set_margin_top(12)
        toolbar.set_margin_bottom(12)
        toolbar.set_margin_start(12)
        toolbar.set_margin_end(12)

        self.kb_capture_btn = Gtk.Button(label="Capture Key")
        self.kb_capture_btn.connect("clicked", self._on_keyboard_capture_clicked)
        toolbar.append(self.kb_capture_btn)

        self.kb_capture_status = Gtk.Label(label="")
        self.kb_capture_status.add_css_class("dim-label")
        toolbar.append(self.kb_capture_status)

        toolbar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        toolbar.append(Gtk.Label(label="Key code:"))

        self.kb_code_entry = Gtk.Entry()
        self.kb_code_entry.set_placeholder_text("e.g. 125 or key_leftmeta")
        self.kb_code_entry.set_width_chars(18)
        toolbar.append(self.kb_code_entry)

        code_btn = Gtk.Button(label="Map Code")
        code_btn.connect("clicked", self._on_map_code_clicked)
        toolbar.append(code_btn)

        outer.append(toolbar)

        return outer

    def _add_keyboard_capture_controller(self) -> None:
        self._kb_capture_pending = False
        self._kb_capture_controller = Gtk.EventControllerKey()
        self._kb_capture_controller.connect("key-pressed", self._on_keyboard_capture_key_pressed)
        self.add_controller(self._kb_capture_controller)

    def _on_keyboard_tab_closed(self, _dialog: Gtk.Widget) -> None:
        self._keyboard_layout_state.close()
        self._keyboard_legends_generation += 1

    def _on_keyboard_layout_changed(self) -> None:
        state = self._keyboard_layout_state
        if state.loading:
            return
        self._keyboard_legends_generation += 1
        generation = self._keyboard_legends_generation
        layout_id = state.layout_id
        if layout_id is None:
            self._show_keyboard_layout(None, {})
            return

        def load_legends() -> Mapping[int, KeyLegend] | None:
            try:
                return key_legends(layout_id)
            except KeyboardLayoutError:
                return None

        def on_loaded(result: GuiTaskResult[Mapping[int, KeyLegend] | None]) -> bool:
            if generation != self._keyboard_legends_generation:
                return False
            if result.ok and result.value is not None:
                self._show_keyboard_layout(layout_id, result.value)
            else:
                self._show_keyboard_layout(None, {})
            return False

        run_gui_task(load_legends, on_loaded)

    def _show_keyboard_layout(
        self, layout_id: str | None, legends: Mapping[int, KeyLegend]
    ) -> None:
        rows = keyboard_rows_for_layout(layout_id)
        if rows is not self._keyboard_rows:
            self._keyboard_rows = rows
            grid = input_picker_shared.replace_keyboard_grid(self, rows)
            mark_current_target = getattr(self, "_mark_current_target", None)
            if callable(mark_current_target):
                mark_current_target(grid)
        input_picker_shared.apply_key_legends(self._keyboard_grid, legends)

    def _on_keyboard_capture_clicked(self, btn) -> None:
        self._kb_capture_pending = True
        self.kb_capture_status.set_text("Press a key...")

    def _on_keyboard_capture_key_pressed(self, controller, keyval, keycode, state) -> bool:
        if not getattr(self, "_kb_capture_pending", False):
            return False
        evdev_name = _keycode_to_evdev(controller, keycode) or self._keyval_to_evdev(keyval)
        if not evdev_name:
            self.kb_capture_status.set_text("Unrecognized key")
            self._kb_capture_pending = False
            return True
        self.kb_capture_status.set_text(f"Captured: {evdev_name}")
        self._kb_capture_pending = False
        self._emit_keyboard_mapping(evdev_name)
        return True

    def _on_map_code_clicked(self, btn) -> None:
        raw = self.kb_code_entry.get_text().strip().lower()
        if not raw:
            return
        evdev_name = None
        if raw.startswith("key_"):
            evdev_name = raw
        else:
            try:
                evdev_name = _evdev_key_name(int(raw))
            except (TypeError, ValueError):
                evdev_name = None
        if not evdev_name:
            self.kb_code_entry.set_text("")
            self.kb_code_entry.set_placeholder_text("Unknown key code")
            return
        self._emit_keyboard_mapping(evdev_name)

    def _emit_keyboard_mapping(self, evdev_name: str) -> None:
        self._on_keyboard_clicked(None, evdev_name)

    def _keyval_to_evdev(self, keyval: int) -> str | None:
        name = (Gdk.keyval_name(keyval) or "").lower()
        if not name:
            return None
        special = {
            "escape": "key_esc",
            "tab": "key_tab",
            "return": "key_enter",
            "backspace": "key_backspace",
            "space": "key_space",
            "shift_l": "key_leftshift",
            "shift_r": "key_rightshift",
            "control_l": "key_leftctrl",
            "control_r": "key_rightctrl",
            "alt_l": "key_leftalt",
            "alt_r": "key_rightalt",
            "super_l": "key_leftmeta",
            "super_r": "key_rightmeta",
            "menu": "key_menu",
            "left": "key_left",
            "right": "key_right",
            "up": "key_up",
            "down": "key_down",
            "minus": "key_minus",
            "equal": "key_equal",
            "bracketleft": "key_leftbrace",
            "bracketright": "key_rightbrace",
            "backslash": "key_backslash",
            "semicolon": "key_semicolon",
            "apostrophe": "key_apostrophe",
            "comma": "key_comma",
            "period": "key_dot",
            "slash": "key_slash",
        }
        if name in special:
            return special[name]
        if len(name) == 1 and name.isalpha():
            return f"key_{name}"
        if name.isdigit():
            return f"key_{name}"
        if name.startswith("f") and name[1:].isdigit():
            return f"key_{name}"
        return None

    def _build_navigation_tab(self) -> Gtk.Widget:
        return input_picker_shared.build_navigation_tab(self, f_extra=F_EXTRA)

    def _build_media_tab(self) -> Gtk.Widget:
        return input_picker_shared.build_media_tab(
            self,
            media_groups=MEDIA_KEY_GROUPS,
            mpris_groups=MPRIS_MEDIA_GROUPS if self._include_mpris_controls else None,
        )

    def _build_mouse_tab(self) -> Gtk.Widget:
        box = input_picker_shared.build_mouse_tab(self)
        if not self._include_mouse_move_controls:
            return box

        if self._include_mouse_button_controls or self._include_mouse_scroll_controls:
            box.append(Gtk.Separator())

        move_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        move_header.set_halign(Gtk.Align.CENTER)
        move_label = Gtk.Label(label="Move Cursor")
        move_label.add_css_class("heading")
        move_header.append(move_label)
        self.mouse_move_capture_status = Gtk.Label(label="")
        self.mouse_move_capture_status.add_css_class("dim-label")
        self.mouse_move_capture_status.set_halign(Gtk.Align.START)
        move_header.append(self.mouse_move_capture_status)
        box.append(move_header)

        # Mode selector. Natural is the default and leads the group.
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        mode_row.set_halign(Gtk.Align.CENTER)

        self.mouse_move_natural_check = Gtk.CheckButton(label="Natural")
        self.mouse_move_natural_check.set_active(self._mouse_move_mode == "natural")
        self.mouse_move_natural_check.set_tooltip_text(
            "Glide the cursor to a screen position along a human-like path"
        )
        self.mouse_move_natural_check.connect("toggled", self._on_mouse_move_mode_changed)
        mode_row.append(self.mouse_move_natural_check)

        self.mouse_move_rel_check = Gtk.CheckButton(label="Relative")
        self.mouse_move_rel_check.set_group(self.mouse_move_natural_check)
        self.mouse_move_rel_check.set_active(self._mouse_move_mode == "rel")
        self.mouse_move_rel_check.set_tooltip_text(
            "Nudge the cursor by an X/Y offset from where it is now"
        )
        self.mouse_move_rel_check.connect("toggled", self._on_mouse_move_mode_changed)
        mode_row.append(self.mouse_move_rel_check)

        self.mouse_move_abs_check = Gtk.CheckButton(label="Absolute")
        self.mouse_move_abs_check.set_group(self.mouse_move_natural_check)
        self.mouse_move_abs_check.set_active(self._mouse_move_mode == "abs")
        self.mouse_move_abs_check.set_tooltip_text("Warp the cursor instantly to a screen position")
        self.mouse_move_abs_check.connect("toggled", self._on_mouse_move_mode_changed)
        mode_row.append(self.mouse_move_abs_check)

        box.append(mode_row)

        # Target coordinates, kept together so Capture sits beside the X/Y
        # fields it fills in while the commit action stays in the footer.
        coords_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        coords_row.set_halign(Gtk.Align.CENTER)

        capture_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        if not self._position_capture.slurp_available:
            delay_label = Gtk.Label(label="In:")
            capture_row.append(delay_label)

        self.mouse_move_capture_delay_spin = Gtk.SpinButton()
        self.mouse_move_capture_delay_spin.set_adjustment(
            Gtk.Adjustment(
                value=self._position_capture.delay_seconds,
                lower=0.2,
                upper=15.0,
                step_increment=0.2,
            )
        )
        self.mouse_move_capture_delay_spin.set_digits(1)
        self.mouse_move_capture_delay_spin.set_width_chars(4)
        self.mouse_move_capture_delay_spin.set_visible(not self._position_capture.slurp_available)
        capture_row.append(self.mouse_move_capture_delay_spin)

        if not self._position_capture.slurp_available:
            delay_suffix = Gtk.Label(label="s")
            capture_row.append(delay_suffix)

        self.mouse_move_capture_btn = Gtk.Button(label="Capture")
        self.mouse_move_capture_btn.set_tooltip_text("Read the current cursor position into X/Y")
        self.mouse_move_capture_btn.connect("clicked", self._on_capture_position_clicked)
        capture_row.append(self.mouse_move_capture_btn)

        self.mouse_move_capture_row = capture_row
        coords_row.append(self.mouse_move_capture_row)

        coords_row.append(Gtk.Label(label="X"))
        self.mouse_move_x_spin = Gtk.SpinButton()
        self.mouse_move_x_spin.set_adjustment(
            Gtk.Adjustment(value=self._mouse_move_x, lower=-10000, upper=10000, step_increment=1)
        )
        self.mouse_move_x_spin.set_width_chars(6)
        coords_row.append(self.mouse_move_x_spin)

        coords_row.append(Gtk.Label(label="Y"))
        self.mouse_move_y_spin = Gtk.SpinButton()
        self.mouse_move_y_spin.set_adjustment(
            Gtk.Adjustment(value=self._mouse_move_y, lower=-10000, upper=10000, step_increment=1)
        )
        self.mouse_move_y_spin.set_width_chars(6)
        coords_row.append(self.mouse_move_y_spin)

        box.append(coords_row)

        # Natural-only tuning, laid out as an aligned label/value grid.
        natural_row = Gtk.Grid(column_spacing=10, row_spacing=8)
        natural_row.set_halign(Gtk.Align.CENTER)

        speed_label = Gtk.Label(label="Speed:")
        speed_label.set_halign(Gtk.Align.END)
        natural_row.attach(speed_label, 0, 0, 1, 1)
        self.mouse_move_speed_spin = Gtk.SpinButton()
        self.mouse_move_speed_spin.set_adjustment(
            Gtk.Adjustment(
                value=speed_px_s_to_kpx_s(self._mouse_move_speed),
                lower=1.0,
                upper=NATURAL_MOVE_SPEED_MAX_KPX_S,
                step_increment=1.0,
                page_increment=10.0,
            )
        )
        self.mouse_move_speed_spin.set_digits(0)
        self.mouse_move_speed_spin.set_width_chars(4)
        self.mouse_move_speed_spin.set_tooltip_text(
            "Travel speed in thousands of pixels per second"
        )
        natural_row.attach(self.mouse_move_speed_spin, 1, 0, 1, 1)
        natural_row.attach(_unit_label("kpx/s"), 2, 0, 1, 1)

        curve_label = Gtk.Label(label="Curve:")
        curve_label.set_halign(Gtk.Align.END)
        natural_row.attach(curve_label, 3, 0, 1, 1)
        curve_labels = ["Linear", "Natural"]
        self.mouse_move_curve_dropdown = Gtk.DropDown.new_from_strings(curve_labels)
        self.mouse_move_curve_dropdown.set_tooltip_text(
            "Velocity profile: constant or smooth natural acceleration"
        )
        curve_values = ["linear", "natural"]
        try:
            self.mouse_move_curve_dropdown.set_selected(curve_values.index(self._mouse_move_curve))
        except ValueError:
            self.mouse_move_curve_dropdown.set_selected(1)
        natural_row.attach(self.mouse_move_curve_dropdown, 4, 0, 2, 1)

        jitter_label = Gtk.Label(label="Jitter:")
        jitter_label.set_halign(Gtk.Align.END)
        natural_row.attach(jitter_label, 0, 1, 1, 1)
        self.mouse_move_jitter_spin = Gtk.SpinButton()
        self.mouse_move_jitter_spin.set_adjustment(
            Gtk.Adjustment(
                value=self._mouse_move_jitter,
                lower=0.0,
                upper=20.0,
                step_increment=0.1,
                page_increment=1.0,
            )
        )
        self.mouse_move_jitter_spin.set_digits(1)
        self.mouse_move_jitter_spin.set_width_chars(4)
        self.mouse_move_jitter_spin.set_tooltip_text(
            "Random sideways wobble added to the path, in pixels"
        )
        natural_row.attach(self.mouse_move_jitter_spin, 1, 1, 1, 1)
        natural_row.attach(_unit_label("px"), 2, 1, 1, 1)

        tolerance_label = Gtk.Label(label="Tolerance:")
        tolerance_label.set_halign(Gtk.Align.END)
        natural_row.attach(tolerance_label, 3, 1, 1, 1)
        self.mouse_move_tolerance_spin = Gtk.SpinButton()
        self.mouse_move_tolerance_spin.set_adjustment(
            Gtk.Adjustment(
                value=self._mouse_move_tolerance,
                lower=0,
                upper=50,
                step_increment=1,
                page_increment=5,
            )
        )
        self.mouse_move_tolerance_spin.set_width_chars(4)
        self.mouse_move_tolerance_spin.set_tooltip_text(
            "Stop once the cursor is within this many pixels of the target"
        )
        natural_row.attach(self.mouse_move_tolerance_spin, 4, 1, 1, 1)
        natural_row.attach(_unit_label("px"), 5, 1, 1, 1)

        self.mouse_move_natural_options_row = natural_row
        box.append(self.mouse_move_natural_options_row)

        natural_row_2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        natural_row_2.set_halign(Gtk.Align.CENTER)

        duration_label = Gtk.Label(label="Give up after:")
        natural_row_2.append(duration_label)
        self.mouse_move_duration_spin = Gtk.SpinButton()
        self.mouse_move_duration_spin.set_adjustment(
            Gtk.Adjustment(
                value=self._mouse_move_max_duration_ms,
                lower=1,
                upper=30000,
                step_increment=100,
                page_increment=500,
            )
        )
        self.mouse_move_duration_spin.set_width_chars(6)
        self.mouse_move_duration_spin.set_tooltip_text(
            "Abort the move if the target has not been reached within this time"
        )
        natural_row_2.append(self.mouse_move_duration_spin)

        natural_row_2.append(Gtk.Label(label="ms"))

        self.mouse_move_natural_options_row_2 = natural_row_2
        box.append(self.mouse_move_natural_options_row_2)

        self.mouse_move_stop_on_failure_check = Gtk.CheckButton(
            label="Stop macro if target can't be reached"
        )
        self.mouse_move_stop_on_failure_check.set_active(self._mouse_move_stop_on_failure)
        self.mouse_move_stop_on_failure_check.set_tooltip_text(
            "During macro playback, abort the current macro run if natural movement times out"
        )
        self.mouse_move_stop_on_failure_check.set_halign(Gtk.Align.CENTER)
        self.mouse_move_stop_on_failure_check.set_visible(self._include_mouse_move_failure_controls)
        box.append(self.mouse_move_stop_on_failure_check)

        self._update_mouse_move_mode_visibility()

        return box

    def _build_gamepad_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        warning = Gtk.Label(label="")
        warning.set_margin_top(8)
        warning.set_margin_start(12)
        warning.set_margin_end(12)
        warning.set_wrap(True)
        warning.set_xalign(0)
        warning.add_css_class("dim-label")
        warning.add_css_class("warning")
        self._gamepad_output_warning_label = warning
        box.append(warning)
        self._append_gamepad_pickers(box)
        self._update_gamepad_output_warning()
        self._prefill_gamepad_inputs()
        return box

    def _append_gamepad_pickers(self, parent: Gtk.Box) -> None:
        self._virtual_device_config = virtual_device_config()
        self._virtual_gamepad_count = virtual_gamepad_count()
        self._standard_gamepad_picker = input_picker_shared.build_gamepad_tab(self)
        self._template_gamepad_picker = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
        )
        self._template_gamepad_picker.set_margin_top(12)
        self._template_gamepad_picker.set_margin_bottom(12)
        self._template_gamepad_picker.set_margin_start(12)
        self._template_gamepad_picker.set_margin_end(12)
        parent.append(self._standard_gamepad_picker)
        self._template_gamepad_scroll = Gtk.ScrolledWindow(
            vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER
        )
        viewport = Gtk.Viewport(scroll_to_focus=True)
        viewport.set_child(self._template_gamepad_picker)
        self._template_gamepad_scroll.set_child(viewport)
        parent.append(self._template_gamepad_scroll)
        self._refresh_virtual_device_picker()

    def _selected_virtual_device(self) -> ResolvedVirtualDevice | None:
        output_id = self._selected_gamepad_output_id or "virtual-gamepad-1"
        for device in resolve_virtual_devices(
            self._virtual_gamepad_count,
            self._virtual_device_config,
        ):
            if device.output_id == output_id:
                return device
        return None

    def _refresh_virtual_device_picker(self) -> None:
        standard = getattr(self, "_standard_gamepad_picker", None)
        custom = getattr(self, "_template_gamepad_picker", None)
        if standard is None or custom is None:
            return
        if not hasattr(self, "_physical_gamepad_configs"):
            self._physical_gamepad_configs = load_gamepad_output_hardware_configs(HardwareManager)
        device = self._selected_virtual_device()
        template = device.template if device is not None else None
        unknown_rest_axes = frozenset()
        physical_message = None
        for hardware in getattr(self, "_physical_gamepad_configs", []):
            if (
                isinstance(hardware, HardwareConfig)
                and hardware.hardware_id == self._selected_gamepad_output_id
            ):
                template = hardware_controller_template(hardware)
                if not hasattr(self, "_physical_output_inventory"):
                    self._physical_output_inventory = []
                    self._physical_output_loading = True
                    session_request_async(
                        {"command": "list_devices_for_recording", "include_other": True},
                        self._received_physical_output_inventory,
                    )
                routed = next(
                    (
                        item
                        for item in self._physical_output_inventory
                        if item.get("source_hardware_id") == hardware.hardware_id
                        and isinstance(item.get("gamepad_output"), dict)
                    ),
                    None,
                )
                if routed is not None:
                    template, unknown_rest_axes = routed_controller_template(hardware, routed)
                else:
                    physical_message = (
                        "Loading physical output controls…"
                        if self._physical_output_loading
                        else "Grab this controller to select its available output controls."
                    )
                break
        use_template = template is not None and (
            device is None or template.id != XBOX_360_TEMPLATE_ID
        )
        standard.set_visible(not use_template)
        custom.set_visible(use_template)
        self._template_gamepad_scroll.set_visible(use_template)
        if not use_template or template is None:
            return

        while child := custom.get_first_child():
            custom.remove(child)

        if physical_message:
            custom.append(Gtk.Label(label=physical_message, wrap=True))
            return

        from keymasq.gui.widgets.virtual_device_picker import VirtualDevicePicker

        action = getattr(self, "_current_action", None)
        custom.append(
            VirtualDevicePicker(
                template,
                self._on_gamepad_clicked,
                self._on_gamepad_axis_clicked,
                current_target=getattr(action, "target", None),
                current_value=int(getattr(action, "axis_value", 0)),
                unknown_rest_axes=unknown_rest_axes,
            )
        )

    def _received_physical_output_inventory(self, response: JsonObject | None) -> bool:
        self._physical_output_loading = False
        self._physical_output_inventory = (response or {}).get("devices", [])
        self._refresh_virtual_device_picker()
        return False

    def _build_gamepad_output_header(self) -> Gtk.Widget | None:
        choices = self._gamepad_output_choices()
        if len(choices) <= 1 and not self._selected_gamepad_output_id:
            return None

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        arrow = Gtk.Label(label="→")
        arrow.add_css_class("dim-label")
        self._gamepad_output_ids = [output_id for output_id, _label in choices]
        dropdown = Gtk.DropDown.new_from_strings([label for _output_id, label in choices])
        dropdown.set_valign(Gtk.Align.CENTER)
        selected = 0
        for index, output_id in enumerate(self._gamepad_output_ids):
            if gamepad_output_choice_matches(output_id, self._selected_gamepad_output_id):
                selected = index
                break
        dropdown.set_selected(selected)
        dropdown.connect("notify::selected", self._on_gamepad_output_selected)
        self._gamepad_output_dropdown = dropdown
        warning = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        warning.add_css_class("warning")
        self._gamepad_output_warning_icon = warning
        box.append(arrow)
        box.append(dropdown)
        box.append(warning)
        box.set_visible(False)
        self._update_gamepad_output_warning()
        return box

    def _gamepad_output_choices(self) -> list[tuple[str | None, str]]:
        count = getattr(self, "_virtual_gamepad_count", None)
        if count is None:
            count = virtual_gamepad_count()
        config = getattr(self, "_virtual_device_config", None)
        if config is None:
            config = virtual_device_config()
        if not hasattr(self, "_physical_gamepad_configs"):
            self._physical_gamepad_configs = load_gamepad_output_hardware_configs(HardwareManager)
        return gamepad_output_choices(
            self._selected_gamepad_output_id,
            count=count,
            device_config=config,
            hardware_configs=self._physical_gamepad_configs,
        )

    def _on_gamepad_output_selected(self, dropdown: Gtk.DropDown, _param) -> None:
        selected = int(dropdown.get_selected())
        if 0 <= selected < len(self._gamepad_output_ids):
            self._selected_gamepad_output_id = self._gamepad_output_ids[selected]
        self._update_gamepad_output_warning()
        self._refresh_virtual_device_picker()

    def _update_gamepad_output_warning(self) -> None:
        """Warn beside the output dropdown, or above the picker when there is no dropdown."""
        label = self._gamepad_output_warning_label
        icon = self._gamepad_output_warning_icon
        if label is None and icon is None:
            return
        message = gamepad_output_unavailable_message(
            self._selected_gamepad_output_id,
            virtual_gamepad_count(),
            virtual_device_config(),
        )
        if icon is not None:
            icon.set_tooltip_text(message)
            icon.set_visible(bool(message))
            message = None
        if label is not None:
            label.set_label(message or "")
            label.set_visible(bool(message))

    def _rapidfire_fields(self, *, supported: bool = True) -> dict[str, object]:
        check = getattr(self, "rapidfire_check", None)
        if not supported or check is None:
            return {
                "rapidfire_enabled": False,
                "rapidfire_hold_ms": 20,
                "rapidfire_wait_ms": 20,
            }
        return {
            "rapidfire_enabled": bool(self._rapidfire_enabled),
            "rapidfire_hold_ms": int(self.hold_spin.get_value()),
            "rapidfire_wait_ms": int(self.wait_spin.get_value()),
        }

    def _tap_fields(self, *, supported: bool = True) -> dict[str, object]:
        if not supported:
            return {"tap_enabled": False, "tap_hold_ms": 150}
        return {
            "tap_enabled": bool(self._tap_enabled),
            "tap_hold_ms": int(self.tap_spin.get_value()),
        }

    def _input_option_fields(
        self,
        *,
        rapidfire_supported: bool = True,
        tap_supported: bool = True,
    ) -> dict[str, object]:
        fields = self._rapidfire_fields(supported=rapidfire_supported)
        fields.update(self._tap_fields(supported=tap_supported))
        return fields

    def _on_mpris_clicked(self, btn, command: str) -> None:
        self._warn_and_clear_unsupported_rapidfire(ActionType.MPRIS)
        action = self._build_selected_action(
            ActionType.MPRIS,
            mpris_command=command,
        )
        self._emit_selected_action(action)
        self._close_after_selection_emit()

    def _on_keyboard_clicked(self, btn, evdev_name: str):
        use_rapidfire = _keyboard_target_allows_rapidfire(evdev_name)
        use_tap = _keyboard_target_allows_tap(evdev_name)
        action = self._build_selected_action(
            ActionType.KEYBOARD,
            target=evdev_name,
            **self._input_option_fields(
                rapidfire_supported=use_rapidfire,
                tap_supported=use_tap,
            ),
        )
        self._emit_selected_action(action)
        self._close_after_selection_emit()

    def _on_f_key_selected(self, btn):
        idx = self.f_dropdown.get_selected()
        f_key = F_EXTRA[idx]
        evdev_name = KEY_TO_EVDEV.get(f_key)
        if evdev_name:
            self._on_keyboard_clicked(btn, evdev_name)

    def _on_mouse_clicked(self, btn, evdev_name: str):
        action = self._build_selected_action(
            ActionType.MOUSE,
            target=evdev_name,
            **self._input_option_fields(),
        )
        self._emit_selected_action(action)
        self._close_after_selection_emit()

    def _on_gamepad_clicked(self, btn, evdev_name: str):
        action = self._build_selected_action(
            ActionType.GAMEPAD,
            target=evdev_name,
            output_id=self._selected_gamepad_output_id,
            **self._input_option_fields(),
        )
        self._emit_selected_action(action)
        self._close_after_selection_emit()

    def _on_gamepad_axis_clicked(self, btn, axis_target: str, axis_value: int):
        action = self._build_selected_action(
            ActionType.GAMEPAD_AXIS,
            target=axis_target,
            axis_value=int(axis_value),
            output_id=self._selected_gamepad_output_id,
            **self._input_option_fields(),
        )
        self._emit_selected_action(action)
        self._close_after_selection_emit()

    def _on_gamepad_code_clicked(self, widget) -> None:
        evdev_name = _resolve_gamepad_button_target(self.gamepad_code_entry.get_text())
        if not evdev_name:
            self.gamepad_code_entry.set_text("")
            self.gamepad_code_entry.set_placeholder_text("Unknown button code")
            return
        self._on_gamepad_clicked(widget, evdev_name)

    def _active_actions_docs_link(self) -> tuple[str, str] | None:
        child_name = self.stack.get_visible_child_name()
        if not child_name:
            return None
        return ACTION_DOC_LINKS.get(child_name)

    def _update_actions_docs_button(self) -> None:
        if not hasattr(self, "actions_docs_btn"):
            return
        link = self._active_actions_docs_link()
        self.actions_docs_btn.set_visible(link is not None)
        if link is None:
            return
        _anchor, title = link
        self.actions_docs_btn.set_tooltip_text(f"Open {title} documentation")

    def _on_actions_docs_clicked(self, _button: Gtk.Button) -> None:
        link = self._active_actions_docs_link()
        if link is None:
            return
        anchor, _title = link
        url = _actions_docs_url(anchor)
        try:
            launcher = Gtk.UriLauncher.new(url)
            launcher.launch(None, None, None)
        except Exception:
            log.exception("Could not open action documentation %s", url)

    def _on_f_dropdown_changed(self, dropdown, pspec, btn: Gtk.Button):
        idx = dropdown.get_selected()
        f_key = F_EXTRA[idx]
        btn.set_label(f"Map {f_key}")
