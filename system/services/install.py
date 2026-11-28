#!/usr/bin/python3
import fcntl
import os
import shutil
import subprocess
import sys

sys.path.insert(0, "/usr/local/lib/typewriter")
from adapters.sources import debian
from library.account import valid_password, valid_username
from library.applications import STARTUP_APP, applications
from platform_linux.account import configure_account
from platform_linux.boot import LIVE_ROOT, installer_boot
from platform_linux.storage import fingerprint, install_disks, install_target, make_bootable


def progress(message):
    print(f"Progress: {message}", flush=True)


def install(disk, selected, registered, username, password):
    with install_target(disk, progress) as target:
        progress(f"Setting up {selected.name}…")
        for app in registered.values():
            if app.id != selected.id:
                debian.remove(app, target)
                shutil.rmtree(target / app.bundle.relative_to("/"))
        if not debian.installed(selected, target):
            raise RuntimeError(f"The installed copy of {selected.name} could not be verified.")
        (target / STARTUP_APP.relative_to("/")).write_text(selected.id + "\n")

        for path in (
            "etc/sudoers.d/typewriter-install", "usr/local/bin/typewriter-installer",
            "usr/local/sbin/typewriter-install",
        ):
            (target / path).unlink()
        progress("Creating your account…")
        configure_account(target, username, password)
        progress("Setting up system startup…")
        make_bootable(target)


def installer_boot_accounts(database):
    return {line.split(":", 1)[0] for line in (LIVE_ROOT / "etc" / database).read_text().splitlines()}


def main():
    if os.geteuid() != 0 or len(sys.argv) != 6 or sys.argv[5] != "ERASE" or not installer_boot():
        raise RuntimeError("Start the installer from the Typewriter USB in EFI mode.")

    disk_path, expected_disk, app_id, username = sys.argv[1:5]
    password = sys.stdin.readline(130).removesuffix("\n")
    if not valid_username(username) or not valid_password(password):
        raise RuntimeError("Enter a valid username and password.")
    if username != "writer":
        for database in ("passwd", "group"):
            existing = installer_boot_accounts(database)
            if username in existing:
                raise RuntimeError("This username is reserved. Choose another username.")
    registered = applications()
    selected = registered.get(app_id)
    if selected is None or not os.access(selected.launcher, os.X_OK) or not debian.installed(selected):
        raise RuntimeError("The selected writing app is unavailable. Choose another app or recreate the installation USB.")

    with open("/run/typewriter-install.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Another installation is in progress.") from error
        disk = next((d for d in install_disks() if d["path"] == disk_path), None)
        if disk is None or fingerprint(disk) != expected_disk:
            raise RuntimeError("The selected drive changed or is in use. Choose a drive again.")
        install(disk["path"], selected, registered, username, password)
    progress("Installation complete.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
