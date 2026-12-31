"""The statfs(2) fields that os.statvfs() does not expose."""

from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path
from typing import NamedTuple

FUSE_SUPER_MAGIC = 0x65735546


class _StatFs(ctypes.Structure):
    _fields_ = [
        ("f_type", ctypes.c_long),
        ("f_bsize", ctypes.c_long),
        ("f_blocks", ctypes.c_ulong),
        ("f_bfree", ctypes.c_ulong),
        ("f_bavail", ctypes.c_ulong),
        ("f_files", ctypes.c_ulong),
        ("f_ffree", ctypes.c_ulong),
        ("f_fsid", ctypes.c_int * 2),
        ("f_namelen", ctypes.c_long),
        ("f_frsize", ctypes.c_long),
        ("f_flags", ctypes.c_long),
        # The generic layout has 4 spare fields. MIPS64 writes 8 bytes more.
        ("f_spare", ctypes.c_long * 8),
    ]


class Filesystem(NamedTuple):
    type: int
    flags: int


_statfs = ctypes.CDLL(None, use_errno=True).statfs
_statfs.argtypes = [ctypes.c_char_p, ctypes.POINTER(_StatFs)]
_statfs.restype = ctypes.c_int


def filesystem_of(path: Path) -> Filesystem:
    """Return the filesystem type and mount flags of path from one kernel lookup."""
    # 32-bit ABIs place f_flags elsewhere, so an answer there would be unproven.
    if ctypes.sizeof(ctypes.c_long) != 8:
        raise OSError(errno.ENOSYS, "statfs layout is unknown on this platform", str(path))
    result = _StatFs()
    if _statfs(os.fsencode(path), ctypes.byref(result)) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(path))
    return Filesystem(result.f_type, result.f_flags)
