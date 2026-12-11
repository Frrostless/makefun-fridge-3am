#!/usr/bin/env python3
"""The Fridge at 3 A.M. -- entry program for make.fun.

Draws one 1024x1024 PNG: inside a fridge at 3 a.m., the milk carton
stands guard with a flashlight and catches a cheese wedge sneaking
toward the cake, while the eggs sleep in their rack and one cracked
egg peeks. A wall clock reads 3:00.

Pure standard library (the sandbox is python:3.13-slim with no Pillow
and no network): a small span-fill rasterizer draws the scene at 2x
and box-downsamples for antialiasing, then writes the PNG with zlib.
"""

import math
import os
import struct
import zlib

W = 1024
SS = 2  # supersample factor

# ---------------------------------------------------------------- canvas

class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def fill_all(self, rgb):
        self.px[:] = bytes(rgb) * (self.w * self.h)

    def _span(self, y, x0, x1, rgb, alpha):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        n = (x1 - x0 + 1) * 3
        if alpha >= 1.0:
            self.px[i:i + n] = bytes(rgb) * (x1 - x0 + 1)
        else:
            px = self.px
            r, g, b = rgb
            ia = 1.0 - alpha
            for j in range(i, i + n, 3):
                px[j] = int(px[j] * ia + r * alpha)
                px[j + 1] = int(px[j + 1] * ia + g * alpha)
                px[j + 2] = int(px[j + 2] * ia + b * alpha)

    def vgrad(self, x0, y0, x1, y1, top, bottom):
        for y in range(max(0, y0), min(self.h, y1)):
            t = (y - y0) / max(1, (y1 - y0))
            c = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            self._span(y, x0, x1, c, 1.0)

    def rect(self, x0, y0, x1, y1, rgb, alpha=1.0):
        for y in range(int(y0), int(y1) + 1):
            self._span(y, int(x0), int(x1), rgb, alpha)

    def rrect(self, x0, y0, x1, y1, r, rgb, alpha=1.0):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx, hy = (x1 - x0) / 2, (y1 - y0) / 2
        for y in range(int(math.floor(y0)), int(math.ceil(y1)) + 1):
            qy = abs(y - cy) - (hy - r)
            if qy <= 0:
                hw = hx
            else:
                if qy > r:
                    continue
                hw = (hx - r) + math.sqrt(r * r - qy * qy)
            self._span(y, int(math.ceil(cx - hw)), int(math.floor(cx + hw)), rgb, alpha)

    def ellipse(self, cx, cy, rx, ry, rgb, alpha=1.0):
        for y in range(int(math.floor(cy - ry)), int(math.ceil(cy + ry)) + 1):
            t = (y - cy) / ry
            if abs(t) > 1:
                continue
            hw = rx * math.sqrt(1 - t * t)
            self._span(y, int(math.ceil(cx - hw)), int(math.floor(cx + hw)), rgb, alpha)

    def ring(self, cx, cy, rx, ry, thick, rgb, alpha=1.0, a0=0.0, a1=360.0):
        px = self.px
        w = self.w
        for y in range(int(math.floor(cy - ry - thick)), int(math.ceil(cy + ry + thick)) + 1):
            if y < 0 or y >= self.h:
                continue
            for x in range(int(math.floor(cx - rx - thick)), int(math.ceil(cx + rx + thick)) + 1):
                if x < 0 or x >= w:
                    continue
                dx, dy = x - cx, y - cy
                d = math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
                if abs(d - 1.0) * min(rx, ry) <= thick / 2:
                    if a1 - a0 >= 360:
                        inside = True
                    else:
                        ang = math.degrees(math.atan2(dy, dx)) % 360
                        lo, hi = a0 % 360, a1 % 360
                        inside = (lo <= ang <= hi) if lo <= hi else (ang >= lo or ang <= hi)
                    if inside:
                        i = (y * w + x) * 3
                        if alpha >= 1.0:
                            px[i:i + 3] = bytes(rgb)
                        else:
                            for k in range(3):
                                px[i + k] = int(px[i + k] * (1 - alpha) + rgb[k] * alpha)

    def poly(self, pts, rgb, alpha=1.0):
        ys = [p[1] for p in pts]
        n = len(pts)
        for y in range(int(math.floor(min(ys))), int(math.ceil(max(ys))) + 1):
            nodes = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    nodes.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(y, int(math.ceil(nodes[i])), int(math.floor(nodes[i + 1])), rgb, alpha)

    def capsule(self, x1, y1, x2, y2, thick, rgb, alpha=1.0):
        px = self.px
        w = self.w
        r = thick / 2
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy or 1.0
        for y in range(int(math.floor(min(y1, y2) - r)), int(math.ceil(max(y1, y2) + r)) + 1):
            if y < 0 or y >= self.h:
                continue
            for x in range(int(math.floor(min(x1, x2) - r)), int(math.ceil(max(x1, x2) + r)) + 1):
                if x < 0 or x >= w:
                    continue
                t = ((x - x1) * dx + (y - y1) * dy) / L2
                t = 0.0 if t < 0 else (1.0 if t > 1 else t)
                if math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) <= r:
                    i = (y * w + x) * 3
                    if alpha >= 1.0:
                        px[i:i + 3] = bytes(rgb)
                    else:
                        for k in range(3):
                            px[i + k] = int(px[i + k] * (1 - alpha) + rgb[k] * alpha)

    def downsample(self, f):
        w, h = self.w // f, self.h // f
        out = Canvas(w, h)
        src, dst = self.px, out.px
        sw = self.w
        for y in range(h):
            r0 = (y * f) * sw * 3
            r1 = r0 + sw * 3
            for x in range(w):
                i = r0 + x * f * 3
                j = (y * w + x) * 3
                dst[j] = (src[i] + src[i + 3] + src[r1 + x * f * 3] + src[r1 + x * f * 3 + 3]) >> 2
                dst[j + 1] = (src[i + 1] + src[i + 4] + src[r1 + x * f * 3 + 1] + src[r1 + x * f * 3 + 4]) >> 2
                dst[j + 2] = (src[i + 2] + src[i + 5] + src[r1 + x * f * 3 + 2] + src[r1 + x * f * 3 + 5]) >> 2
        return out

    def save_png(self, path):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.px[y * stride:(y + 1) * stride]

        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as f:
            f.write(png)
        os.chmod(path, 0o644)


# ---------------------------------------------------------------- helpers
# All drawing happens in 1024-space; helpers scale by SS.

def S(v):
    return v * SS


class Pen:
    def __init__(self, cv):
        self.c = cv

    def rect(self, x0, y0, x1, y1, rgb, a=1.0):
        self.c.rect(S(x0), S(y0), S(x1), S(y1), rgb, a)

    def rrect(self, x0, y0, x1, y1, r, rgb, a=1.0):
        self.c.rrect(S(x0), S(y0), S(x1), S(y1), S(r), rgb, a)

    def ell(self, cx, cy, rx, ry, rgb, a=1.0):
        self.c.ellipse(S(cx), S(cy), S(rx), S(ry), rgb, a)

    def ring(self, cx, cy, rx, ry, t, rgb, a=1.0, a0=0.0, a1=360.0):
        self.c.ring(S(cx), S(cy), S(rx), S(ry), S(t), rgb, a, a0, a1)

    def poly(self, pts, rgb, a=1.0):
        self.c.poly([(S(x), S(y)) for x, y in pts], rgb, a)

    def line(self, x1, y1, x2, y2, t, rgb, a=1.0):
        self.c.capsule(S(x1), S(y1), S(x2), S(y2), S(t), rgb, a)

    def vgrad(self, x0, y0, x1, y1, top, bottom):
        self.c.vgrad(S(x0), S(y0), S(x1), S(y1), top, bottom)


INK = (38, 44, 54)
WHITE = (250, 248, 240)


def face(p, cx, cy, look=0, mood="worried", scale=1.0):
    """Two dot eyes + mouth. look: -1 left, 0 front, 1 right (toward chair)."""
    dx = 16 * scale
    ex = look * 5 * scale
    if mood == "sleepy":
        p.line(cx - dx - 8 * scale, cy, cx - dx + 8 * scale, cy, 5 * scale, INK)
        p.line(cx + dx - 8 * scale, cy, cx + dx + 8 * scale, cy, 5 * scale, INK)
        p.ell(cx, cy + 16 * scale, 7 * scale, 9 * scale, INK)  # little yawn
        return
    p.ell(cx - dx + ex, cy, 5.5 * scale, 7 * scale, INK)
    p.ell(cx + dx + ex, cy, 5.5 * scale, 7 * scale, INK)
    if mood == "worried":
        p.line(cx - dx - 9 * scale, cy - 16 * scale, cx - dx + 7 * scale, cy - 11 * scale, 5 * scale, INK)
        p.line(cx + dx + 9 * scale, cy - 16 * scale, cx + dx - 7 * scale, cy - 11 * scale, 5 * scale, INK)
        pts = [(cx - 14 * scale, cy + 15 * scale), (cx - 5 * scale, cy + 10 * scale),
               (cx + 4 * scale, cy + 15 * scale), (cx + 13 * scale, cy + 10 * scale)]
        for i in range(len(pts) - 1):
            p.line(*pts[i], *pts[i + 1], 4.5 * scale, INK)
    elif mood == "stern":
        # brows angled down toward the middle: the chair means business
        p.line(cx - dx - 9 * scale, cy - 17 * scale, cx - dx + 8 * scale, cy - 10 * scale, 5.5 * scale, INK)
        p.line(cx + dx + 9 * scale, cy - 17 * scale, cx + dx - 8 * scale, cy - 10 * scale, 5.5 * scale, INK)
        p.line(cx - 12 * scale, cy + 15 * scale, cx + 12 * scale, cy + 15 * scale, 5 * scale, INK)
    elif mood == "startled":
        p.ring(cx - dx, cy, 8 * scale, 9 * scale, 3.5 * scale, INK)
        p.ring(cx + dx, cy, 8 * scale, 9 * scale, 3.5 * scale, INK)
        p.ell(cx, cy + 17 * scale, 7 * scale, 9 * scale, INK)
    elif mood == "cheer":
        p.ring(cx, cy + 4 * scale, 13 * scale, 11 * scale, 5 * scale, INK, a0=15, a1=165)


# 5x7 pixel font for the one sign: "3 DAYS"
FONT = {
    "3": ["01110", "10001", "00001", "00110", "00001", "10001", "01110"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    " ": ["00000"] * 7,
}


def text(p, s, cx, cy, px, rgb):
    w = len(s) * 6 * px - px
    x = cx - w / 2
    y = cy - 7 * px / 2
    for ch in s:
        glyph = FONT[ch]
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    p.rect(x + gx * px, y + gy * px, x + (gx + 1) * px - 1, y + (gy + 1) * px - 1, rgb)
        x += 6 * px


# ---------------------------------------------------------------- scene

def draw():
    cv = Canvas(W * SS, W * SS)
    p = Pen(cv)

    # dark kitchen around the fridge opening; deeper night than the meeting
    cv.fill_all((13, 19, 27))
    p.rrect(56, 44, 968, 984, 36, (26, 37, 48))
    p.vgrad(76, 64, 948, 964, (168, 190, 182), (120, 146, 138))

    # fridge light, dimmer: the guard works by flashlight
    p.poly([(484, 118), (540, 118), (660, 520), (364, 520)], (255, 236, 170), a=0.13)
    p.rect(492, 70, 532, 96, (90, 100, 110))
    p.ell(512, 112, 28, 22, (255, 244, 190), a=0.85)

    # wall clock: 3:00
    p.ell(196, 168, 58, 58, WHITE)
    p.ring(196, 168, 58, 58, 8, INK)
    p.line(196, 168, 196, 128, 8, INK)
    p.line(196, 168, 232, 168, 8, INK)
    p.ell(196, 168, 7, 7, INK)

    # shelves
    p.rect(96, 688, 928, 706, (222, 231, 224))
    p.rect(96, 706, 928, 724, (116, 134, 124))
    p.rect(96, 904, 928, 922, (222, 231, 224))
    p.rect(96, 922, 928, 940, (116, 134, 124))
    p.rect(560, 330, 928, 344, (128, 146, 136))   # egg rack shelf, top right

    # eggs asleep in the rack; one is cracked and peeking
    for ex in (640, 740, 840):
        p.ell(ex, 292, 44, 52, (244, 238, 224))
        p.line(ex - 22, 292, ex - 8, 292, 5, INK)
        p.line(ex + 8, 292, ex + 22, 292, 5, INK)
    p.poly([(796, 262), (812, 246), (824, 264), (838, 248), (852, 262), (884, 262),
            (884, 300), (796, 300)], (244, 238, 224))          # cracked shell top
    p.poly([(796, 262), (812, 246), (824, 264), (838, 248), (852, 262), (884, 262),
            (884, 272), (796, 272)], (214, 204, 182))
    p.ell(840, 282, 8, 10, INK)                                 # peeking eye

    # the cake on the left shelf, one slice already gone
    p.ell(232, 696, 120, 14, (90, 110, 100), a=0.3)
    p.rrect(140, 596, 330, 692, 10, (250, 240, 228))
    p.rrect(140, 596, 330, 640, 10, (244, 168, 188))
    p.poly([(330, 596), (330, 692), (268, 692)], (236, 224, 202))   # cut face of the missing slice
    p.line(330, 640, 290, 692, 5, (244, 168, 188))
    p.ell(196, 580, 16, 14, (206, 48, 44))                          # cherry
    p.line(196, 566, 206, 552, 4, (96, 140, 80))
    face(p, 212, 662, look=1, mood="worried", scale=0.9)
    for cx_, cy_ in [(356, 700), (392, 712), (428, 704)]:           # crumb trail
        p.ell(cx_, cy_, 7, 5, (214, 170, 110))

    # flashlight beam: from the guard's hand to the cheese on the floor
    p.poly([(596, 560), (614, 580), (884, 884), (704, 920)], (255, 240, 180), a=0.30)
    p.ell(792, 896, 150, 34, (255, 242, 190), a=0.30)

    # ---- the guard: milk carton, badge on chest, flashlight raised
    p.ell(470, 700, 110, 14, (90, 110, 100), a=0.3)
    p.poly([(392, 692), (392, 420), (470, 352), (548, 420), (548, 692)], (240, 244, 248))
    p.poly([(392, 420), (470, 352), (548, 420)], (90, 140, 190))
    p.rect(392, 540, 548, 592, (90, 140, 190))
    face(p, 470, 474, look=1, mood="stern", scale=1.3)
    p.ell(470, 632, 17, 17, (246, 196, 80))                          # badge
    p.ring(470, 632, 17, 17, 4, (190, 140, 40))
    p.line(542, 500, 596, 552, 15, (240, 244, 248))                  # torch arm
    p.poly([(584, 532), (616, 560), (596, 584), (566, 556)], (70, 80, 92))  # flashlight
    p.ell(604, 570, 9, 9, (255, 246, 200))
    p.line(398, 510, 360, 586, 15, (240, 244, 248))                  # other arm, halt!
    p.ell(356, 592, 13, 13, (240, 244, 248))

    # ---- caught in the beam: cheese wedge, hands up, fork dropped
    p.ell(792, 912, 130, 12, (70, 90, 80), a=0.3)
    p.poly([(700, 904), (884, 904), (884, 764)], (246, 196, 80))
    p.ell(772, 884, 14, 10, (226, 168, 52))
    p.ell(858, 806, 10, 8, (226, 168, 52))
    face(p, 815, 845, look=-1, mood="startled", scale=1.0)
    p.line(764, 862, 732, 802, 11, (246, 196, 80))                   # hands up
    p.line(872, 832, 890, 772, 11, (246, 196, 80))
    p.line(700, 916, 664, 916, 6, (150, 160, 170))                   # dropped fork
    p.line(664, 916, 652, 908, 4, (150, 160, 170))
    p.line(664, 916, 652, 924, 4, (150, 160, 170))

    # cold sparkles
    for sx, sy, sr in [(300, 330, 9), (724, 460, 8)]:
        p.line(sx - sr, sy, sx + sr, sy, 3, WHITE, a=0.5)
        p.line(sx, sy - sr, sx, sy + sr, 3, WHITE, a=0.5)

    return cv.downsample(SS)


def main() -> None:
    os.umask(0o022)
    img = draw()
    try:
        os.makedirs("/output", exist_ok=True)
        path = "/output/entry.png"
    except OSError:
        path = "entry.png"
    img.save_png(path)


if __name__ == "__main__":
    main()
