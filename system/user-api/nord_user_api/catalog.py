"""Authoritative catalog of installed NordOS applications."""

import plistlib
import re

from pathlib import Path

from .backends import BackendError


IDENTIFIER = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
)

GENERIC_ICON = "application-x-executable"


def valid_identifier(value):
    return (
        isinstance(value, str)
        and IDENTIFIER.fullmatch(value) is not None
    )


def protected_icon(backend, candidate):
    """Resolve an icon without trusting User Space metadata."""

    try:
        path = Path(candidate)

        if not path.is_absolute():
            return None

        path = path.resolve(strict=True)

        backend._verify_protected_path(path)

        if path.suffix.lower() not in (
            ".png", ".svg", ".xpm",
            ".icns", ".jpg", ".jpeg"
        ):
            return None

        return str(path)

    except (OSError, BackendError, ValueError, RuntimeError):
        return None


def application_icon(backend, payload, manifest):
    """Resolve native application presentation metadata."""

    icon = manifest.get(
        "NordApplicationIcon",
        manifest.get("NordDiscoveryIcon", "")
    )

    if isinstance(icon, str) and icon:
        if icon.startswith("/"):
            resolved = protected_icon(backend, icon)

            if resolved:
                return resolved

        elif valid_identifier(icon):
            return icon

    bundle_icon = manifest.get("CFBundleIconFile", "")

    if (
        isinstance(bundle_icon, str)
        and bundle_icon
        and Path(bundle_icon).name == bundle_icon
    ):
        resources = payload / "Contents/Resources"

        for candidate in (
            resources / bundle_icon,
            resources / f"{bundle_icon}.icns",
            resources / f"{bundle_icon}.png"
        ):
            resolved = protected_icon(backend, candidate)

            if resolved:
                return resolved

    return GENERIC_ICON


def read_registration(backend, environment, payload):
    """Construct a record from a verified installed manifest."""

    manifest_path = payload / "Contents/Info.plist"

    backend._verify_protected_path(manifest_path)

    manifest = plistlib.loads(
        manifest_path.read_bytes()
    )

    identifier = manifest["TypewriterID"]

    if not valid_identifier(identifier):
        raise BackendError("Invalid application identity.")

    execution = manifest["TypewriterExecution"]

    record = backend.verify_registration({
        "id": identifier,
        "name": manifest["CFBundleDisplayName"],
        "version": manifest.get(
            "CFBundleShortVersionString", ""
        ),
        "environment": environment,
        "architecture": execution["architecture"],
        "category": "Applications",
        "reference": "",
        "payload": str(payload)
    })

    if (
        not isinstance(record["name"], str)
        or not record["name"].strip()
    ):
        raise BackendError("Invalid application name.")

    desktop_id = manifest.get(
        "NordDesktopId", identifier
    )

    if not valid_identifier(desktop_id):
        desktop_id = identifier

    window_class = manifest.get(
        "NordStartupWMClass", ""
    )

    if (
        not isinstance(window_class, str)
        or len(window_class) > 256
        or any(c in window_class for c in "\r\n\x00")
    ):
        window_class = ""

    record.update({
        "icon": application_icon(
            backend, payload, manifest
        ),
        "desktop_id": desktop_id,
        "startup_wm_class": window_class,
        "runtime_available": bool(backend.available)
    })

    return record


def installed_applications(backends):
    """Enumerate installed identities independently of pointers."""

    records = {}
    ambiguous = set()

    for environment in ("nordos", "linux"):
        backend = backends.get(environment)

        if backend is None:
            continue

        directory = getattr(backend, "applications", None)

        if directory is None:
            continue

        for payload in sorted(directory.glob("*.app")):
            try:
                record = read_registration(
                    backend, environment, payload
                )

                identifier = record["id"]

                if identifier in records:
                    ambiguous.add(identifier)

                records[identifier] = record

            except (
                OSError, BackendError, ValueError,
                TypeError, KeyError, AttributeError,
                plistlib.InvalidFileException
            ):
                continue

    # Ambiguous identities are not launchable. Other valid
    # applications remain available.
    for identifier in ambiguous:
        records.pop(identifier, None)

    # A transitional desktop alias cannot claim another
    # application's canonical identity.
    aliases = {}

    for identifier, record in records.items():
        alias = record["desktop_id"]

        aliases.setdefault(alias, []).append(identifier)

    for identifier, record in records.items():
        alias = record["desktop_id"]

        if (
            len(aliases[alias]) > 1
            or (alias in records and alias != identifier)
        ):
            record["desktop_id"] = identifier

    return records
