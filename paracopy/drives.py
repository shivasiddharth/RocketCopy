"""Work out what kind of drive a folder is on, to pick a thread count and to
give a rough time estimate before copying.

Uses the same Windows storage queries as Task Manager / Get-PhysicalDisk
(IOCTL_STORAGE_QUERY_PROPERTY), which work without administrator rights.
"""
from __future__ import annotations

import os
import shutil
import struct
import sys
from dataclasses import dataclass
from typing import Optional

# Kinds, from slowest per-file to fastest.
HDD, USB, NETWORK, SSD, NVME, UNKNOWN = "hdd", "usb", "network", "ssd", "nvme", "unknown"

KIND_LABELS = {
    HDD: "hard drive", USB: "USB / removable drive", NETWORK: "network drive",
    SSD: "SATA SSD", NVME: "NVMe SSD", UNKNOWN: "unknown drive",
}

# Threads per kind, from the benchmark in RESULTS.md: 8 threads was as fast as
# 32 to the USB drive; 16-32 helped a little between internal NVMe drives.
# Hard drives slow down with more threads because the heads have to seek.
# Network copies are limited by round trips, so more threads help most there.
THREADS = {HDD: 8, USB: 8, NETWORK: 32, SSD: 16, NVME: 16, UNKNOWN: 8}

# Rough costs used only for the estimate shown before a copy starts:
# seconds of overhead per file, and sustained bytes per second.
PER_FILE_S = {HDD: 0.006, USB: 0.0006, NETWORK: 0.004, SSD: 0.0004, NVME: 0.0003, UNKNOWN: 0.002}
THROUGHPUT = {HDD: 120e6, USB: 200e6, NETWORK: 100e6, SSD: 450e6, NVME: 1500e6, UNKNOWN: 100e6}

_SLOWEST_FIRST = (HDD, USB, NETWORK, UNKNOWN, SSD, NVME)

# STORAGE_BUS_TYPE values
_BUS_USB, _BUS_SD, _BUS_MMC, _BUS_NVME = 7, 12, 13, 17
_BUS_NAMES = {1: "SCSI", 2: "ATAPI", 3: "ATA", 7: "USB", 8: "RAID", 10: "SAS", 11: "SATA",
              12: "SD", 13: "MMC", 14: "virtual", 15: "virtual", 17: "NVMe"}


@dataclass
class DriveInfo:
    root: str                 # "D:\\" or "\\\\server\\share"
    kind: str
    model: str = ""
    bus: str = ""

    @property
    def label(self) -> str:
        name = f"{self.root.rstrip(chr(92))} {KIND_LABELS[self.kind]}"
        return f"{name} ({self.model})" if self.model else name


def _drive_root(path: str) -> str:
    path = os.path.abspath(path)
    drive, _ = os.path.splitdrive(path)
    return drive + "\\" if drive else path


def _query(handle, prop_id: int) -> Optional[bytes]:
    import ctypes
    from ctypes import wintypes
    IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
    query = struct.pack("<III", prop_id, 0, 0)  # PropertyId, PropertyStandardQuery, padding
    out = ctypes.create_string_buffer(1024)
    returned = wintypes.DWORD()
    ok = ctypes.windll.kernel32.DeviceIoControl(
        handle, IOCTL_STORAGE_QUERY_PROPERTY, query, len(query), out, len(out),
        ctypes.byref(returned), None)
    return out.raw[:returned.value] if ok else None


def _probe_local(letter: str) -> tuple[Optional[int], Optional[bool], str]:
    """(bus type, incurs seek penalty, model) for a drive letter, or Nones."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                    ctypes.c_void_p]
    INVALID = wintypes.HANDLE(-1).value
    # Access 0 = query only; needs no administrator rights.
    h = k32.CreateFileW(f"\\\\.\\{letter}:", 0, 3, None, 3, 0, None)
    if not h or h == INVALID:
        return None, None, ""
    try:
        bus = seek = None
        model = ""
        desc = _query(h, 0)  # StorageDeviceProperty -> STORAGE_DEVICE_DESCRIPTOR
        if desc and len(desc) >= 32:
            vendor_off, product_off = struct.unpack_from("<II", desc, 12)
            bus = struct.unpack_from("<I", desc, 28)[0]
            parts = []
            for off in (vendor_off, product_off):
                if 0 < off < len(desc):
                    parts.append(desc[off:desc.index(b"\0", off)].decode("ascii", "replace").strip())
            model = " ".join(p for p in parts if p)
        pen = _query(h, 7)  # StorageDeviceSeekPenaltyProperty
        if pen and len(pen) >= 9:
            seek = bool(pen[8])
        return bus, seek, model
    finally:
        k32.CloseHandle(h)


def classify(bus: Optional[int], seek_penalty: Optional[bool], removable: bool = False) -> str:
    if bus in (_BUS_USB, _BUS_SD, _BUS_MMC) or removable:
        return USB
    if seek_penalty:
        return HDD
    if bus == _BUS_NVME:
        return NVME
    if seek_penalty is False:
        return SSD
    return UNKNOWN


def drive_info(path: str) -> DriveInfo:
    root = _drive_root(path)
    if root.startswith("\\\\"):
        parts = root.split("\\")
        return DriveInfo("\\\\" + "\\".join(parts[2:4]), NETWORK)
    if sys.platform != "win32":
        return DriveInfo(root, UNKNOWN)
    try:
        import ctypes
        dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
        if dtype == 4:  # DRIVE_REMOTE (mapped network drive)
            return DriveInfo(root, NETWORK)
        bus, seek, model = _probe_local(root[0])
        return DriveInfo(root, classify(bus, seek, removable=(dtype == 2)), model,
                         _BUS_NAMES.get(bus or -1, ""))
    except (OSError, AttributeError, ValueError):
        return DriveInfo(root, UNKNOWN)


def slowest(*kinds: str) -> str:
    return min(kinds, key=_SLOWEST_FIRST.index)


def recommended_threads(source: str, dest: str) -> tuple[int, str]:
    """Thread count for this pair of folders, and a one-line explanation."""
    a, b = drive_info(source), drive_info(dest)
    kind = slowest(a.kind, b.kind)
    if a.root.lower() == b.root.lower():
        route = f"{a.label}, same drive"
    else:
        route = f"{a.label}  →  {b.label}"
    return THREADS[kind], route


def estimate_seconds(files: int, nbytes: int, source: str, dest: str) -> float:
    """A rough copy-time estimate, before anything has been measured."""
    kind = slowest(drive_info(source).kind, drive_info(dest).kind)
    return files * PER_FILE_S[kind] + nbytes / THROUGHPUT[kind]


def free_space(path: str) -> Optional[int]:
    """Free bytes on the drive holding path (or its nearest existing parent)."""
    p = os.path.abspath(path)
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None
