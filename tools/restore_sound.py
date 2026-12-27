#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline, optional sound recipe for ChaosBumps. See doc/restoring-sound.md."""
import argparse
from collections import Counter
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import wave
import zipfile
import zlib

from local_media import digest, directory, local_dir, require, save, sha

MIX = 44100
MODEL = 48000
MAX_SECONDS = 20
RECIPE = "cb-sound-v2"
CHECKPOINTS = {
    'student_ldm.pth': 'f5c373b8748327d69b923c3f2de802a2f5b07f3ede01a1c528a4e5f92ce34ff3',
    'sr_vocoder.pth': '3c3f030afc1cbf5d6c555cb5b895fdf61806e1237da19318f3d6a846943c0af3',
    'vae.pth': '7dbbea1f52832625a899344bfa91d48e7fd9499db95cf0b8e6d1ee065c3f4e09',
}


@dataclass(frozen=True)
class Sound:
    label: str
    data: bytes
    rate: int
    bits: int
    ch: int

    @property
    def frames(self):
        return len(self.data) // (self.bits // 8 * self.ch)

    def length(self, rate):
        return (self.frames * rate + self.rate // 2) // self.rate

    @property
    def key(self):
        return f"{zlib.crc32(self.data):08x}-{len(self.data)}-{self.rate}-{self.bits}-{self.ch}"

    def encode(self, pcm):
        require(len(pcm) == self.length(MIX)*self.ch*2, "wrong output length")
        header = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 52+len(pcm), b"WAVEfmt ", 16, 1, self.ch,
                             MIX, MIX*self.ch*2, self.ch*2, 16, b"data", len(pcm))
        return header + pcm + struct.pack("<4sIII", b"cbid", 8, zlib.crc32(self.data), zlib.crc32(pcm))


def decode(label, data):
    """An AUD is a PCMWAVEFORMAT, byte length and PCM. AST adds two IDs per sound."""
    if label.endswith(".wav"):
        with wave.open(io.BytesIO(data)) as f:
            rate, bits, ch = f.getframerate(), f.getsampwidth()*8, f.getnchannels()
            pcm = f.readframes(f.getnframes())
            require(len(pcm) == f.getnframes() * ch * (bits//8), f"short WAV in {label}")
            yield Sound(label, pcm, rate, bits, ch)
        return
    bank = label.endswith(".ast")
    require(len(data) >= 4, f"short header in {label}")
    count, pos = (struct.unpack_from("<I", data)[0], 4) if bank else (1, 0)
    require(count <= 10000, f"bad count in {label}")
    for i in range(count):
        require(pos + (28 if bank else 20) <= len(data), f"short entry in {label}")
        item = label
        if bank:
            group, event = struct.unpack_from("<II", data, pos)
            item += f"#{i} ({group},{event})"
            pos += 8
        fmt, ch, rate, br, align, bits, size = struct.unpack_from("<HHIIHHI", data, pos)
        pos += 20
        require(fmt == 1 and bits in (8, 16) and ch in (1, 2) and align == ch * (bits // 8)
                and size % align == 0 and pos+size <= len(data), f"bad PCM entry in {item}")
        yield Sound(item, data[pos:pos+size], rate, bits, ch)
        pos += size
    require(pos == len(data), f"unexpected bytes at end of {label}")


def scene_sounds(label, data):
    import gsf

    def walk(nodes):
        for node in nodes:
            if node and node["type"] == 0x18 and node.get("data"):
                if node["wfx"][:3] == (1, 1, 22050) and node["wfx"][-1] == 8 and not node["f30"] & 1:
                    yield Sound(label + f"@{node['at']:x}", node["data"], 22050, 8, 1)
            if node and node.get("children"):
                yield from walk(node["children"])

    yield from walk(gsf.walk(data))


def sources(paths, banks):
    for path in paths:
        require(path.is_file(), f"no such file: {path}")
        name = path.name.lower()
        with path.open("rb") as f:
            if name.endswith(".cfs"):
                extensions = (b".ast", b".aud", b".wav", b".pcm")
                if any(b.endswith(".gsf") for b in banks):
                    extensions += (b".gsf",)
                for entry in directory(f, extensions):
                    if banks and entry.name not in banks:
                        continue
                    label = name + "/" + entry.name
                    if entry.name.endswith(".gsf"):
                        yield from scene_sounds(label, entry.read(f, 32 << 20))
                    elif entry.name.endswith(".pcm"):
                        if re.fullmatch(r"maze(beep|door|howl[1-4]|switch|win)\.pcm", entry.name):
                            yield Sound(label, entry.read(f, 4 << 20), 22050, 8, 1)
                    else:
                        yield from decode(label, entry.read(f, 32 << 20))
            elif name == "goose2.exe":
                # Attack of the Mutant keeps its one-shots as RIFF/WAVE resources.
                # Treat the local file as data and ignore unrelated RIFF markers.
                require(path.stat().st_size <= 16 << 20, "unexpected executable size")
                data = f.read()
                for m in re.finditer(rb"RIFF....WAVE", data, flags=re.S):
                    start = m.start()
                    size = 8 + struct.unpack_from("<I", data, start+4)[0]
                    label = f"wave-{start:08x}.wav"
                    if (not banks or label in banks) and size <= (4 << 20) and start+size <= len(data):
                        yield from decode(name+"/"+label, data[start:start+size])
            else:
                require(name.endswith((".ast", ".aud", ".wav")), f"unsupported input {path}")
                if not banks or name in banks:
                    require(path.stat().st_size <= 32 << 20, f"{name} exceeds size limit")
                    yield from decode(name, f.read())


def sounds(paths, banks, keys):
    seen = {}
    for clip in sources(paths, banks):
        if not (clip.ch in (1, 2) and clip.bits in (8, 16) and 8000 <= clip.rate <= MIX
                and 0 < clip.frames <= MAX_SECONDS*clip.rate):
            continue
        key = clip.key
        if keys and key.split("-")[0] not in keys:
            continue
        h = sha(clip.data)
        if key in seen:
            require(seen[key] == h, f"conflicting originals: {key}")
            continue
        seen[key] = h
        yield clip


def resample(x, rate, out, count):
    import numpy as np
    import soxr
    y = soxr.resample(x, rate, out, quality="VHQ")
    require(abs(len(y) - count) <= 1, "unexpected resampler length")
    if len(y) < count:
        y = np.concatenate((y, np.zeros_like(x[:1])))
    return y[:count]


def reference(clip):
    import numpy as np
    if clip.bits == 8:
        x = (np.frombuffer(clip.data, dtype="u1").astype(np.float64)-128) / 128
    else:
        x = np.frombuffer(clip.data, dtype="<i2") / 32768.
    if clip.ch == 2:
        x = x.reshape(-1, 2)
    y = resample(x, clip.rate, MIX, clip.length(MIX))
    return y * min(1., .985/max(1.e-12, np.max(np.abs(y))))


def load_model(root, weights, device):
    """Use an existing trusted FlashSR checkout and its three local weights."""
    from unittest.mock import patch
    import torch
    paths = []
    for name, expected in CHECKPOINTS.items():
        path = (weights / name).resolve(strict=True)
        require(digest(path) == expected, f"unexpected checkpoint {name}")
        paths.append(str(path))
    require(device == "cpu" or torch.cuda.is_available(), "CUDA is unavailable. Choose --device cpu.")
    if device == "cpu":
        torch.set_num_threads(min(2, torch.get_num_threads()))
    sys.path.insert(0, str(root.resolve(strict=True)))
    from FlashSR.FlashSR import FlashSR
    load = torch.load

    def local(path, **kw):
        require(str(path) in paths, "unexpected checkpoint request")
        return load(path, map_location="cpu", weights_only=True, mmap=zipfile.is_zipfile(path))

    with patch.object(torch, "load", local):
        engine = FlashSR(*paths).to(device).eval()

    def predict(window, seed):
        torch.manual_seed(seed)
        tensor = torch.from_numpy(window.astype("float32")[None]).to(device)
        with torch.inference_mode():
            audio = engine(tensor, num_steps=1, lowpass_input=False)
        return audio.cpu().numpy().reshape(-1).astype("float64")

    return predict


def estimate(x, seed, predict):
    """Give short clips equal context on both ends. Overlap long ones by half a second."""
    import numpy as np
    size, overlap = 245760, MODEL//2
    left = (size - len(x))//2 if len(x) <= size else overlap
    padded = np.pad(x, (left, max(left, size-len(x)-left)))
    y = np.zeros_like(padded)
    for i, start in enumerate(range(0, len(y), size-overlap)):
        n = min(size, len(y)-start)
        window = np.pad(padded[start:start+n], (0, size-n))
        prediction = predict(window, (seed+i) & 0x7fffffff)
        require(prediction.shape == window.shape and np.isfinite(prediction).all(), "invalid prediction")
        if i:
            ramp = np.linspace(0., 1., overlap)
            y[start:start+overlap] *= 1.-ramp
            prediction[:overlap] *= ramp
        y[start:start+n] += prediction[:n]
        if start+n == len(y):
            break
    return y[left:left+len(x)]


def restore(x, rate, seed, predict):
    """Keep the reference in full. Limit the prediction locally and taper the added band at the ends."""
    import numpy as np
    from scipy import ndimage, signal
    n = (len(x)*MODEL + MIX//2)//MIX
    low = signal.butter(8, rate*.44, fs=MIX, output="sos")
    base = resample(signal.sosfiltfilt(low, x), MIX, MODEL, n)
    peak = max(1.e-8, np.max(np.abs(base)))
    prediction = estimate(base*(.5/peak), seed, predict)*(2*peak)
    high = signal.butter(10, rate*.515, fs=MODEL, output="sos", btype="highpass")
    band = resample(signal.sosfiltfilt(high, prediction), MODEL, MIX, len(x))

    def envelope(a):
        return np.sqrt(np.maximum(0., ndimage.uniform_filter1d(a*a, MIX//50)))

    env = envelope(x)
    band *= np.minimum(1., .082 * env / (1.e-9 + envelope(band)))
    band *= np.clip(env / (1.e-9 + .025 * env.max()), 0, 1)
    ramp = np.linspace(0., 1., min(len(x)//2, MIX//200))
    band[:len(ramp)] *= ramp
    band[-len(ramp):] *= ramp[::-1]
    add = np.max(np.abs(x + band))
    if add > .989:
        # One gain for the added band, with no attenuation of the original.
        band *= (.989 - np.max(np.abs(x))) / (add - np.max(np.abs(x)))
    return x + band


def pcm(y):
    import numpy as np
    return np.rint(np.clip(y, -1., 32767/32768.) * 32768.).astype("<i2").tobytes()


def check(x, candidate, rate):
    """Measure after quantization. If one test fails, use the reference instead."""
    import numpy as np
    from scipy import signal
    require(len(x) == len(candidate) and np.isfinite(candidate).all(), "invalid audio")
    y = np.frombuffer(pcm(candidate), dtype="<i2") / 32768.
    x = np.frombuffer(pcm(x), dtype="<i2") / 32768.

    def db(a, b):
        return float(10*np.log10((np.dot(a, a)+1.e-20) / (np.dot(b, b)+1.e-20)))

    low = signal.butter(8, rate*.40, fs=MIX, output="sos")
    a, b = (signal.sosfilt(low, buf) for buf in (x, y))
    corr = float(np.dot(a, b)/(np.linalg.norm(a)*np.linalg.norm(b)+1.e-20))
    diff, gain, added = db(a-b, a), db(y, x), db(y-x, x)
    # Compare the largest 5 ms transient and the first significant onset.
    block = MIX//200
    def attacks(buf):
        blocks = np.pad(buf, (0, -len(buf) % block)).reshape(-1, block)
        energy = np.mean(blocks**2, axis=1)
        return float(np.max(energy)), int(np.argmax(energy >= .04*np.max(energy)))

    before, start = attacks(x)
    after, end = attacks(y)
    attack = float(10*np.log10((after+1.e-20)/(before+1.e-20)))
    ok = (corr >= .9999 and diff < -35 and -.35 <= gain <= .35 and -58 < added < -16
          and abs(attack) < .65 and abs(start-end) <= 1 and np.max(np.abs(y)) < .99)
    return bool(ok), dict(correlation=corr, low_change_db=diff, gain_db=gain, added_db=added,
                          attack_db=attack, onset_blocks=end-start)


def eligible(clip):
    if clip.ch != 1:
        return "stereo"
    if clip.rate > 24000:
        return "wideband"
    if clip.frames * 20 < clip.rate:
        return "short"
    return None


def render(clip, model, seed):
    import numpy as np
    x = reference(clip)
    why = eligible(clip)
    if not why and np.max(np.abs(x)) < .001:
        why = "quiet"
    stats = {}
    if model and not why:
        trial = restore(x, clip.rate, seed, model)
        ok, stats = check(x, trial, clip.rate)
        if ok:
            return clip.encode(pcm(trial)), "flashsr", stats
        why = "quality"
    return clip.encode(pcm(x)), "soxr-" + why if model else "soxr", stats


def reusable(path, log, pending, config, replace):
    # A crash can leave either the old WAV or the new one in place. Only adopt
    # the pending receipt when its digest matches the complete file on disk.
    for p in (path, log, pending):
        require(not p.is_symlink() and (not p.exists() or stat.S_ISREG(p.stat().st_mode)),
                f"expected a regular file at {p}")
    if not path.exists():
        return False
    current = digest(path)
    if pending.exists() and json.loads(pending.read_bytes()).get("sha256") == current:
        os.replace(pending, log)
    require(log.exists(), f"refusing to replace an unmanaged file {path}")
    old = json.loads(log.read_bytes())
    require(old["sha256"] == current, f"modified output {path}, move it aside first")
    require(old["config"]["source"] == config["source"], f"different source for {path}")
    if old["config"] == config:
        return True
    require(replace, "different recipe already present, use a new folder or --replace")
    return False


def run(args):
    banks = {s.lower() for s in args.bank}
    keys = {s.lower() for s in args.only}
    require(all(re.fullmatch("[0-9a-f]{8}", k) for k in keys), "--only needs eight hex digits")
    # First pass counts unique outputs and catches conflicting sources before any writes.
    def scan():
        return sounds(args.inputs, banks, keys)
    jobs = {clip.key: (clip.label, clip.length(MIX)*clip.ch*2 + 60, sha(clip.data)) for clip in scan()}
    missing = keys - {key[:8] for key in jobs}
    require(not missing, "no matching sound for " + ", ".join(sorted(missing)))
    require(jobs, "no matching short PCM sounds")
    size = sum(item[1] for item in jobs.values())
    print(f"{len(jobs)} unique sounds, {size:,} WAV bytes")
    if not args.method:
        for key, (name, n, _) in jobs.items():
            print(f"{key:35} {n:8}  {name}")
        return
    require(args.out is not None, "specify --out PATH to the game's settings directory")
    if args.method == "flashsr":
        require(args.flashsr and args.weights, "set --flashsr and --weights to trusted local directories")
    out = args.out.resolve()
    require(not any(out.is_relative_to(p.resolve().parent) or p.resolve().is_relative_to(out / "Sound") for p in args.inputs),
            "use a separate settings folder")
    require(size <= args.limit_mib * 1024**2, "over --limit-mib, select a smaller bank")
    dest = local_dir(local_dir(args.out) / "Sound")
    receipts = local_dir(dest / "recipes")
    counts = Counter()
    predictor = None

    def predict(x, seed):
        nonlocal predictor
        if predictor is None:
            predictor = load_model(args.flashsr, args.weights, args.device)
        return predictor(x, seed)

    for clip in scan():
        key = clip.key
        path, log = dest / (key+".wav"), receipts / (key+".json")
        seed = int(sha(clip.data)[:8], 16) & 0x7fffffff
        config = dict(recipe=RECIPE, method=args.method, source=sha(clip.data), seed=seed)
        require(key in jobs and config["source"] == jobs[key][2], "input changed between passes")
        pending = log.with_suffix(".pending")
        if reusable(path, log, pending, config, args.replace):
            counts["cached"] += 1
            continue
        require(shutil.disk_usage(dest).free > jobs[key][1] + (64 << 20), "low disk space, resume later")
        data, used, measurements = render(clip, predict if args.method == "flashsr" else None, seed)
        report = dict(config=config, key=key, label=clip.label, selected=used, measurements=measurements,
                      frames=clip.length(MIX), sha256=sha(data))
        save(pending, (json.dumps(report, indent=2) + "\n").encode())
        save(path, data)
        os.replace(pending, log)
        counts[used] += 1
        print(f"{key}  {used}  {clip.label}", flush=True)
    print(dict(counts))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, nargs="+", help="local CFS, AUD, AST, WAV, or Mutant goose2.exe")
    cli.add_argument("--bank", action="append", default=[], help="member name, e.g. generic.ast or entry.gsf (repeatable)")
    cli.add_argument("--only", action="append", default=[], help="eight-digit sound ID from the list (repeatable)")
    cli.add_argument("--out", type=Path, help="settings directory for this game")
    cli.add_argument("--method", choices=("soxr", "flashsr"), help="omit to list only")
    cli.add_argument("--limit-mib", type=int, default=256, help="maximum size of selected WAVs")
    cli.add_argument("--replace", action="store_true", help="change recipe on verified, managed outputs")
    cli.add_argument("--flashsr", type=Path, help="trusted local FlashSR_Inference checkout")
    cli.add_argument("--weights", type=Path, help="directory with the three local .pth files")
    cli.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    try:
        run(cli.parse_args())
    except (ValueError, ImportError, OSError, KeyError, wave.Error, EOFError) as e:
        cli.error(str(e))


if __name__ == "__main__":
    main()
