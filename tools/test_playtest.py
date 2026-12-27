#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Protocol and frame tests, without a game or Windows. Run python -B tools/test_playtest.py."""
from pathlib import Path
import struct
import unittest
import zlib

import playtest_mcp as server


def frame(depth):
    off = {8: 1078, 16: 66, 24: 54}[depth]
    size = off + 640 * 480 * (depth // 8)
    b = bytearray(size)
    struct.pack_into("<2sI4xIIiiHHI", b, 0, b"BM", size, off, 40, 640,
                     480 if depth == 24 else -480, 1, depth, int(depth == 16) * 3)
    if depth == 8:
        b[58:62] = bytes((7, 9, 123, 0))
        b[off] = 1
    elif depth == 24:
        b[off:off + 3] = bytes((0, 0, 255))
        b[-1920:-1917] = bytes((192, 0, 0))
    else:
        struct.pack_into("<IIIHHH", b, 54, 0xf800, 0x7e0, 31, 0xf800, 0x7e0, 31)
    return bytes(b)


def chunks(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    result = {}
    while pos < len(data):
        size, name = struct.unpack_from(">I4s", data, pos)
        body = data[pos+8:pos+8+size]
        assert zlib.crc32(name + body) == struct.unpack_from(">I", data, pos+8+size)[0]
        result[name] = body
        pos += size + 12
    assert pos == len(data) and b"IEND" in result
    return result


class Playtest(unittest.TestCase):
    def setUp(self):
        self.session = server.Session(None, None, Path("."))

    def ask(self, method, **params):
        return server.respond({"jsonrpc": "2.0", "id": "A", "method": method, "params": params}, self.session)

    def test_handshake(self):
        for v in server.VERSIONS:
            self.assertEqual(self.ask("initialize", protocolVersion=v)["result"]["protocolVersion"], v)
        self.assertEqual(self.ask("ping")["result"], {})
        self.assertEqual(self.ask("tools/list")["result"]["tools"], self.session.tools())
        self.assertEqual(self.ask("unknown")["error"]["code"], -32601)

    def test_no_ambient_game_control(self):
        msg = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "playtest_start"}}
        self.assertIsNone(server.respond(msg, self.session))
        for op, args in [("start", {"path": "other.exe"}), ("frame", {}), ("stop", {"pid": 1})]:
            reply = self.ask("tools/call", name="playtest_" + op, arguments=args)
            self.assertTrue(reply["result"]["isError"])
        self.assertIsNone(self.session.child)

    def test_validate_before_sending(self):
        class Host:
            def alive(self):
                return True

            def send(self, _):
                raise AssertionError("partial input")
        self.session.child = Host()
        for bad in ({"type": "hover", "x": -1, "y": 479}, {"type": "click", "x": 640, "y": 0},
                    {"type": "right", "x": 0, "y": 480}, {"type": "double", "x": 3},
                    {"type": "key", "vk": True}, {"type": "focus", "vk": 7}, {"type": "release", "vk": 256},
                    {"type": "wait"}, {"type": "wait", "wait_ms": 10001}, {"type": "read", "path": "file"}):
            with self.assertRaises(ValueError):
                self.session.call("playtest_step", {"actions": [{"type": "key", "vk": 27}, bad]})
        with self.assertRaises(ValueError):
            self.session.call("playtest_step", {"actions": [{"type": "wait", "wait_ms": 10000}] * 4})

    def test_inputs(self):
        batch = [{"type": "hold", "vk": 16}, {"type": "click", "x": 639, "y": 0, "wait_ms": 50},
                 {"type": "release", "vk": 16}, {"type": "hover", "x": 0, "y": 479}]
        server.validate({"actions": batch}, server.SCHEMAS["playtest_step"])
        self.assertEqual(server.commands(batch), [("hold 16", 200), ("click 639 0", 50),
                                                 ("release 16", 200), ("hover 0 479", 200)])

    def test_drag(self):
        action = {"type": "drag", "x": 636, "y": 477, "end_x": 0, "end_y": 2}
        server.validate(action, server.ACTION)
        for game in ("ci", "ss"):
            self.assertEqual(server.commands([action], game), [("drag 636 477 0 2", 200)])
            waits = [{"type": "wait", "wait_ms": 10000}] * 2
            self.assertEqual(len(server.commands(waits + [dict(action, wait_ms=9630)], game)), 3)
            with self.assertRaises(ValueError):
                server.commands(waits + [dict(action, wait_ms=9631)], game)
        for game in ("mu", "hl"):
            with self.assertRaises(ValueError):
                server.commands([action], game)
        for invalid in (dict(action, end_x=-1), dict(action, end_x=640),
                        dict(action, end_y=480), dict(action, x=True)):
            with self.assertRaises(ValueError):
                server.validate(invalid, server.ACTION)
        with self.assertRaises(ValueError):
            server.commands([{"type": "drag", "x": 1, "y": 20}])
        with self.assertRaises(ValueError):
            server.commands([dict(action, type="click")])

    def test_indexed(self):
        data = chunks(server.png(frame(8)))
        self.assertEqual(data[b"PLTE"][3:6], bytes((123, 9, 7)))
        pixels = zlib.decompress(data[b"IDAT"])
        self.assertEqual(len(pixels), 641 * 480)
        self.assertEqual(pixels[:3], bytes((0, 1, 0)))

    def test_rgb565(self):
        data = chunks(server.png(frame(16)))
        pixels = zlib.decompress(data[b"IDAT"])
        self.assertEqual(len(pixels), 1921 * 480)
        self.assertEqual(pixels[:10], b"\0\xff\0\0\0\xff\0\0\0\xff")

    def test_sdl(self):
        data = chunks(server.png(frame(24)))
        pixels = zlib.decompress(data[b"IDAT"])
        self.assertEqual(len(pixels), 1921 * 480)
        self.assertEqual(pixels[:4], bytes((0, 0, 0, 192)))
        self.assertEqual(pixels[-1921:-1917], bytes((0, 255, 0, 0)))

    def test_title_configuration(self):
        game, work = Path("Example"), Path("Tests")
        for exe, kind in (("cihost", "ci"), ("sshost", "ss"), ("MUHost", "mu"), ("chaosbumps", "hl")):
            s = server.Session(Path(exe + ".exe"), game, work)
            self.assertEqual(s.kind, kind)
            self.assertIn(work, s.launch_args())
            self.assertIn(work / "frame.bmp", s.launch_args())
            step = next(t for t in s.tools() if t["name"] == "playtest_step")
            item = step["inputSchema"]["properties"]["actions"]["items"]
            allowed = item["properties"]["type"]["enum"]
            self.assertEqual("right" in allowed, kind != "hl")
            self.assertEqual("move" in allowed, kind == "mu")
            self.assertEqual("dx" in item["properties"], kind == "mu")
            self.assertEqual("drag" in allowed, kind in ("ci", "ss"))
            self.assertEqual("end_y" in item["properties"], kind in ("ci", "ss"))
        hl = Path("chaosbumps.exe")
        scene = server.Session(hl, game, work, "bb310.gsf")
        self.assertEqual(scene.launch_args()[2:], ["bb310.gsf", "--windowed", "--saves", work,
                                                   "--playtest", work / "frame.bmp"])
        for value in ("../x.gsf", "D:/file.gsf", "--test.gsf", "demo.gvd", ""):
            with self.assertRaises(ValueError):
                server.Session(hl, game, work, value)
        with self.assertRaises(ValueError):
            server.Session(Path("cihost.exe"), game, work, "bb310.gsf")

    def test_mutant(self):
        press = {"type": "press", "vk": 38, "duration_ms": 1200}
        turn = {"type": "move", "dx": -70, "dy": 10}
        self.assertEqual(server.commands([press, turn], "mu"), [("press 38 1200", 200), ("move -70 10", 200)])
        for item in (dict(press, duration_ms=2001), dict(turn, dx=-321), dict(turn, dy=241)):
            with self.assertRaises(ValueError):
                server.validate(item, server.ACTION)
        for other in ("ci", "ss", "hl"):
            for item in (press, turn):
                with self.assertRaises(ValueError):
                    server.commands([item], other)
        with self.assertRaises(ValueError):
            server.commands([press] * 24, "mu")

    def test_horrorland(self):
        for action in ({"type": "double", "x": 1, "y": 1}, {"type": "focus"},
                       {"type": "hold", "vk": 17}, {"type": "key", "vk": 255}):
            with self.assertRaises(ValueError):
                server.commands([{"type": "key", "vk": 27}, action], "hl")
        self.assertEqual(server.commands([{"type": "hold", "vk": 37}, {"type": "release", "vk": 37}],
                                         "hl"), [("hold 37", 200), ("release 37", 200)])

    def test_bad_frame(self):
        b = frame(16)
        for broken in (b"", b[:36], b[:-1], b[:54] + bytes(12) + b[66:]):
            with self.assertRaises(ValueError):
                server.png(broken)


if __name__ == "__main__":
    unittest.main()
