# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline picture restoration. No network access, one short frame window at a time."""

import hashlib
import io

import cv2 as cv
import numpy as np

WEIGHTS = (
    ("realesr-general-x4v3.pth", "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292"),
    ("realesr-general-wdn-x4v3.pth", "1641f8c4464b9f097c9fdda5589273713f67cf59f3d909e0bd688f0cee269dca"),
)


def general_x4v3(folder):
    """Load the two original Real-ESRGAN v0.2.5.0 general x4v3 checkpoints."""
    import torch
    from torch import nn
    from torch.nn import functional as F

    class General(nn.Module):
        def __init__(self):
            super().__init__()
            layers = []
            for i in range(33):
                layers.extend([nn.Conv2d(64 if i else 3, 64, 3, padding=1), nn.PReLU(64)])
            self.body = nn.Sequential(*layers, nn.Conv2d(64, 48, 3, padding=1))

        def forward(self, x):
            return F.pixel_shuffle(self.body(x), 4) + F.interpolate(x, scale_factor=4, mode="nearest")

    if not torch.cuda.is_available():
        raise ValueError("The neural pass needs CUDA. Use --method clean on a CPU.")
    torch.set_num_threads(2)
    states = []
    for name, sha in WEIGHTS:
        with (folder / name).open("rb") as f:
            data = f.read(8 << 20)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"Unexpected checkpoint: {name}")
        state = torch.load(io.BytesIO(data), map_location="cpu", weights_only=True)
        states.append(state.get("params_ema", state.get("params", state)))
    model = General()
    model.load_state_dict({k: torch.lerp(states[1][k], v, 0.7) for k, v in states[0].items()})
    model.half().eval().to(device="cuda", memory_format=torch.channels_last)

    @torch.inference_mode()
    def infer(rgb, size):
        t = torch.from_numpy(rgb.copy()).cuda().permute(2, 0, 1)[None].half().div_(255)
        im = model(t).clamp_(0, 1).mul_(255).round_().byte()[0].permute(1, 2, 0).contiguous().cpu().numpy()
        return cv.resize(im, size, interpolation=cv.INTER_AREA)

    return infer


def gray(im):
    return cv.cvtColor(im, cv.COLOR_RGB2GRAY)


def blur(arr, sigma):
    return cv.GaussianBlur(arr, (0, 0), sigma)


def refine(rgb, neighbours, flow, xy):
    """Limit palette shimmer without blending across a cut or a fast-moving edge."""
    ref = rgb.astype(np.float32)
    mono = gray(rgb)
    correction = np.zeros_like(ref)
    total = np.ones((*mono.shape, 1), np.float32)
    for neighbour in neighbours:
        if neighbour is None or absdiff(rgb, neighbour) > 17:
            continue
        motion = flow.calc(mono, gray(neighbour), None)
        other = cv.remap(neighbour, xy + motion, None, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
        diff = other.astype(np.float32) - ref
        error = np.max(np.abs(diff), axis=2)
        confidence = (.74 * np.exp(-((error / 15)**2 + (blur(error, 1.5) / 13)**2)))[..., None]
        correction += confidence * diff
        total += confidence
    fused = ref + correction / total
    # Smooth low-variance areas without softening text, hard contours and flashes.
    ycc = cv.cvtColor(fused / 255, cv.COLOR_RGB2YCrCb) * 255
    y = ycc[..., 0]
    mean = blur(y, 1.6)
    var = np.maximum(0, blur(y*y, 1.6) - mean*mean)
    texture = var / (var + 40.0)
    y += .88 * (mean - y) * (1.0 - texture)
    for c in (1, 2):
        ch = ycc[..., c]
        change = blur(ch, 1.8) - ch
        ch += change * (.9 - .5 * texture) * np.exp(-(change / 12)**2)
    out = cv.cvtColor(ycc / 255, cv.COLOR_YCrCb2RGB) * 255
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def absdiff(a, b):
    return float(np.mean(cv.mean(cv.absdiff(a, b))[:3]))


class Restore:
    def __init__(self, size, double, neural=None):
        self.size = size
        self.double = double
        self.neural = neural
        self.flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
        self.xy = self.last = None

    def __call__(self, frame, before, after):
        if self.xy is None:
            self.xy = np.indices(frame.shape[:2], dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
        if before is not None and self.last is not None and np.array_equal(before, frame):
            return self.last
        if frame.max() <= 1 or frame.min() >= 254:
            out = cv.resize(frame, self.size, interpolation=cv.INTER_NEAREST)
        else:
            clean = refine(frame, (before, after), self.flow, self.xy)
            out = cv.resize(clean, self.size, interpolation=cv.INTER_LANCZOS4)
            if self.neural:
                # Work from the stored rows. Doubling first makes the model
                # amplify the staircase between scan lines. A second view at
                # square-pixel scale reduces palette blocks on broad faces.
                sharp = self.neural(clean, self.size)
                if self.double:
                    small = cv.resize(clean, (clean.shape[1]//2, clean.shape[0]), interpolation=cv.INTER_AREA)
                    soft = self.neural(small, self.size)
                    sharp = cv.addWeighted(sharp, .65, soft, .35, 0)
                contours = cv.morphologyEx(gray(clean), cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
                strength = blur(contours.astype(np.float32), 1.5)
                mask = cv.resize(.61 + .27 * strength / (strength + 18), self.size)
                out = cv.blendLinear(out, sharp, 1 - mask, mask)
                down = cv.resize(out, clean.shape[1::-1], interpolation=cv.INTER_AREA)
                bias = blur(cv.subtract(clean, down, dtype=cv.CV_16S), 1.5).clip(-6, 6)
                out = cv.add(out, cv.resize(bias, self.size), dtype=cv.CV_8U)
            if before is not None and self.last is not None and absdiff(frame, before) <= 17:
                # A new prediction must not change a static background.
                changed = np.max(cv.absdiff(before, frame), axis=2)
                stationary = cv.dilate(changed, np.ones((5, 5), np.uint8)) == 0
                mask = cv.resize(stationary.astype(np.uint8), self.size, interpolation=cv.INTER_NEAREST)
                cv.copyTo(self.last, mask, out)
        self.last = out
        return out
