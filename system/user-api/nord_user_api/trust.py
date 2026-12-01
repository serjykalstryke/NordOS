"""NordOS application ownership and execution trust policy."""

import errno
import os
import pwd
import stat

from pathlib import Path


INSTALLATION_ACCOUNT = "nord-install"
PAYLOAD_ACCOUNT = "nord-payload"


class TrustError(Exception):
    pass


def account_uid(name):
    try:
        return pwd.getpwnam(name).pw_uid
    except KeyError:
        return None


def payload_owner_uid():
    """The passive owner must not be an installation identity."""

    try:
        account = pwd.getpwnam(PAYLOAD_ACCOUNT)
    except KeyError:
        return None

    if (
        account.pw_uid == 0
        or account.pw_uid == account_uid(INSTALLATION_ACCOUNT)
        or Path(account.pw_shell).name != "nologin"
        or account.pw_dir != "/nonexistent"
    ):
        raise TrustError("Invalid application payload identity.")

    return account.pw_uid


def assert_application_caller():
    """Administrative identities must never execute applications."""

    prohibited = {
        0,
        account_uid(INSTALLATION_ACCOUNT),
        account_uid(PAYLOAD_ACCOUNT)
    }

    if os.geteuid() in prohibited:
        raise TrustError(
            "Installation and administration identities "
            "cannot execute applications."
        )


def is_native_content(relative):
    """Only native runtime and resource files support delegated ownership."""

    parts = Path(relative).parts

    return (
        len(parts) >= 6
        and parts[0] == "NordOS"
        and parts[1] == "Applications"
        and parts[2].endswith(".app")
        and parts[3] == "Contents"
        and parts[4] in ("Runtime", "Resources")
    )


def payload_file_allowed(relative, info, owner):
    """Validate delegated payload ownership and permissions."""

    return (
        owner is not None
        and owner != 0
        and info.st_uid == owner
        and stat.S_ISREG(info.st_mode)
        and not info.st_mode & 0o6222
        and info.st_nlink == 1
        and is_native_content(relative)
    )


def verify_protected_path(
    root, path, directory=False, *, system_uid=0
):
    """Verify protected metadata and published payload paths."""

    root = Path(root)
    path = Path(path)

    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise TrustError(
            "Path outside Application Space."
        ) from error

    if ".." in relative.parts:
        raise TrustError("Invalid Application Space path.")

    candidates = [root]
    current = root

    for component in relative.parts:
        current = current / component
        candidates.append(current)

    for index, candidate in enumerate(candidates):
        info = candidate.lstat()

        expect_directory = (
            index < len(candidates) - 1 or directory
        )

        correct_type = (
            stat.S_ISDIR(info.st_mode)
            if expect_directory
            else stat.S_ISREG(info.st_mode)
        )

        if not correct_type or info.st_mode & 0o022:
            raise TrustError(
                "Untrusted Application Space payload."
            )

        # Protected control-plane files and directories.
        if info.st_uid == system_uid:
            continue

        # Non-root ownership is permitted only for published
        # native content, never for registration metadata.
        if expect_directory or not payload_file_allowed(
            candidate.relative_to(root),
            info,
            payload_owner_uid()
        ):
            raise TrustError(
                "Unauthorized Application Space owner."
            )

        # Delegated payloads cannot carry file capabilities.
        try:
            os.getxattr(
                candidate,
                "security.capability",
                follow_symlinks=False
            )
        except OSError as error:
            if error.errno not in (
                errno.ENODATA,
                errno.ENOTSUP
            ):
                raise
        else:
            raise TrustError(
                "Published payload contains file capabilities."
            )
