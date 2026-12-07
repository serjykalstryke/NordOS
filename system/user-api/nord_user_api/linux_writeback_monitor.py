"""Trusted Linux document writeback monitoring."""

import ctypes
import logging
import os
import select
import struct
import threading

from .resource_grants import ResourcePermissionError


IN_CLOSE_WRITE = 0x00000008
IN_MOVED_TO = 0x00000080
IN_ONLYDIR = 0x01000000
IN_Q_OVERFLOW = 0x00004000
IN_DONT_FOLLOW = 0x02000000

EVENT = struct.Struct("iIII")

log = logging.getLogger(__name__)


class LinuxWritebackMonitor:
    """Observe writable file closures on broker-owned working copies."""

    def __init__(self, session, documents):
        self.session = session
        self.stopped = threading.Event()
        self.watches = {}
        self.fd = -1

        libc = ctypes.CDLL(None, use_errno=True)

        libc.inotify_init1.argtypes = [ctypes.c_int]
        libc.inotify_init1.restype = ctypes.c_int

        libc.inotify_add_watch.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        libc.inotify_add_watch.restype = ctypes.c_int

        self.fd = libc.inotify_init1(
            os.O_CLOEXEC | os.O_NONBLOCK
        )

        if self.fd < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))

        try:
            paths = session.writeback_watch_paths(documents)

            for identifier, path in paths.items():
                watch = libc.inotify_add_watch(
                    self.fd,
                    os.fsencode(path.parent),
                    IN_CLOSE_WRITE
                    | IN_MOVED_TO
                    | IN_ONLYDIR
                    | IN_DONT_FOLLOW,
                )

                if watch < 0:
                    error = ctypes.get_errno()
                    raise OSError(error, os.strerror(error))

                self.watches.setdefault(watch, {})[
                    os.fsencode(path.name)
                ] = identifier

            self.worker = threading.Thread(
                target=self.run,
                name="nord-document-writeback",
                daemon=True,
            )

            self.worker.start()

        except Exception:
            os.close(self.fd)
            self.fd = -1
            raise

    def run(self):
        while not self.stopped.is_set():
            try:
                readable, _, _ = select.select(
                    [self.fd], [], [], 0.2
                )

                if not readable:
                    continue

                events = os.read(self.fd, 65536)

            except BlockingIOError:
                continue

            except OSError:
                if not self.stopped.is_set():
                    log.exception("Document monitoring failed.")
                return

            offset = 0

            while offset + EVENT.size <= len(events):
                watch, mask, cookie, length = EVENT.unpack_from(
                    events, offset
                )

                name = events[
                    offset + EVENT.size:
                    offset + EVENT.size + length
                ].split(bytes(1), 1)[0]

                offset += EVENT.size + length

                if self.stopped.is_set():
                    return

                if mask & IN_Q_OVERFLOW:
                    log.warning(
                        "Writeback event queue overflowed; "
                        "remaining changes will be handled on close."
                    )
                    continue

                if not mask & (IN_CLOSE_WRITE | IN_MOVED_TO):
                    continue

                watched = self.watches.get(watch)

                if watched is None:
                    continue

                identifier = watched.get(name)

                if identifier is None:
                    continue

                try:
                    self.session.commit_changed_document(identifier)

                except (OSError, ResourcePermissionError):
                    # Do not bypass authorization or overwrite conflicts.
                    # Existing session teardown handles recovery.
                    log.warning(
                        "Automatic document synchronization deferred.",
                        exc_info=True,
                    )

    def close(self):
        self.stopped.set()
        self.worker.join()

        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
