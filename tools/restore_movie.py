# SPDX-License-Identifier: GPL-2.0-or-later
"""Make optional silent movies from an imported Smacker file or a named CFS member."""
import argparse
import io
import os
import shutil
import struct
import sys
import tempfile
import zlib
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from local_media import directory, digest, local_dir, require

MAX_BYTES = 256 << 20
TAG = struct.Struct("<4s6Ii3I")
ATOM = struct.pack(">I4s", 8 + TAG.size, b"free")


@dataclass(frozen=True)
class Film:
    crc: int
    length: int
    width: int
    height: int
    flags: int
    frames: int
    ticks: int

    @property
    def clock(self):
        return Fraction(-self.ticks, 100000) if self.ticks < 0 else Fraction(self.ticks or 100, 1000)

    @property
    def display(self):
        return self.width, self.height * (2 if self.flags & 6 else 1)

    @property
    def filename(self):
        return f"{self.crc:08x}-{self.length}.mp4"

    def marker(self, size, checksum):
        return ATOM + TAG.pack(b"CBV1", self.crc, self.length, self.width, self.height, self.flags,
                               self.frames, self.ticks, *size, checksum)


def identify(blob):
    require(104 <= len(blob) <= MAX_BYTES and blob[:4] in (b"SMK2", b"SMK4"), "invalid SMK header")
    w, h, n, ticks, flags = struct.unpack_from("<IIIiI", blob, 4)
    require((w, h, flags) in ((640, 240, 2), (320, 240, 0), (640, 480, 0),
                             (640, 348, 0), (640, 172, 2)), "not a supported movie layout")
    require(1 <= n <= 12000 and (10 <= ticks <= 500 or -50000 <= ticks <= -1000),
            "unexpected frame count or timing")
    tree = struct.unpack_from("<I", blob, 52)[0]
    require(104 + 5*n + tree <= len(blob), "truncated frame index")
    end = 104 + 5*n + tree + sum(k & ~3 for k in struct.unpack_from(f"<{n}I", blob, 104))
    require(end <= len(blob), "truncated picture data")
    return Film(zlib.crc32(memoryview(blob)[:end]), end, w, h, flags, n, ticks)


def source(path, name):
    with path.open("rb") as f:
        if path.suffix.lower() == ".smk":
            require(name is None, "use --movie only for CFS archives")
            require(os.fstat(f.fileno()).st_size <= MAX_BYTES, "movie too large")
            return f.read()
        entries = list(directory(f, (b".smk",)))
        if name is None:
            for e in entries:
                print(f"{e.name:28} {e.size:10} bytes")
            return None
        matches = [e for e in entries if e.name == name.lower()]
        require(len(matches) == 1, "choose one exact, unambiguous movie name from the list")
        return matches[0].read(f, MAX_BYTES)


def pictures(container, film):
    stream = container.streams.video[0]
    require((stream.width, stream.height) == (film.width, film.height), "decoder dimensions disagree")
    stream.thread_count = 1
    for f in container.decode(stream):
        require((f.width, f.height) == (film.width, film.height), "frame changed size")
        yield f.to_ndarray(format="rgb24")


def encode(blob, film, dest, size, neural):
    import av
    from film_filter import Restore

    tick = film.clock
    restore = Restore(size, film.display[1] != film.height, neural)
    with av.open(io.BytesIO(blob[:film.length]), format="smk") as src, av.open(
            str(dest), mode="w", format="mp4") as out:
        stream = out.add_stream("libx264", rate=1/tick)
        stream.width, stream.height = size
        stream.time_base = stream.codec_context.time_base = tick
        stream.pix_fmt = "yuv420p"
        stream.codec_context.colorspace = 1  # BT.709
        stream.codec_context.max_b_frames = 0
        stream.codec_context.thread_count = 4
        stream.options = {"crf": "16", "preset": "fast", "g": "30"}
        sequence = pictures(src, film)
        prev, pic = None, next(sequence, None)
        for i in range(film.frames):
            require(pic is not None, "movie ended early")
            if i % 120 == 0:
                require(shutil.disk_usage(dest.parent).free >= (1 << 30), "less than 1 GiB free")
                print(f"{i}/{film.frames}", flush=True)
            after = next(sequence, None)
            data = restore(pic, prev, after)
            frame = av.VideoFrame.from_ndarray(data, format="rgb24").reformat(
                format="yuv420p", dst_colorspace="ITU709")
            frame.pts, frame.time_base = i, tick
            out.mux(stream.encode(frame))
            prev, pic = pic, after
        require(pic is None, "extra picture after the expected end")
        out.mux(stream.encode())


def crc(path, length):
    value = 0
    with path.open("rb") as f:
        while length:
            chunk = f.read(min(length, 1 << 20))
            require(chunk, "truncated movie")
            value = zlib.crc32(chunk, value)
            length -= len(chunk)
    return value


def verify(path, film, size):
    import av

    length = path.stat().st_size - len(ATOM) - TAG.size
    require(0 < length <= (1 << 30), "bad output size")
    with path.open("rb") as f:
        f.seek(length)
        require(f.read() == film.marker(size, crc(path, length)), "movie identity or checksum differs")
    with av.open(str(path), format="mp4") as inp:
        require(len(inp.streams) == len(inp.streams.video) == 1, "expected just the picture track")
        video = inp.streams.video[0]
        video.thread_count = 3
        require(video.codec_context.name == "h264" and (video.width, video.height) == size, "bad video")
        require(video.duration is not None and video.duration * video.time_base == film.frames * film.clock,
                "the duration changed")
        count = 0
        for p in inp.decode(video):
            require((p.width, p.height) == size and p.pts is not None and p.pts*p.time_base == count*film.clock,
                    f"incorrect dimensions or timestamp at {count}")
            count += 1
        require(count == film.frames, "frame count changed")


def convert(blob, film, dest, size, neural, replace=False):
    if dest.exists() and not replace:
        verify(dest, film, size)
        print(f"Verified the existing file. Pass --replace to render again. {dest}")
        return
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".partial", delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        encode(blob, film, temp, size, neural)
        length = temp.stat().st_size
        require(0 < length <= (1 << 30), "movie exceeds the playback limit")
        footer = film.marker(size, crc(temp, length))
        with temp.open("ab") as f:
            f.write(footer)
        verify(temp, film, size)
        if replace:
            os.replace(temp, dest)
        elif os.name == "nt":
            os.rename(temp, dest)   # Windows refuses to replace an existing file.
        else:
            # Both names are in the same local folder. Do not overwrite a movie
            # that appeared while encoding. The temporary name is removed below.
            os.link(temp, dest)
    finally:
        temp.unlink(missing_ok=True)
    print(f"Verified {film.frames} frames, {size[0]} x {size[1]}, {1/film.clock} fps")
    print(f"{dest}  SHA-256 {digest(dest)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--movie", help="exact member name in a CFS file")
    ap.add_argument("--out", type=Path, help="settings directory for this game")
    ap.add_argument("--method", choices=("clean", "general"), default="clean")
    ap.add_argument("--weights", type=Path, help="folder with the two original general x4v3 checkpoints")
    ap.add_argument("--width", type=int, choices=(1280, 1440, 1920))
    ap.add_argument("--replace", action="store_true", help="replace only the matching movie after verification")
    ap.add_argument("--check", action="store_true", help="verify a previously generated movie")
    args = ap.parse_args()
    blob = source(args.source, args.movie)
    if blob is None:
        require(args.out is None and not args.check, "select --movie before writing or checking a movie")
        return
    film = identify(blob)
    w, h = film.display
    width = args.width or (1280 if w == 320 else 1920 if h < 480 else 1440)
    size = (width, width*h//w)
    require(size[1]*w == width*h and size[1]%2 == 0,
            "choose --width 1280 or 1920 for this picture shape")
    print(f"{film.filename}  {film.frames} frames  {1/film.clock} fps  {w} x {h} display")
    if args.out is None:
        require(not args.check, "--check needs --out")
        return
    dest = args.out / "Movies" / film.filename
    if args.check:
        verify(dest, film, size)
        print("Passed source, frame, duration and timestamp checks.")
        return
    import cv2
    from film_filter import general_x4v3
    cv2.setNumThreads(3)
    folder = local_dir(local_dir(args.out) / "Movies")
    require(not dest.is_symlink(), "refusing a symlink")
    neural = None
    if args.method == "general" and (not dest.exists() or args.replace):
        require(args.weights, "specify the local --weights directory for --method general")
        neural = general_x4v3(args.weights)
    convert(blob, film, folder / film.filename, size, neural, args.replace)


if __name__ == "__main__":
    try:
        main()
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        sys.exit(str(exc))
