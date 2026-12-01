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

    runtime = backend / "Contents/Runtime"

    shutil.move(
        str(app / "usr/lib/nord-write"),
        str(runtime)
    )

    (app / "usr/lib/nord-write").symlink_to(
        native_bundle / "Contents/Runtime"
    )

    (app / "Applications/Nord Write.app").symlink_to(
        native_bundle
    )

    manifest = backend / "Contents/Info.plist"
    data = plistlib.loads(manifest.read_bytes())

    data.setdefault("TypewriterExecution", {})[
        "environment"
    ] = "nordos"

    data["NordOSPayload"] = str(native_bundle)
    data["CFBundleShortVersionString"] = version

    manifest.write_bytes(plistlib.dumps(data))

    launcher = app / "usr/bin/nord-write"
    launcher.unlink()

    launcher.write_text(
        '#!/bin/sh\n'
        'exec "/ApplicationSpace/NordOS/Applications/'
        'Nord Write.app/Contents/MacOS/launch" "$@"\n'
    )

    launcher.chmod(0o755)

    cloud = service / native_cloud.relative_to("/")
    cloud.parent.mkdir(parents=True, exist_ok=True)

    shutil.move(
        str(service / "opt/nordos-cloud"),
        str(cloud)
    )

    (service / "opt/nordos-cloud").symlink_to(native_cloud)
