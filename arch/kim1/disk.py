#!/usr/bin/env python3
"""Disk images for GeckOS built with STORAGE=fdc: drive b: on the KIM-1
programmable memory card's floppy controller.

A disk is an ImageDisk (.imd) file, the format the card mounts: 80
cylinders, 2 heads, 32 sectors of 512 bytes (2.5 MB), MFM, sector IDs from
0 as the card wants them.  On it is a FAT32 volume filling the whole disk
(no partition table), one sector per cluster: far below the size FAT32
normally starts at, so other systems will not mount it, but GeckOS's FAT32
code (vendor/sdcard6502) does not mind.  Use this tool to get files on and
off.  Names are 8.3, stored in upper case (GeckOS lists them in lower case).

usage:
  disk.py create DISK.imd [FILE...]     a new disk with the files in its root
  disk.py ls DISK.imd [DIR]             list a directory
  disk.py get DISK.imd PATH [OUT]       copy a file off the disk
  disk.py put DISK.imd FILE... [-d DIR] copy files onto the disk (replacing)
  disk.py rm DISK.imd PATH...           delete files (or empty directories)
  disk.py mkdir DISK.imd PATH           make a directory
  disk.py toraw DISK.imd OUT.img        the sectors as a plain image
  disk.py fromraw IN.img DISK.imd       and back

put, rm and mkdir write the disk afresh with its files (dates are kept).
"""
import struct
import sys
import time
from pathlib import Path

CYLS, HEADS, SPT, SSIZE = 80, 2, 32, 512
SECTORS = CYLS * HEADS * SPT
RESERVED = 32
NFATS = 2
ROOT_CLUSTER = 2
EOC = 0x0FFFFFFF


# --- ImageDisk ------------------------------------------------------------

def imd_write(path, raw):
    raw = raw.ljust(SECTORS * SSIZE, b"\0")
    out = bytearray(b"IMD 1.18: GeckOS disk (" + time.strftime("%d/%m/%Y %H:%M:%S").encode()
                    + b")\r\n\x1a")
    pos = 0
    for c in range(CYLS):
        for h in range(HEADS):
            out += bytes([3, c, h, SPT, 2]) + bytes(range(SPT))   # MFM 500k
            for _ in range(SPT):
                out += b"\x01" + raw[pos:pos + SSIZE]
                pos += SSIZE
    Path(path).write_bytes(bytes(out))


def imd_read(path):
    data = Path(path).read_bytes()
    if not data.startswith(b"IMD "):
        raise SystemExit(f"{path}: not an ImageDisk file")
    pos = data.index(b"\x1a") + 1
    tracks = {}
    while pos < len(data):
        mode, cyl, head, nsec, size = data[pos:pos + 5]
        pos += 5
        ids = data[pos:pos + nsec]
        pos += nsec + (nsec if head & 0x80 else 0) + (nsec if head & 0x40 else 0)
        ssize = 128 << size
        secs = {}
        for sid in ids:
            kind = data[pos]
            if kind == 0:
                secs[sid] = bytes(ssize)
                pos += 1
            elif kind & 1:
                secs[sid] = data[pos + 1:pos + 1 + ssize]
                pos += 1 + ssize
            else:
                secs[sid] = bytes([data[pos + 1]]) * ssize
                pos += 2
        tracks[(cyl, head & 0x3F)] = secs
    raw = bytearray()
    for c in range(CYLS):
        for h in range(HEADS):
            t = tracks.get((c, h), {})
            for s in range(SPT):
                raw += t.get(s, bytes(SSIZE))
    return bytes(raw)


# --- FAT32 ----------------------------------------------------------------

def layout():
    # FAT size: enough entries for every cluster that fits after it
    fat_sectors = 1
    while True:
        clusters = SECTORS - RESERVED - NFATS * fat_sectors
        if (clusters + 2) * 4 <= fat_sectors * SSIZE:
            return fat_sectors, clusters
        fat_sectors += 1


FAT_SECTORS, CLUSTERS = layout()
DATA_START = RESERVED + NFATS * FAT_SECTORS


def short_name(name):
    name = name.upper()
    base, _, ext = name.partition(".")
    if not base or len(base) > 8 or len(ext) > 3 or "." in ext:
        raise SystemExit(f"{name}: not an 8.3 file name")
    return (base.ljust(8) + ext.ljust(3)).encode("ascii")


def long_name(raw11):
    base = raw11[:8].decode("latin-1").rstrip()
    ext = raw11[8:].decode("latin-1").rstrip()
    return base + ("." + ext if ext else "")


def fat_date(t=None):
    t = time.localtime(t)
    date = ((max(t.tm_year, 1980) - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday
    clock = (t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2)
    return date, clock


class Volume:
    """Reads the tree off a raw image: {name: bytes | dict} with dates."""

    def __init__(self, raw):
        self.raw = raw
        boot = raw[:SSIZE]
        if boot[510:512] != b"\x55\xaa" or boot[82:87] != b"FAT32":
            raise SystemExit("not a GeckOS disk (no FAT32 volume)")
        self.spc = boot[13]
        self.reserved = struct.unpack_from("<H", boot, 14)[0]
        self.nfats = boot[16]
        self.fatsz = struct.unpack_from("<I", boot, 36)[0]
        self.root = struct.unpack_from("<I", boot, 44)[0]
        self.data = self.reserved + self.nfats * self.fatsz
        fat = raw[self.reserved * SSIZE:(self.reserved + self.fatsz) * SSIZE]
        self.fat = struct.unpack(f"<{len(fat) // 4}I", fat)

    def chain(self, cluster):
        out = bytearray()
        seen = 0
        while 2 <= cluster < 0x0FFFFFF8 and seen < len(self.fat):
            sec = self.data + (cluster - 2) * self.spc
            out += self.raw[sec * SSIZE:(sec + self.spc) * SSIZE]
            cluster = self.fat[cluster] & 0x0FFFFFFF
            seen += 1
        return bytes(out)

    def tree(self, cluster=None):
        entries = {}
        data = self.chain(self.root if cluster is None else cluster)
        for i in range(0, len(data), 32):
            e = data[i:i + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5 or e[11] == 0x0F or e[11] & 0x08:
                continue
            name = long_name(e[:11])
            if name in (".", ".."):
                continue
            first = struct.unpack_from("<H", e, 20)[0] << 16 | struct.unpack_from("<H", e, 26)[0]
            date, clock = struct.unpack_from("<HH", e, 24)[0], struct.unpack_from("<H", e, 22)[0]
            if e[11] & 0x10:
                entries[name] = (self.tree(first), date, clock)
            else:
                size = struct.unpack_from("<I", e, 28)[0]
                entries[name] = (self.chain(first)[:size], date, clock)
        return entries


def build(tree):
    """A raw image of a new volume holding tree."""
    raw = bytearray(SECTORS * SSIZE)
    fat = [0] * (CLUSTERS + 2)
    fat[0], fat[1] = 0x0FFFFFF8, EOC
    nxt = [ROOT_CLUSTER]

    def alloc(nbytes):
        count = max(1, -(-nbytes // SSIZE))
        first = nxt[0]
        if first + count > CLUSTERS + 2:
            raise SystemExit("disk full")
        for i in range(count):
            fat[first + i] = first + i + 1 if i < count - 1 else EOC
        nxt[0] += count
        return first

    def put(cluster, data):
        sec = DATA_START + cluster - 2
        raw[sec * SSIZE:sec * SSIZE + len(data)] = data

    def entry(name, attr, first, size, date, clock):
        e = bytearray(32)
        e[0:11] = name
        e[11] = attr
        struct.pack_into("<HHHH", e, 14, clock, date, date, first >> 16)
        struct.pack_into("<HHHI", e, 22, clock, date, first & 0xFFFF, size)
        return bytes(e)

    def directory(items, here, parent):
        # a directory's clusters first, then what is in it
        now = fat_date()
        ents = []
        if parent is not None:
            ents.append(entry(b".          ", 0x10, here, 0, *now))
            ents.append(entry(b"..         ", 0x10, 0 if parent == ROOT_CLUSTER else parent, 0, *now))
        later = []
        for name, (content, date, clock) in sorted(items.items()):
            sname = short_name(name)
            if isinstance(content, dict):
                first = alloc((len(content) + 3) * 32)
                ents.append(entry(sname, 0x10, first, 0, date, clock))
                later.append((content, first))
            else:
                first = alloc(len(content))
                put(first, content)
                ents.append(entry(sname, 0x20, first, len(content), date, clock))
        blob = b"".join(ents)
        put(here, blob + bytes(32))         # (end marker)
        for content, first in later:
            directory(content, first, here)

    root = alloc((len(tree) + 1) * 32)
    directory(tree, root, None)

    boot = bytearray(SSIZE)
    boot[0:3] = b"\xeb\x58\x90"
    boot[3:11] = b"GECKOS  "
    struct.pack_into("<HBHBHHBH", boot, 11, SSIZE, 1, RESERVED, NFATS, 0, 0, 0xF0, 0)
    struct.pack_into("<HHII", boot, 24, SPT, HEADS, 0, SECTORS)
    struct.pack_into("<IHHIHH", boot, 36, FAT_SECTORS, 0, 0, ROOT_CLUSTER, 1, 6)
    boot[64], boot[66] = 0x00, 0x29
    struct.pack_into("<I", boot, 67, int(time.time()) & 0xFFFFFFFF)
    boot[71:82] = b"GECKOS     "
    boot[82:90] = b"FAT32   "
    boot[510:512] = b"\x55\xaa"
    raw[0:SSIZE] = boot
    raw[6 * SSIZE:7 * SSIZE] = boot                 # backup boot sector

    fsinfo = bytearray(SSIZE)
    struct.pack_into("<I", fsinfo, 0, 0x41615252)
    struct.pack_into("<III", fsinfo, 484, 0x61417272, CLUSTERS + 2 - nxt[0], nxt[0])
    struct.pack_into("<I", fsinfo, 508, 0xAA550000)
    raw[SSIZE:2 * SSIZE] = fsinfo

    fatb = struct.pack(f"<{len(fat)}I", *fat).ljust(FAT_SECTORS * SSIZE, b"\0")
    for i in range(NFATS):
        at = (RESERVED + i * FAT_SECTORS) * SSIZE
        raw[at:at + len(fatb)] = fatb
    return bytes(raw)


# --- commands -------------------------------------------------------------

def lookup(tree, path, make=False):
    """The directory dict holding path's last part, and that part."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if not parts:
        raise SystemExit("no file name")
    d = tree
    for p in parts[:-1]:
        key = find(d, p)
        if key is None:
            if not make:
                raise SystemExit(f"{path}: no such directory")
            key = p.upper()
            d[key] = ({}, *fat_date())
        if not isinstance(d[key][0], dict):
            raise SystemExit(f"{path}: {p} is a file")
        d = d[key][0]
    return d, parts[-1]


def find(d, name):
    for key in d:
        if key.upper() == name.upper():
            return key
    return None


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    cmd, disk = argv[0], argv[1]
    args = argv[2:]
    if cmd == "create":
        tree = {}
        for f in args:
            data = Path(f).read_bytes()
            tree[Path(f).name.upper()] = (data, *fat_date(Path(f).stat().st_mtime))
        imd_write(disk, build(tree))
        return
    if cmd == "fromraw":
        imd_write(args[0], Path(disk).read_bytes())
        return
    raw = imd_read(disk)
    if cmd == "toraw":
        Path(args[0]).write_bytes(raw)
        return
    tree = Volume(raw).tree()
    if cmd == "ls":
        d = tree
        if args:
            parent, last = lookup(tree, args[0])
            key = find(parent, last)
            if key is None or not isinstance(parent[key][0], dict):
                raise SystemExit(f"{args[0]}: no such directory")
            d = parent[key][0]
        for name, (content, date, clock) in sorted(d.items()):
            if isinstance(content, dict):
                print(f"{'<dir>':>9}  {name.lower()}/")
            else:
                print(f"{len(content):9d}  {name.lower()}")
        return
    if cmd == "get":
        parent, last = lookup(tree, args[0])
        key = find(parent, last)
        if key is None or isinstance(parent[key][0], dict):
            raise SystemExit(f"{args[0]}: no such file")
        out = Path(args[1]) if len(args) > 1 else Path(last.lower())
        out.write_bytes(parent[key][0])
        return
    if cmd == "put":
        where = ""
        if "-d" in args:
            i = args.index("-d")
            where = args[i + 1].rstrip("/") + "/"
            args = args[:i] + args[i + 2:]
        for f in args:
            parent, last = lookup(tree, where + Path(f).name, make=True)
            key = find(parent, last)
            if key is not None:
                del parent[key]
            parent[last.upper()] = (Path(f).read_bytes(), *fat_date(Path(f).stat().st_mtime))
    elif cmd == "rm":
        for p in args:
            parent, last = lookup(tree, p)
            key = find(parent, last)
            if key is None:
                raise SystemExit(f"{p}: not found")
            if isinstance(parent[key][0], dict) and parent[key][0]:
                raise SystemExit(f"{p}: directory not empty")
            del parent[key]
    elif cmd == "mkdir":
        parent, last = lookup(tree, args[0], make=True)
        if find(parent, last) is not None:
            raise SystemExit(f"{args[0]}: exists")
        parent[last.upper()] = ({}, *fat_date())
    else:
        raise SystemExit(__doc__)
    imd_write(disk, build(tree))


if __name__ == "__main__":
    main(sys.argv[1:])
