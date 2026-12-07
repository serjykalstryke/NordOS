"""Native NordOS desktop application packaging layout."""

from pathlib import Path
import plistlib
import shutil


def apply_layout(
    app, service, bundle, version, copied, copy_tree, profile
):
    if profile["appliance_mode"]:
        raise ValueError("Expected desktop profile.")

    nord = Path("/ApplicationSpace/NordOS")
    native_bundle = nord / "Applications/Nord Write.app"
    native_cloud = nord / "System/Services/NordCloud"

    backend = app / native_bundle.relative_to("/")
    backend.parent.mkdir(parents=True, exist_ok=True)

    shutil.move(str(bundle.parent), str(backend))
    bundle.parent.parent.rmdir()

    runtime = backend / "Contents/Runtime"

    shutil.move(
        str(app / "usr/lib/nord-write"),
        str(runtime)
    )

    # The Kernel API mounts the bundle at /app in a confined launch.
    bundle_launcher = backend / "Contents/MacOS/launch"
    bundle_launcher.write_text(
        '#!/bin/sh\n'
        'runtime="${0%/*}/../Runtime"\n'
        'export NORD_WRITE_SYNC_HELPER="$runtime/sync.py"\n'
        'exec "$runtime/editor" "$@"\n'
    )

    manifest = backend / "Contents/Info.plist"
    data = plistlib.loads(manifest.read_bytes())

    data.setdefault("TypewriterExecution", {})[
        "environment"
    ] = "nordos"

    data["NordOSPayload"] = str(native_bundle)
    data["NordOSRuntimeProfile"] = "isolated-graphical-v1"

    icon = backend / "Contents/Resources/icon.svg"

    if not icon.is_file():
        raise ValueError("Missing Nord Write application icon.")

    data["NordApplicationIcon"] = str(
        native_bundle / "Contents/Resources/icon.svg"
    )

    data["CFBundleShortVersionString"] = version

    manifest.write_bytes(plistlib.dumps(data))

    # Application Space payloads must not be writable
    # by groups or other users, regardless of build umask.
    for entry in (backend, *backend.rglob("*")):
        if entry.is_symlink():
            continue

        if entry.is_file() or entry.is_dir():
            entry.chmod(
                (entry.stat().st_mode & 0o7777) & ~0o022
            )

    launcher = app / "usr/bin/nord-write"
    launcher.unlink()

    launcher.write_text(
        '#!/bin/sh\n'
        'exec /usr/local/bin/nord-user-api launch nord-write "$@"\n'
    )

    launcher.chmod(0o755)

    desktop = app / "usr/share/applications/org.nordos.write.desktop"
    entries = desktop.read_text().splitlines(keepends=True)
    desktop.write_text("".join(
        "Exec=/usr/local/bin/nord-user-api launch nord-write\n"
        if line.startswith("Exec=") else line
        for line in entries
        if not line.startswith("MimeType=")
    ))

    cloud = service / native_cloud.relative_to("/")
    cloud.parent.mkdir(parents=True, exist_ok=True)

    shutil.move(
        str(service / "opt/nordos-cloud"),
        str(cloud)
    )

    (service / "opt/nordos-cloud").symlink_to(native_cloud)
