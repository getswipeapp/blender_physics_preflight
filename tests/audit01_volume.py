# SPDX-License-Identifier: GPL-3.0-or-later
"""A fixed, hand-built blank exFAT VHD. Hosted Windows CI only.

No partition/format commands or existing disk selection. Attach our own image
read-only and for the lifetime of its handle. Match the image path, disk number,
partition layout, file system and fresh serial before using its volume GUID.
"""
import ctypes as C
import hashlib
import os
from pathlib import Path
import re
import secrets
import struct
import subprocess
import time
import uuid


SECTORS = 131072
OFFSET = 2048
PART_SIZE = SECTORS - OFFSET


def require(cond, why):
    if not cond:
        raise AssertionError(why)


def checksum(data, skip=()):
    total = 0
    for i, byte in enumerate(data):
        if i not in skip:
            total = (((total >> 1) | (total << 31)) + byte) & 0xffffffff
    return total


def image(path, serial):
    # Microsoft exFAT specification §§3, 4, 7. One FAT, 4 KiB clusters.
    # Root, allocation bitmap, then a full uncompressed uppercase table.
    mbr = bytearray(512)
    mbr[440:444] = secrets.token_bytes(4)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\xfe\xff\xff", 7,
                     b"\xfe\xff\xff", OFFSET, PART_SIZE)
    mbr[510:] = b"\x55\xaa"
    heap = 256
    clusters = (PART_SIZE - heap) // 8
    boot = bytearray(11 * 512)
    boot[:11] = b"\xeb\x76\x90EXFAT   "
    struct.pack_into("<QQIIIIIIHHBBBBB", boot, 64, OFFSET, PART_SIZE,
                     128, 128, heap, clusters, 2, serial, 0x100, 0, 9, 3, 1, 0x80, 0)
    for block in range(1, 10):
        boot[block*512-2:block*512] = b"\x55\xaa"
    boot.extend(struct.pack("<I", checksum(boot, (106, 107, 112))) * 128)
    up = bytearray()
    for c in range(65536):
        ch = chr(c).upper()
        u = ord(ch) if len(ch) == 1 else c
        up.extend(struct.pack("<H", u if u < 65536 else c))
    fat = [0xfffffff8, 0xffffffff, 0xffffffff, 0xffffffff]
    fat.extend(range(5, 36))
    fat.append(0xffffffff)
    root = bytearray(4096)
    root[0] = 0x81
    struct.pack_into("<IQ", root, 20, 3, (clusters + 7) // 8)
    root[32] = 0x82
    struct.pack_into("<I", root, 36, checksum(up))
    struct.pack_into("<IQ", root, 52, 4, len(up))
    bitmap = ((1 << 34) - 1).to_bytes(4096, "little")
    size = SECTORS * 512
    footer = bytearray(512)
    struct.pack_into(">8sIIQI4sI4sQQHBBII16s", footer, 0,
                     b"conectix", 2, 0x10000, 0xffffffffffffffff,
                     int(time.time()) - 946684800, b"fsci", 0x10000, b"Wi2k",
                     size, size, SECTORS // (4 * 17), 4, 17, 2, 0, uuid.uuid4().bytes)
    struct.pack_into(">I", footer, 64, ~sum(footer) & 0xffffffff)
    with path.open("xb") as f:
        f.write(mbr)
        f.seek(OFFSET * 512)
        f.write(boot * 2)
        f.seek((OFFSET + 128) * 512)
        f.write(struct.pack("<36I", *fat))
        f.seek((OFFSET + heap) * 512)
        f.write(root + bitmap + up)
        f.seek(size)
        f.write(footer)


# Read-only queries, scoped to the image that we just attached by handle.
_QUERY = r"""
$ErrorActionPreference = 'Stop'
$i = Get-DiskImage -ImagePath $env:FS_CI_VHD
if (!$i.Attached -or $i.ImagePath -ne $env:FS_CI_VHD) {throw 'unexpected image'}
$d = @($i | Get-Disk)
if ($d.Count -ne 1 -or $d[0].Number -ne [int]$env:FS_CI_DISK -or
    $d[0].IsBoot -or $d[0].IsSystem -or !$d[0].IsReadOnly -or
    $d[0].Size -ne 67108864) {throw 'unexpected virtual disk'}
$p = @($d[0] | Get-Partition)
if ($p.Count -ne 1 -or $p[0].Offset -ne 1048576 -or
    $p[0].Size -ne 66060288 -or $p[0].DriveLetter -match '[A-Z]') {throw 'unexpected partition'}
$v = @($p[0] | Get-Volume)
if ($v.Count -ne 1 -or $v[0].FileSystem -ne 'exFAT') {throw 'expected exFAT'}
$v[0].Path
"""


def hosted_volume(protect, root):
    require(os.name == "nt" and os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and
            os.getenv("GITHUB_REPOSITORY") == "getswipeapp/blender_physics_preflight" and
            os.getenv("RUNNER_OS") == "Windows" and
            os.getenv("GITHUB_WORKFLOW") == "Windows Certification" and
            root.parent == Path(os.environ["RUNNER_TEMP"]).resolve() and
            not any(root.iterdir()), "not a disposable hosted Windows fixture")
    require(protect.check_fs_dir(str(root)) == "fixed:NTFS", "NTFS control failed")
    vhd = root / "only.vhd"
    mount = root / "mounted"
    mount.mkdir()
    target = str(mount) + "\\"
    ident = mount.stat().st_ino
    serial = secrets.randbelow(0xfffffffe) + 1
    image(vhd, serial)
    initial = vhd.stat()
    before = hashlib.sha256(vhd.read_bytes()).digest()
    dll = C.WinDLL("virtdisk", use_last_error=True)
    k = C.WinDLL("kernel32", use_last_error=True)
    storage = C.create_string_buffer(struct.pack("<I", 2) +
                                    uuid.UUID("EC984AEC-A0F9-47e9-901F-71415A66345B").bytes_le)
    handle = C.c_void_p()

    def ok(err):
        if err:
            raise C.WinError(err)

    # V1, VIRTUAL_DISK_ACCESS_ATTACH_RO | GET_INFO, no parents.
    opts = (C.c_uint32 * 8)(1, 1)
    ok(dll.OpenVirtualDisk(storage, str(vhd), 0x90000, 0, opts, C.byref(handle)))
    try:
        require(os.path.samestat(initial, vhd.stat()), "replaced image")
        # No drive letter, no persistent attachment, no write access.
        ok(dll.AttachVirtualDisk(handle, None, 3, 0, (C.c_uint32 * 4)(1), None))
        drive = C.create_unicode_buffer(1024)
        n = C.c_uint32(C.sizeof(drive))
        ok(dll.GetVirtualDiskPhysicalPath(handle, C.byref(n), drive))
        m = re.fullmatch(r"\\\\\.\\PhysicalDrive(\d+)", drive.value, re.I)
        require(m, "no image identity")
        volume = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", _QUERY],
                                env=dict(os.environ, FS_CI_VHD=str(vhd), FS_CI_DISK=m[1]),
                                capture_output=True, text=True, timeout=30)
        require(volume.returncode == 0, volume.stderr[-300:])
        guid = volume.stdout.strip()
        require(re.fullmatch(r"\\\\\?\\Volume\{[\da-f-]{36}\}\\", guid, re.I),
                "no unique volume path")

        def check_volume(path):
            got = C.c_uint32()
            kind = C.create_unicode_buffer(64)
            require(k.GetVolumeInformationW(path, None, 0, C.byref(got), None,
                                            None, kind, 64) and got.value == serial and
                    kind.value.upper() == "EXFAT", "volume or serial mismatch")

        check_volume(guid)
        require(mount.stat().st_ino == ident and not any(mount.iterdir()) and
                mount.resolve() == mount, "fixture mount directory changed")
        if not k.SetVolumeMountPointW(target, guid):
            raise C.WinError(C.get_last_error())
        try:
            check_volume(target)
            found = protect.fs_kind(target)
            require(found.upper().endswith(":EXFAT"), found)
            for fn in (lambda: protect.check_fs_dir(target),
                       lambda: protect.check_fs(str(mount / "absent" / "cache")),
                       lambda: protect.check_fs_bound("manifest", final_path=target)):
                try:
                    fn()
                except protect.Refused:
                    continue
                raise AssertionError("accepted a mounted exFAT volume")
            print("AUDIT_VOLUME NTFS control passed, attached read-only exFAT "
                  "verified by GUID and serial, refused directory, absent cache and export", flush=True)
        finally:
            current = C.create_unicode_buffer(128)
            require(k.GetVolumeNameForVolumeMountPointW(target, current, 128) and
                    current.value.lower() == guid.lower(), "mount changed, no dismount")
            require(k.DeleteVolumeMountPointW(target), "could not remove fixture mount")
    finally:
        require(k.CloseHandle(handle), "could not release the image handle")
    require(mount.stat().st_ino == ident and not any(mount.iterdir()) and
            os.path.samestat(initial, vhd.stat()) and
            hashlib.sha256(vhd.read_bytes()).digest() == before, "image or mount changed")
    print("AUDIT_VOLUME mount gone, VHD unchanged, handle closed", flush=True)
