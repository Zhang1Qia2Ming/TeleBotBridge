"""Native bridge: Python ↔ C++ shared memory interface.

This package provides the Python-side components for communicating with
the high-performance C++ native process via POSIX shared memory.
"""

from .native_process import NativeProcessManager
from .shm_client import ShmClient, ShmClientError

__all__ = ["NativeProcessManager", "ShmClient", "ShmClientError"]
