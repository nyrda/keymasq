import pytest

pytest.importorskip("gi")


def _tab_names(dialog):
    pages = dialog.stack.get_pages()
    return [pages.get_item(index).get_name() for index in range(pages.get_n_items())]


def _built_tabs(dialog):
    return [
        name for name in _tab_names(dialog) if dialog.stack.get_child_by_name(name).get_child()
    ]


def test_only_visited_tabs_are_built():
    from gi.repository import Gtk

    from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog

    dialog = KeySelectorDialog(Gtk.Box(), "Source")
    assert _built_tabs(dialog) == ["special"]

    dialog.stack.set_visible_child_name("mouse")
    mouse_tab = dialog.stack.get_visible_child().get_child()
    dialog.mouse_move_x_spin.set_value(12)
    dialog.stack.set_visible_child_name("special")
    dialog.stack.set_visible_child_name("mouse")

    assert _built_tabs(dialog) == ["special", "mouse"]
    assert dialog.stack.get_visible_child().get_child() is mouse_tab
    assert dialog.mouse_move_x_spin.get_value() == 12


def test_every_tab_builds_when_opened():
    from gi.repository import Gtk

    from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog

    dialog = KeySelectorDialog(
        Gtk.Box(),
        "Source",
        compositor_action_status={
            "compositor_id": "hyprland",
            "listener_name": "hyprland",
            "compositor_dispatch_available": True,
        },
    )
    names = _tab_names(dialog)
    assert "hyprland" in names
    for name in names:
        dialog.stack.set_visible_child_name(name)
    assert _built_tabs(dialog) == names


def test_current_target_is_marked_in_tab_opened_later():
    from gi.repository import Gtk

    from keymasq.common.model.actions import MappingAction
    from keymasq.common.model.core import ActionType
    from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog
    from tests.gui.support import collect_widgets

    action = MappingAction(action_type=ActionType.KEYBOARD, target="key_home")
    dialog = KeySelectorDialog(Gtk.Box(), "Source", action)
    assert dialog.stack.get_visible_child_name() == "keyboard"
    dialog.stack.set_visible_child_name("navigation")

    marked = [
        button._evdev_name
        for button in collect_widgets(dialog.stack.get_visible_child(), Gtk.Button)
        if button.has_css_class("bound-target")
    ]
    assert marked == ["key_home"]


@pytest.mark.parametrize("mapped_rapidfire", [False, True])
def test_repeat_rapidfire_ignores_shared_option_changes(mapped_rapidfire):
    from gi.repository import Gtk

    from keymasq.common.model.actions import MappingAction
    from keymasq.common.model.core import ActionType
    from keymasq.gui.widgets.key_selector.dialog import KeySelectorDialog

    action = MappingAction(
        action_type=ActionType.KEYBOARD,
        target="key_a",
        rapidfire_enabled=mapped_rapidfire,
    )
    dialog = KeySelectorDialog(Gtk.Box(), "Source", action)
    dialog.rapidfire_check.set_active(not mapped_rapidfire)
    dialog.stack.set_visible_child_name("special")
    assert dialog.repeat_rapidfire_check.get_active() is mapped_rapidfire
