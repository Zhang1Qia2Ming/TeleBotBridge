"""Python-side POSIX shared memory client for telelink native bridge.

This module mirrors the C++ shm::ShmManager functionality using Python's
standard library mmap. It provides read/write access to the shared memory
segment header defined in native/src/shm/protocol.h.

Protocol layout (128-byte header, little-endian):
    Offset 0:   magic[8]       = b'TELINK01'
    Offset 8:   version        = uint64 (1)
    Offset 16:  segment_size   = uint64
    Offset 24:  heartbeat_cpp  = uint64 (C++ writes)
    Offset 32:  heartbeat_py   = uint64 (Python writes, reserved)
    Offset 40:  flags          = uint32
        bit 0 (0x01): READY
        bit 1 (0x02): SHUTDOWN
        bit 2 (0x04): ERROR
    Offset 44:  reserved[84]
"""

from __future__ import annotations

import logging
import mmap
import os
import struct
from typing import Any

LOGGER = logging.getLogger(__name__)

# Must match native/src/shm/protocol.h
_HEADER_SIZE = 128
_MAGIC = b"TELINK01"
_VERSION = 1

# Flag bits (must match SegmentFlag in C++)
FLAG_READY = 0x00000001
FLAG_SHUTDOWN = 0x00000002
FLAG_ERROR = 0x00000004


class ShmClientError(Exception):
    """Shared memory client error."""


class ShmClient:
    """POSIX shared memory client.

    Opens a shared memory segment created by the C++ native process and
    provides typed read/write access to the protocol header.
    """

    def __init__(self, name: str) -> None:
        self._name = name if name.startswith("/") else "/" + name
        self._fd: int | None = None
        self._mm: mmap.mmap | None = None
        self._segment_size = 0

    def connect(self, *, validate: bool = True) -> None:
        """Open the shared memory segment.

        Raises:
            ShmClientError: If the segment does not exist or the header is invalid.
        """
        path = f"/dev/shm{self._name}"
        if not os.path.exists(path):
            raise ShmClientError(f"Shared memory segment not found: {path}")

        fd = os.open(path, os.O_RDWR)
        try:
            # Read header first to get segment_size
            header_bytes = os.read(fd, _HEADER_SIZE)
            if len(header_bytes) < _HEADER_SIZE:
                raise ShmClientError("Shared memory segment too small")

            magic = header_bytes[0:8]
            version = struct.unpack("<Q", header_bytes[8:16])[0]
            segment_size = struct.unpack("<Q", header_bytes[16:24])[0]

            if validate:
                if magic != _MAGIC:
                    raise ShmClientError(f"Invalid magic: {magic!r}")
                if version != _VERSION:
                    raise ShmClientError(f"Unsupported protocol version: {version}")
                if segment_size < _HEADER_SIZE:
                    raise ShmClientError(f"Invalid segment size: {segment_size}")

            # Map the full segment
            os.lseek(fd, 0, os.SEEK_SET)
            mm = mmap.mmap(fd, int(segment_size), access=mmap.ACCESS_WRITE)
        except Exception:
            os.close(fd)
            raise

        self._fd = fd
        self._mm = mm
        self._segment_size = int(segment_size)
        LOGGER.debug("ShmClient connected to %s (size=%d)", self._name, self._segment_size)

    def close(self) -> None:
        """Close the shared memory mapping."""
        if self._mm is not None:
            self._mm.close()
            self._mm = None
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        LOGGER.debug("ShmClient disconnected from %s", self._name)

    # -- Header field accessors --

    @property
    def magic(self) -> bytes:
        self._ensure_connected()
        return self._mm[0:8]  # type: ignore[index]

    @property
    def version(self) -> int:
        self._ensure_connected()
        return struct.unpack("<Q", self._mm[8:16])[0]  # type: ignore[index]

    @property
    def segment_size(self) -> int:
        self._ensure_connected()
        return struct.unpack("<Q", self._mm[16:24])[0]  # type: ignore[index]

    @property
    def heartbeat_cpp(self) -> int:
        """C++ heartbeat counter (read-only for Python)."""
        self._ensure_connected()
        return struct.unpack("<Q", self._mm[24:32])[0]  # type: ignore[index]

    @property
    def heartbeat_py(self) -> int:
        """Python heartbeat counter (reserved for future use)."""
        self._ensure_connected()
        return struct.unpack("<Q", self._mm[32:40])[0]  # type: ignore[index]

    @heartbeat_py.setter
    def heartbeat_py(self, value: int) -> None:
        self._ensure_connected()
        self._mm[32:40] = struct.pack("<Q", int(value))  # type: ignore[index]

    @property
    def flags(self) -> int:
        self._ensure_connected()
        return struct.unpack("<I", self._mm[40:44])[0]  # type: ignore[index]

    @flags.setter
    def flags(self, value: int) -> None:
        self._ensure_connected()
        self._mm[40:44] = struct.pack("<I", int(value) & 0xFFFFFFFF)  # type: ignore[index]

    # -- Convenience flag checks --

    @property
    def ready(self) -> bool:
        return (self.flags & FLAG_READY) != 0

    @property
    def shutdown(self) -> bool:
        return (self.flags & FLAG_SHUTDOWN) != 0

    @property
    def error(self) -> bool:
        return (self.flags & FLAG_ERROR) != 0

    # -- Control operations --

    def set_shutdown(self) -> None:
        """Set the SHUTDOWN flag to request C++ graceful exit."""
        self.flags = self.flags | FLAG_SHUTDOWN
        LOGGER.debug("SHUTDOWN flag set on %s", self._name)

    def clear_error(self) -> None:
        """Clear the ERROR flag."""
        self.flags = self.flags & ~FLAG_ERROR

    @staticmethod
    def unlink(name: str) -> None:
        """Remove a shared memory segment from the system.

        Safe to call even if the segment does not exist.
        """
        n = name if name.startswith("/") else "/" + name
        path = f"/dev/shm{n}"
        try:
            os.unlink(path)
            LOGGER.debug("Unlinked shared memory: %s", path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            LOGGER.warning("Failed to unlink shared memory %s: %s", path, exc)

    # -- Internal --

    def _ensure_connected(self) -> None:
        if self._mm is None:
            raise ShmClientError("ShmClient not connected")

    def __enter__(self) -> ShmClient:
        self.connect()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
