# SPDX-License-Identifier: GPL-2.0-or-later
"""File and timing checks with synthetic inputs only. python -B tools/test_restore_movie.py"""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest import TestCase, main, mock
from tempfile import TemporaryDirectory
import importlib.util
import struct
import zlib

import restore_movie as video


def synthetic():
    head = bytearray(104)
    struct.pack_into("<4sIIIiI", head, 0, b"SMK2", 640, 240, 3, -6666, 2)
    struct.pack_into("<I", head, 52, 4)
    return bytes(head) + struct.pack("<III", 4, 5, 6) + b"\x00"*3 + b"TREE" + b"FRM1FRM2FRM3"


class Files(TestCase):
    def test_header_and_clock(self):
        data = synthetic()
        f = video.identify(data+b"archive padding")
        self.assertEqual(video.identify(data), f)
        self.assertEqual(f.length, len(data))
        self.assertEqual(f.filename, f"{zlib.crc32(data):08x}-{len(data)}.mp4")
        self.assertEqual(f.display, (640, 480))
        self.assertEqual(f.clock, Fraction(3333, 50000))
        self.assertEqual(replace(f, ticks=67).clock, Fraction(67, 1000))
        self.assertEqual(replace(f, flags=0, width=320).display, (320, 240))

    def test_reject_truncation_and_unrelated_movies(self):
        data = synthetic()
        for broken in (data[:12], data[:104], data[:-1], b"RIFF"+data[4:]):
            with self.assertRaises(ValueError):
                video.identify(broken)
        for off, value in [(4, 256), (8, 0), (12, 0), (12, 0xffffffff), (16, 0),
                           (20, 1), (52, 0xffffffff), (108, 0x7fffffff)]:
            bad = bytearray(data)
            struct.pack_into("<I", bad, off, value)
            with self.assertRaises(ValueError):
                video.identify(bad)

    def test_marker(self):
        f = video.identify(synthetic())
        m = f.marker((1440, 1080), 42)
        self.assertEqual(len(m), 52)
        self.assertEqual(m[:12], b"\x00\x00\x00\x34freeCBV1")
        self.assertEqual(struct.unpack_from("<6Ii3I", m, 12),
                         (f.crc, f.length, 640, 240, 2, 3, -6666, 1440, 1080, 42))

    def test_failed_render_preserves_existing_file(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"target.mp4"
            p.write_bytes(b"previous")
            with mock.patch.object(video, "encode", side_effect=ValueError("interrupted")):
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    video.convert(synthetic(), video.identify(synthetic()), p, (1440, 1080), None, True)
            self.assertEqual(p.read_bytes(), b"previous")
            self.assertEqual(list(p.parent.iterdir()), [p])

    def test_synthetic_encoder(self):
        if not all(importlib.util.find_spec(m) for m in ("av", "numpy", "cv2")):
            self.skipTest("needs the offline conversion packages")
        import numpy as np
        from film_filter import Restore
        from contextlib import nullcontext
        import av

        rgb = np.zeros((240, 640, 3), dtype=np.uint8)
        rgb[10:40, 2:460, 1] = 200
        restore = Restore((1440, 1080), True)
        out = restore(rgb, None, None)
        self.assertEqual(out.shape, (1080, 1440, 3))
        self.assertTrue(np.array_equal(out, restore(rgb.copy(), rgb, 255-rgb)))
        film = video.identify(synthetic())
        real_open = av.open

        def open_test(src, *args, **kwargs):
            return nullcontext(None) if kwargs.get("format") == "smk" else real_open(src, *args, **kwargs)

        with TemporaryDirectory() as tmp:
            p = Path(tmp)/film.filename
            with mock.patch.object(av, "open", open_test), mock.patch.object(
                    video, "pictures", return_value=iter([rgb, rgb, 255-rgb])):
                video.convert(synthetic(), film, p, (1440, 1080), None)
            video.verify(p, film, (1440, 1080))
            with self.assertRaises(ValueError):
                video.verify(p, replace(film, crc=0), (1440, 1080))
            data = bytearray(p.read_bytes())
            data[25] ^= 1
            p.write_bytes(data)
            with self.assertRaises(ValueError):
                video.verify(p, film, (1440, 1080))


if __name__ == "__main__":
    main()
