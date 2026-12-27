# SPDX-License-Identifier: GPL-2.0-or-later
"""Read selected entries of a local FSH2 archive without unpacking it. See tools/fsh2.py."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import struct
import tempfile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unpack(fmt, f):
    size = struct.calcsize(fmt)
    buf = f.read(size)
    require(len(buf) == size, "short archive record")
    return struct.unpack(fmt, buf)


@dataclass(frozen=True)
class Entry:
    name: str
    start: int
    size: int

    def read(self, f, limit):
        require(self.size <= limit, f"{self.name} exceeds size limit")
        f.seek(self.start)
        buf = f.read(self.size)
        require(len(buf) == self.size, f"short read for {self.name}")
        return buf


def directory(f, extensions):
    f.seek(0, 2)
    size = f.tell()
    f.seek(0)
    magic, count = unpack("<4s4xI16x", f)
    require(magic == b"FSH2" and count <= min(100000, size // 13), "bad FSH2 directory")
    root = f.read(256)
    end = root.find(b"\0")
    require(end != -1, "missing FSH2 root")
    f.seek(28 + end + 5)
    entries = []
    for _ in range(count):
        length, kind, off = unpack("<III", f)
        require(9 <= length <= 264, "bad directory name length")
        name = f.read(length - 8)
        require(len(name) == length - 8 and name.find(b"\0") == len(name)-1, "bad directory name")
        if name[:-1].lower().endswith(extensions):
            entries.append((off, kind, name))
    floor = f.tell()
    for off, kind, name in sorted(entries):
        require(floor <= off <= size - 28 - len(name), "bad member offset")
        f.seek(off)
        length, start, stop, typ = unpack("<III12xI", f)
        require(typ == kind and f.read(len(name)) == name, "member header disagrees with directory")
        require(off + 28 + len(name) <= start <= stop <= size, "bad member bounds")
        yield Entry(name[:-1].decode("latin1").lower(), start, stop - start)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def local_dir(path):
    require(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(),
            f"expected a local directory at {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve(strict=True)


def save(path, data):
    """Put the entire output in place or leave the previous file intact."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
