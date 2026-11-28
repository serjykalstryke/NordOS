#!/usr/bin/python3
import argparse
import os
from pathlib import Path
import subprocess

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk


def show_shortcuts(welcome):
    title = "Welcome to Nord Write" if welcome else "System shortcuts"
    dialog = Gtk.Dialog(title=title)
    dialog.set_type_hint(Gdk.WindowTypeHint.DIALOG)
    dialog.set_position(Gtk.WindowPosition.CENTER)
    dialog.set_default_size(460, -1)
    dialog.add_button("Start Writing" if welcome else "Close", Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)

    body = dialog.get_content_area()
    body.set_border_width(20)
    body.set_spacing(12)
    if welcome:
        intro = Gtk.Label(
            label="Nord Write saves drafts on this device. To sync selected drafts with your Nord Cloud server, connect to Wi-Fi and open the account controls in Nord Write.",
            xalign=0, wrap=True,
        )
        body.add(intro)

    grid = Gtk.Grid(column_spacing=24, row_spacing=10)
    for index, (action, keys) in enumerate((
        ("Open the system menu", "F1 (Fn+F1 on a Mac keyboard)"),
        ("Open network settings", "Ctrl+Alt+W"),
        ("Switch windows", "Alt+Tab"),
        ("Shut down", "Ctrl+Alt+Shift+Q"),
    )):
        grid.attach(Gtk.Label(label=action, xalign=0), 0, index, 1, 1)
        grid.attach(Gtk.Label(label=keys, xalign=0), 1, index, 1, 1)
    body.add(grid)
    body.add(Gtk.Label(label="On a Mac keyboard, Alt is Option (⌥).", xalign=0))
    network = Gtk.Button(label="Network Settings…", halign=Gtk.Align.START)
    network.connect("clicked", lambda *_: subprocess.Popen(["/usr/local/bin/typewriter-network"]))
    body.add(network)

    if welcome:
        dialog.connect("delete-event", lambda *_: True)
    dialog.show_all()
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--first-run", action="store_true")
    args = parser.parse_args()

    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    completed = state / "typewriter" / "welcome-complete"
    if args.first_run and completed.is_file():
        return
    if show_shortcuts(args.first_run) and args.first_run:
        completed.parent.mkdir(parents=True, exist_ok=True)
        completed.touch()


if __name__ == "__main__":
    main()
