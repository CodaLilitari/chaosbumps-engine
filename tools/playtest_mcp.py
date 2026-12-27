#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""An opt-in stdio MCP server for playing a local test build. See doc/playtest.md."""
import argparse
import base64
import copy
import json
import os
import re
from pathlib import Path
import struct
import sys
import tempfile
import time
import zlib

from playtest_win import Child

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
POINTER = ("click", "double", "right", "hover")
KEYS = ("key", "hold", "release")
OTHER = ("wait", "focus", "blur")
HL_HELD = (16, 27, 32, 35, 37, 38, 39, 40, 65, 68, 83, 87)
HL_KEYS = (8, 13, 27, 32, 35, 37, 38, 39, 40, *range(48, 58), *range(65, 91))
TITLES = {"ci": "Chaos Island", "mu": "Attack of the Mutant",
          "hl": "Escape from HorrorLand", "ss": "Small Soldiers"}


def integer(lo, hi):
    return {"type": "integer", "minimum": lo, "maximum": hi}


def obj(props, *mandatory):
    return {"type": "object", "properties": props, "required": list(mandatory),
            "additionalProperties": False}


def tool(name, text, props=None, *mandatory):
    return {"name": name, "description": text, "inputSchema": obj(props or {}, *mandatory)}


ACTION = obj({"type": {"type": "string", "enum": POINTER + KEYS + OTHER + ("press", "move", "drag")},
              "x": integer(0, 639), "y": integer(0, 479), "vk": integer(1, 255),
              "end_x": integer(0, 639), "end_y": integer(0, 479),
              "dx": integer(-320, 320), "dy": integer(-240, 240), "duration_ms": integer(1, 2000),
              "wait_ms": integer(0, 10000)}, "type")
TOOLS = [
    tool("playtest_start", "Start the configured local game on a private Windows desktop. "
         "Test saves and settings are separate. Time runs between calls."),
    tool("playtest_frame", "Return just the game surface as a 640 x 480 PNG."),
    tool("playtest_step", "Send game inputs in order, then return a frame. Pointer actions take x,y "
         "from the top left. key taps a Windows vk (27 is Escape). hold/release set the game's "
         "polled vk state until changed or stopped. wait_ms follows each "
         "action, default 200. A wait requires wait_ms. In Chaos Island and Small Soldiers use "
         "drag (x, y, end_x, end_y) to select a group. Mutant also accepts press (vk, duration_ms "
         "for walking) and move (raw dx, dy). HorrorLand accepts click, hover, key, hold, release "
         "and wait. At most 30 seconds of waits, presses and drags (370 ms each) per batch.",
         {"actions": {"type": "array", "items": ACTION, "minItems": 1, "maxItems": 32}}, "actions"),
    tool("playtest_stop", "Close this test host. Start again to reuse the test saves in this session."),
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}


def validate(v, spec):
    kind = spec["type"]
    if kind == "object":
        ok = (isinstance(v, dict) and set(spec["required"]) <= v.keys() <= spec["properties"].keys())
        if ok:
            for key, value in v.items():
                validate(value, spec["properties"][key])
    elif kind == "integer":
        ok = type(v) is int and spec["minimum"] <= v <= spec["maximum"]
    elif kind == "array":
        ok = isinstance(v, list) and spec["minItems"] <= len(v) <= spec["maxItems"]
        if ok:
            for item in v:
                validate(item, spec["items"])
    else:
        ok = isinstance(v, str) and v in spec["enum"]
    if not ok:
        raise ValueError("Invalid playtest arguments. Check tools/list for accepted values.")


def commands(actions, game="ci"):
    """Validate a whole batch before it can touch the game."""
    batch = []
    total = 0
    for item in actions:
        op = item["type"]
        if op in ("press", "move") and game != "mu":
            raise ValueError("Only Mutant uses press and move.")
        if op == "drag" and game not in ("ci", "ss"):
            raise ValueError("Only Chaos Island and Small Soldiers support drag.")
        if game == "hl" and op in ("right", "double", "blur", "focus"):
            raise ValueError("Use click, hover, key, hold, release or wait in HorrorLand.")
        need = ({"x", "y"} if op in POINTER else {"vk"} if op in KEYS else
                {"x", "y", "end_x", "end_y"} if op == "drag" else
                {"dx", "dy"} if op == "move" else {"vk", "duration_ms"} if op == "press" else set())
        if item.keys() - {"type", "wait_ms"} != need or (op == "wait" and "wait_ms" not in item):
            raise ValueError("Wrong fields for " + op + ". Check playtest_step for the required fields.")
        if game == "hl" and op in KEYS and item["vk"] not in (HL_KEYS if op == "key" else HL_HELD):
            raise ValueError("HorrorLand polls arrows, WASD, Shift, Space, Escape and End. "
                             "Tap arrows, letters, digits, Backspace, Enter, Space, Escape or End.")
        line = op
        if op in POINTER:
            line += " {x} {y}".format(**item)
        elif op == "drag":
            line += " {x} {y} {end_x} {end_y}".format(**item)
            total += 370  # playtest_drag waits 60 + 70 + 8 * 30 ms in the host.
        elif op in KEYS:
            line += " {vk}".format(**item)
        elif op == "press":
            line += " {vk} {duration_ms}".format(**item)
            total += item["duration_ms"]
        elif op == "move":
            line += " {dx} {dy}".format(**item)
        delay = item.get("wait_ms", 200)
        total += delay
        batch.append((line, delay))
    if total > 30000:
        raise ValueError("Split batches longer than 30 seconds.")
    return batch


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(bmp):
    """Accept only the three game framebuffer layouts, including SDL_SaveBMP BGR24."""
    if len(bmp) < 66 or bmp[:2] != b"BM":
        raise ValueError("Missing BMP header.")
    off, hdr, w, h, planes, bpp, method = struct.unpack_from("<IIiiHHI", bmp, 10)
    if ((hdr, w, planes) != (40, 640, 1) or
            (off, bpp, method, h) not in ((1078, 8, 0, -480), (66, 16, 3, -480), (54, 24, 0, 480)) or
            len(bmp) != off + 480 * 640 * (bpp // 8)):
        raise ValueError("Unexpected host frame format.")
    data = bytearray()
    if bpp == 8:
        mode = 3
        palette = chunk(b"PLTE", b"".join(bmp[i+2:i-1:-1] for i in range(54, off, 4)))
        for i in range(off, len(bmp), 640):
            data.append(0)
            data.extend(bmp[i:i+640])
    elif bpp == 24:
        mode, palette = 2, b""
        for i in range(len(bmp) - 1920, off - 1, -1920):
            row = bytearray(bmp[i:i+1920])
            row[0::3], row[2::3] = row[2::3], row[0::3]
            data.append(0)
            data.extend(row)
    else:
        if struct.unpack_from("<III", bmp, 54) != (0xf800, 0x07e0, 0x001f):
            raise ValueError("Expected RGB565 masks.")
        mode, palette = 2, b""
        for i in range(off, len(bmp), 1280):
            data.append(0)
            for p in struct.unpack_from("<640H", bmp, i):
                data.extend(((p >> 11) * 255 // 31, ((p >> 5) & 63) * 255 // 63, (p & 31) * 255 // 31))
    ihdr = struct.pack(">IIBBBBB", 640, 480, 8, mode, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + palette +
            chunk(b"IDAT", zlib.compress(data, 3)) + chunk(b"IEND", b""))


def text(message):
    return {"type": "text", "text": message}


class Session:
    def __init__(self, host, game, work, scene=None):
        self.host, self.game, self.work = host, game, work
        self.kind = {"chaosbumps": "hl", "horrorland": "hl", "muhost": "mu",
                     "sshost": "ss"}.get(host.stem.lower() if host else "", "ci")
        if scene is not None and (self.kind != "hl" or not re.fullmatch(r"[-A-Za-z0-9_ ]{1,60}\.gsf", scene, re.I)
                      or scene.startswith("-")):
            raise ValueError("--scene needs HorrorLand and the name of a GSF in the game archives.")
        self.scene = scene
        self.title = TITLES[self.kind]
        self.shot = work / "frame.bmp"
        self.child = None

    def tools(self):
        actions = POINTER + KEYS + OTHER
        if self.kind == "hl":
            actions = ("click", "hover", *KEYS, "wait")
        elif self.kind == "mu":
            actions += ("move", "press")
        else:
            actions += ("drag",)
        tools = copy.deepcopy(TOOLS)
        for tool in tools:
            if tool["name"] == "playtest_start":
                tool["description"] = self.title + ". " + tool["description"]
            if tool["name"] == "playtest_step":
                item = tool["inputSchema"]["properties"]["actions"]["items"]
                item["properties"]["type"]["enum"] = actions
                if "drag" not in actions:
                    for field in ("end_x", "end_y"):
                        del item["properties"][field]
                if self.kind != "mu":
                    for field in ("dx", "dy", "duration_ms"):
                        del item["properties"][field]
        return tools

    def launch_args(self):
        if self.kind == "hl":
            data = self.game / "data" if (self.game / "data").is_dir() else self.game
            return [self.host, data, *([self.scene] if self.scene else []), "--windowed",
                    "--saves", self.work, "--playtest", self.shot]
        return [self.host, "--mute", "--settings", self.work, "--logs", self.work,
                "--playtest", self.shot, self.game]

    def stop(self):
        if self.child is not None:
            forced = self.child.close()
            self.child = None
            return "Test host terminated after the close timeout." if forced else "Test host closed."
        return "No test host is open."

    def call(self, name, args):
        if name not in SCHEMAS:
            raise ValueError("Unknown playtest tool.")
        validate(args, SCHEMAS[name])
        if name == "playtest_stop":
            return [text(self.stop())]
        if name == "playtest_start":
            if self.child and self.child.alive():
                raise RuntimeError("A game is already running. Use playtest_frame.")
            self.stop()
            self.child = Child(self.launch_args(), self.work)
            return [text(self.title + " ready. Use playtest_frame or playtest_step.")]
        batch = commands(args.get("actions", []), self.kind)
        if not self.child or not self.child.alive():
            raise RuntimeError("Use playtest_start to open the test game.")
        for line, ms in batch:
            if line != "wait":
                self.child.send(line)
            time.sleep(ms / 1000)
        self.shot.unlink(missing_ok=True)
        elapsed = self.child.send("frame")
        with self.shot.open("rb") as f:
            data = png(f.read(640 * 480 * 3 + 55))
        return [text(f"Elapsed {elapsed} ms. Actions sent: {len(batch)}."),
                {"type": "image", "mimeType": "image/png", "data": base64.b64encode(data).decode("ascii")}]


def respond(req, session):
    base = {"jsonrpc": "2.0", "id": req.get("id") if isinstance(req, dict) else None}

    def error(code, message):
        return dict(base, error={"code": code, "message": message})

    if (not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or
            not isinstance(req.get("method"), str) or type(base["id"]) not in (str, int, type(None))):
        return error(-32600, "Invalid request")
    if "id" not in req:
        return None  # Notifications never run a tool.
    method = req["method"]
    params = req.get("params", {})
    if not isinstance(params, dict):
        return error(-32602, "Expected an object")
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "chaosbumps-playtest", "version": "1.2.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": session.tools()}
    elif method == "tools/call":
        if not isinstance(params.get("name"), str):
            return error(-32602, "Missing tool name")
        try:
            result = {"content": session.call(params["name"], params.get("arguments", {}))}
        except (ValueError, RuntimeError, OSError) as e:
            result = {"content": [text(str(e))], "isError": True}
    else:
        return error(-32601, "Unknown method")
    return dict(base, result=result)


def serve(session):
    try:
        for line in sys.stdin.buffer:
            try:
                reply = respond(json.loads(line.decode("utf-8")), session)
            except (ValueError, RecursionError):
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            if reply is not None:
                print(json.dumps(reply, separators=(",", ":")), flush=True)
    finally:
        session.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True, help="trusted test host executable")
    parser.add_argument("--game", type=Path, required=True, help="local game root as used by the host")
    parser.add_argument("--keep", type=Path, help="create a fresh session directory here and keep test saves/logs")
    parser.add_argument("--scene", help="optional HorrorLand start scene, e.g. bb310.gsf")
    args = parser.parse_args()
    if os.name != "nt" or not args.host.is_file() or not args.game.is_dir():
        parser.error("Provide an existing Windows host and game directory on Windows.")
    host, game = args.host.resolve(), args.game.resolve()
    if args.scene is not None:
        try:
            Session(host, game, Path("."), args.scene)
        except ValueError as e:
            parser.error(str(e))
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=True)
        where = Path(tempfile.mkdtemp(dir=args.keep.resolve(), prefix="playtest-"))
        print(f"Test folder: {where}", file=sys.stderr)
        serve(Session(host, game, where, args.scene))
    else:
        with tempfile.TemporaryDirectory(prefix="playtest-") as tmp:
            serve(Session(host, game, Path(tmp), args.scene))


if __name__ == "__main__":
    main()
