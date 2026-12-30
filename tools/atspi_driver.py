#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Drive a GTK application in the guest through the accessibility bus (AT-SPI), for the graphical smoke tests.

Runs inside the VM as the logged-in user (tools/install_gui_smoke.py copies it in). Widgets are found by their
role and accessible name, the way a screen reader finds them, so a change of layout does not break the test.

    atspi_driver.py APP dump                     every showing widget: role and name
    atspi_driver.py APP click NAME               press the button, check box or row named NAME
    atspi_driver.py APP set NAME TEXT            put TEXT in the entry named NAME
    atspi_driver.py APP state NAME               SENSITIVE or INSENSITIVE, and CHECKED when it is ticked
    atspi_driver.py APP pick TEXT                choose the list row named TEXT (else the first containing it)
    atspi_driver.py APP text                     the text of every showing label, one per line

APP is the application's AT-SPI name (GTK uses the program name). Prints OK or FOUND-NOTHING, so the test can
tell a missing widget from a broken bus.
"""

import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

BUTTONS = {Atspi.Role.PUSH_BUTTON, Atspi.Role.CHECK_BOX, Atspi.Role.TOGGLE_BUTTON, Atspi.Role.RADIO_BUTTON,
           Atspi.Role.LIST_ITEM, Atspi.Role.MENU_ITEM}
ENTRIES = {Atspi.Role.ENTRY, Atspi.Role.PASSWORD_TEXT, Atspi.Role.TEXT}


def application(name: str):
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(index)
        if app is not None and app.get_name() == name:
            return app
    return None


def showing(node) -> bool:
    return node.get_state_set().contains(Atspi.StateType.SHOWING)


def walk(node):
    yield node
    for index in range(node.get_child_count()):
        child = node.get_child_at_index(index)
        if child is not None:
            yield from walk(child)


def find(app, roles, name: str, partial: bool = False):
    for node in walk(app):
        label = (node.get_name() or "").strip()
        if node.get_role() in roles and showing(node) and (name in label if partial else label == name):
            return node
    return None


def press(node) -> bool:
    action = node.get_action_iface()
    if action is None or action.get_n_actions() == 0:
        return False
    return action.do_action(0)


def main() -> int:
    app = application(sys.argv[1])
    if app is None:
        print("NO-APP")
        return 1
    command, arguments = sys.argv[2], sys.argv[3:]
    if command == "dump":
        for node in walk(app):
            if showing(node):
                print(node.get_role_name(), repr(node.get_name()))
        return 0
    if command == "text":
        for node in walk(app):
            if node.get_role() == Atspi.Role.LABEL and showing(node) and node.get_name():
                print(node.get_name())
        return 0
    if command == "click":
        node = find(app, BUTTONS, arguments[0])
        # GTK 4 gives check buttons no action: NO-ACTION tells the caller to use the keyboard (its mnemonic).
        print("FOUND-NOTHING" if node is None else "OK" if press(node) else "NO-ACTION")
        return 0
    if command == "pick":
        # The row named exactly TEXT, else the first whose name contains it.
        node = (find(app, {Atspi.Role.LIST_ITEM}, arguments[0]) or
                find(app, {Atspi.Role.LIST_ITEM}, arguments[0], partial=True))
        if node is None:
            print("FOUND-NOTHING")
            return 0
        parent = node.get_parent()
        selection = parent.get_selection_iface() if parent is not None else None
        if selection is not None:
            selection.select_child(node.get_index_in_parent())
        else:
            press(node)
        print("OK")
        return 0
    if command == "set":
        node = find(app, ENTRIES, arguments[0])
        editable = node.get_editable_text_iface() if node is not None else None
        if editable is None:
            print("FOUND-NOTHING")
            return 0
        editable.set_text_contents(arguments[1])
        print("OK")
        return 0
    if command == "state":
        node = find(app, BUTTONS | ENTRIES, arguments[0])
        if node is None:
            print("FOUND-NOTHING")
            return 0
        states = node.get_state_set()
        print(("SENSITIVE" if states.contains(Atspi.StateType.SENSITIVE) else "INSENSITIVE") +
              (" CHECKED" if states.contains(Atspi.StateType.CHECKED) else ""))
        return 0
    print(f"unknown command {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
