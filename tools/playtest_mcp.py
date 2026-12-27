#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""An opt-in stdio MCP server for playing a local test build. See doc/playtest.md."""
import argparse
import base64
import json
import os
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


def integer(lo, hi):
    return {"type": "integer", "minimum": lo, "maximum": hi}


def obj(props, *mandatory):
    return {"type": "object", "properties": props, "required": list(mandatory),
            "additionalProperties": False}


def tool(name, text, props=None, *mandatory):
    return {"name": name, "description": text, "inputSchema": obj(props or {}, *mandatory)}


ACTION = obj({"type": {"type": "string", "enum": POINTER + KEYS + OTHER},
              "x": integer(0, 639), "y": integer(0, 479), "vk": integer(1, 255),
              "wait_ms": integer(0, 10000)}, "type")
TOOLS = [
    tool("playtest_start", "Start the configured local game on a private Windows desktop. "
         "Test saves and settings are separate. Time runs between calls."),
    tool("playtest_frame", "Return just the game surface as a 640 x 480 PNG."),
    tool("playtest_step", "Send game inputs in order, then return a frame. Pointer actions take x,y "
         "from the top left. key taps a Windows vk (27 is Escape). hold/release set the game's "
         "polled vk state until changed or stopped. wait_ms follows each "
         "action, default 200. A wait requires wait_ms. At most 30 seconds of waits per batch.",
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


def commands(actions):
    """Validate a whole batch before it can touch the game."""
    batch = []
    total = 0
    for item in actions:
        op = item["type"]
        need = ({"x", "y"} if op in POINTER else {"vk"} if op in KEYS else set())
        if item.keys() - {"type", "wait_ms"} != need or (op == "wait" and "wait_ms" not in item):
            raise ValueError("Use x and y for pointer actions, vk for key, wait_ms for wait.")
        line = op
        if op in POINTER:
            line += " {x} {y}".format(**item)
        elif op in KEYS:
            line += " {vk}".format(**item)
        delay = item.get("wait_ms", 200)
        total += delay
        batch.append((line, delay))
    if total > 30000:
        raise ValueError("Split batches longer than 30 seconds.")
    return batch


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(bmp):
    """Decode only the host's top-down indexed or RGB565 --shot layout."""
    if len(bmp) < 66 or bmp[:2] != b"BM":
        raise ValueError("Missing BMP header.")
    off, hdr, w, h, planes, bpp, method = struct.unpack_from("<IIiiHHI", bmp, 10)
    if ((hdr, w, h, planes) != (40, 640, -480, 1) or
            (off, bpp, method) not in ((1078, 8, 0), (66, 16, 3)) or
            len(bmp) != off + 480 * 640 * (bpp // 8)):
        raise ValueError("Unexpected host frame format.")
    data = bytearray()
    if bpp == 8:
        mode = 3
        palette = chunk(b"PLTE", b"".join(bmp[i+2:i-1:-1] for i in range(54, off, 4)))
        for i in range(off, len(bmp), 640):
            data.append(0)
            data.extend(bmp[i:i+640])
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
    def __init__(self, host, game, work):
        self.host, self.game, self.work = host, game, work
        self.shot = work / "frame.bmp"
        self.child = None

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
            self.child = Child([self.host, "--mute", "--settings", self.work, "--logs", self.work,
                                "--playtest", self.shot, self.game], self.work)
            return [text("Test host ready. Use playtest_frame or playtest_step.")]
        batch = commands(args.get("actions", []))
        if not self.child or not self.child.alive():
            raise RuntimeError("Use playtest_start to open the test game.")
        for line, ms in batch:
            if line != "wait":
                self.child.send(line)
            time.sleep(ms / 1000)
        self.shot.unlink(missing_ok=True)
        elapsed = self.child.send("frame")
        with self.shot.open("rb") as f:
            data = png(f.read(640 * 480 * 2 + 67))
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
                  "serverInfo": {"name": "chaosbumps-playtest", "version": "1.0.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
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
    args = parser.parse_args()
    if os.name != "nt" or not args.host.is_file() or not args.game.is_dir():
        parser.error("Provide an existing Windows host and game directory on Windows.")
    host, game = args.host.resolve(), args.game.resolve()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=True)
        where = Path(tempfile.mkdtemp(dir=args.keep.resolve(), prefix="playtest-"))
        print(f"Test folder: {where}", file=sys.stderr)
        serve(Session(host, game, where))
    else:
        with tempfile.TemporaryDirectory(prefix="playtest-") as tmp:
            serve(Session(host, game, Path(tmp)))


if __name__ == "__main__":
    main()
