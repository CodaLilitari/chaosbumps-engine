#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tiny generated inputs only. The render tests use numpy, scipy and soxr, no model."""
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import wave

import local_media
import restore_sound as r


def aud(samples, rate=11025):
    return struct.pack("<HHIIHHI", 1, 1, rate, rate, 1, 8, len(samples)) + samples


def archive(name, data):
    name = name.encode() + b"\0"
    head = struct.pack("<4s4xI16x5s4x", b"FSH2", 1, b"Root\0")
    offset = len(head) + 12 + len(name)
    start = offset + 28 + len(name)
    record = struct.pack("<III", 8+len(name), 2, offset) + name
    member = struct.pack("<III12xI", 24+len(name), start, start+len(data), 2)
    return head + record + member + name + data


class RecipeTests(unittest.TestCase):
    def test_directory_and_duplicates(self):
        item = aud(b"\0\x80\xff", 22254)
        bank = struct.pack("<I", 2) + (struct.pack("<II", 1, 9) + item)*2
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "DISK.CFS"
            p.write_bytes(archive("Door.AST", bank))
            self.assertEqual(2, len(list(r.sources([p], {"door.ast"}))))
            clip, = r.sounds([p, p], set(), set())
            self.assertEqual("disk.cfs/door.ast#0 (1,9)", clip.label)
            self.assertEqual(22254, clip.rate)
            self.assertEqual([clip], list(r.sounds([p], set(), {clip.key[:8]})))
            self.assertEqual([], list(r.sounds([p], {"other.ast"}, set())))
            p.write_bytes(p.read_bytes()[:-1])
            with self.assertRaises(ValueError):
                list(r.sources([p], set()))

    def test_bad_headers(self):
        for name, buf in [("bad.aud", aud(b"A")[:-1]), ("bad.ast", bytes(3)),
                          ("bad.ast", struct.pack("<I", 50000)), ("bad.aud", bytes(22))]:
            with self.assertRaises(ValueError):
                list(r.decode(name, buf))
        with self.assertRaises(ValueError):
            list(local_media.directory(io.BytesIO(b"FSH2"), (b".wav",)))

    def test_duration_and_checksum(self):
        clip = r.Sound("1", b"123456789", 11025, 8, 1)
        self.assertEqual("cbf43926-9-11025-8-1", clip.key)
        buf = clip.encode(bytes(72))
        self.assertEqual(len(buf)-8, struct.unpack_from("<I", buf, 4)[0])
        self.assertEqual((b"cbid", 8, 0xcbf43926, r.zlib.crc32(bytes(72))),
                         struct.unpack_from("<4sIII", buf, len(buf)-16))
        with wave.open(io.BytesIO(buf)) as stream:
            self.assertEqual((1, 2, 44100, 36), stream.getparams()[:4])
        with self.assertRaises(ValueError):
            clip.encode(bytes(74))

    def test_embedded_wave(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Goose2.exe"
            data = r.Sound("1", b"123456789", 11025, 8, 1).encode(bytes(72))
            p.write_bytes(b"test bytes" + data + b"RIFF")
            clip, = r.sources([p], set())
            self.assertEqual((36, 44100, 16), (clip.frames, clip.rate, clip.bits))

    def test_restart_and_manual_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, log, pending = (root / x for x in ("test.wav", "log", "pending"))
            config = {"source": "x", "method": "soxr"}
            pending.write_text(json.dumps({"sha256": r.sha(b"check"), "config": config}))
            path.write_bytes(b"check")
            self.assertTrue(r.reusable(path, log, pending, config, False))
            self.assertTrue(log.is_file())
            self.assertFalse(pending.exists())
            changed = {**config, "method": "flashsr"}
            with self.assertRaises(ValueError):
                r.reusable(path, log, pending, changed, False)
            self.assertFalse(r.reusable(path, log, pending, changed, True))
            path.write_bytes(b"edit")
            with self.assertRaises(ValueError):
                r.reusable(path, log, pending, config, True)

    def test_model_windows(self):
        import numpy as np
        for n in (300, 245759, 245760, 245761, 480000, 771013):
            x = np.linspace(-.8, .8, n)
            y = r.estimate(x, 3, lambda buf, seed: buf.copy())
            np.testing.assert_allclose(y, x, atol=1.e-14)
        with self.assertRaises(ValueError):
            r.estimate(x, 3, lambda buf, seed: buf[:-1])

    def test_reference_and_fallback(self):
        import numpy as np
        def no_model(*args):
            self.fail("model ran for unsupported input")
        for clip in (r.Sound("quiet", b"\x80"*6000, 11025, 8, 1),
                     r.Sound("short", b"\0"*6, 11025, 8, 1),
                     r.Sound("stereo", b"\1\2\3\4"*701, 22254, 16, 2)):
            data, profile, _ = r.render(clip, no_model, 21)
            self.assertTrue(profile.startswith("soxr-"))
            self.assertEqual(data, r.render(clip, None, 21)[0])
        x = .6*np.sin(np.arange(4500)*.14)
        clip = r.Sound("test", r.pcm(x), 11025, 16, 1)
        data, profile, _ = r.render(clip, lambda buf, seed: np.zeros_like(buf), 321)
        self.assertEqual("soxr-quality", profile)
        self.assertEqual(data, r.render(clip, None, 0)[0])
        self.assertFalse(r.check(x, x[::-1], 11025)[0])
        self.assertFalse(r.check(x, x*1.2, 11025)[0])
        self.assertTrue(r.check(x, x+.01*np.sin(np.arange(len(x))*1.9), 11025)[0])


if __name__ == "__main__":
    unittest.main()
