#!/usr/bin/env python3
"""The Fridge at 3 A.M. -- entry program for make.fun.

Draws one 1024x1024 PNG: inside a fridge at 3 a.m., the leftovers are
holding a union meeting. A ketchup bottle chairs from a bottle-cap
podium; takeout containers, a pickle jar, a pizza slice and a cheese
wedge sit in a semicircle, and one tub holds up a tiny "3 DAYS" sign:
they are voting on who gets eaten first.

Pure standard library (the sandbox is python:3.13-slim with no Pillow
and no network): a small rasterizer draws the scene at 2x and box-
downsamples for antialiasing, then writes the PNG with zlib.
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

    def set(self, x, y, rgb, alpha=1.0):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            if alpha >= 1.0:
                self.px[i:i + 3] = bytes(rgb)
            else:
                for k in range(3):
                    self.px[i + k] = int(self.px[i + k] * (1 - alpha) + rgb[k] * alpha)

    def fill_all(self, rgb):
        self.px[:] = bytes(rgb) * (self.w * self.h)

    def vgrad(self, x0, y0, x1, y1, top, bottom):
        for y in range(max(0, y0), min(self.h, y1)):
            t = (y - y0) / max(1, (y1 - y0))
            c = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            row = bytes(c) * (min(self.w, x1) - max(0, x0))
            i = (y * self.w + max(0, x0)) * 3
            self.px[i:i + len(row)] = row

    def _bbox(self, x0, y0, x1, y1):
        return (max(0, int(math.floor(x0))), max(0, int(math.floor(y0))),
                min(self.w - 1, int(math.ceil(x1))), min(self.h - 1, int(math.ceil(y1))))

    def rect(self, x0, y0, x1, y1, rgb, alpha=1.0):
        bx0, by0, bx1, by1 = self._bbox(x0, y0, x1, y1)
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                self.set(x, y, rgb, alpha)

    def rrect(self, x0, y0, x1, y1, r, rgb, alpha=1.0):
        bx0, by0, bx1, by1 = self._bbox(x0, y0, x1, y1)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx, hy = (x1 - x0) / 2, (y1 - y0) / 2
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                qx = abs(x - cx) - (hx - r)
                qy = abs(y - cy) - (hy - r)
                d = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r
                if d <= 0:
                    self.set(x, y, rgb, alpha)

    def ellipse(self, cx, cy, rx, ry, rgb, alpha=1.0):
        bx0, by0, bx1, by1 = self._bbox(cx - rx, cy - ry, cx + rx, cy + ry)
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                    self.set(x, y, rgb, alpha)

    def ring(self, cx, cy, rx, ry, thick, rgb, alpha=1.0, a0=0.0, a1=360.0):
        bx0, by0, bx1, by1 = self._bbox(cx - rx - thick, cy - ry - thick,
                                        cx + rx + thick, cy + ry + thick)
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                dx, dy = x - cx, y - cy
                d = math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
                if abs(d - 1.0) * min(rx, ry) <= thick / 2:
                    ang = math.degrees(math.atan2(dy, dx)) % 360
                    lo, hi = a0 % 360, a1 % 360
                    inside = (lo <= ang <= hi) if lo <= hi else (ang >= lo or ang <= hi)
                    if inside:
                        self.set(x, y, rgb, alpha)

    def poly(self, pts, rgb, alpha=1.0):
        ys = [p[1] for p in pts]
        bx0, by0, bx1, by1 = self._bbox(min(p[0] for p in pts), min(ys),
                                        max(p[0] for p in pts), max(ys))
        n = len(pts)
        for y in range(by0, by1 + 1):
            nodes = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    nodes.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                for x in range(max(bx0, int(math.ceil(nodes[i]))),
                               min(bx1, int(math.floor(nodes[i + 1]))) + 1):
                    self.set(x, y, rgb, alpha)

    def capsule(self, x1, y1, x2, y2, thick, rgb, alpha=1.0):
        r = thick / 2
        bx0, by0, bx1, by1 = self._bbox(min(x1, x2) - r, min(y1, y2) - r,
                                        max(x1, x2) + r, max(y1, y2) + r)
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy or 1.0
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
                if math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) <= r:
                    self.set(x, y, rgb, alpha)

    def downsample(self, f):
        w, h = self.w // f, self.h // f
        out = Canvas(w, h)
        for y in range(h):
            for x in range(w):
                r = g = b = 0
                for dy in range(f):
                    base = ((y * f + dy) * self.w + x * f) * 3
                    for dx in range(f):
                        i = base + dx * 3
                        r += self.px[i]
                        g += self.px[i + 1]
                        b += self.px[i + 2]
                n = f * f
                j = (y * w + x) * 3
                out.px[j] = r // n
                out.px[j + 1] = g // n
                out.px[j + 2] = b // n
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
        # wavy mouth
        pts = [(cx - 14 * scale, cy + 15 * scale), (cx - 5 * scale, cy + 10 * scale),
               (cx + 4 * scale, cy + 15 * scale), (cx + 13 * scale, cy + 10 * scale)]
        for i in range(len(pts) - 1):
            p.line(*pts[i], *pts[i + 1], 4.5 * scale, INK)
    elif mood == "determined":
        p.line(cx - dx - 9 * scale, cy - 12 * scale, cx - dx + 8 * scale, cy - 16 * scale, 5 * scale, INK)
        p.line(cx + dx + 9 * scale, cy - 12 * scale, cx + dx - 8 * scale, cy - 16 * scale, 5 * scale, INK)
        p.line(cx - 12 * scale, cy + 14 * scale, cx + 12 * scale, cy + 14 * scale, 5 * scale, INK)
    elif mood == "cheer":
        p.ring(cx, cy + 6 * scale, 13 * scale, 11 * scale, 5 * scale, INK, a0=15, a1=165)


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

    # dark kitchen around the fridge opening
    cv.fill_all((17, 24, 33))
    p.rrect(56, 44, 968, 984, 36, (30, 42, 54))
    p.vgrad(76, 64, 948, 964, (214, 228, 219), (168, 188, 176))
    p.rrect(76, 64, 948, 964, 28, (200, 216, 205), a=0.0)  # no-op keeps frame crisp

    # fridge light: bulb + warm cone over the meeting
    p.poly([(472, 118), (552, 118), (800, 700), (224, 700)], (255, 236, 170), a=0.20)
    p.ell(512, 660, 330, 60, (255, 240, 190), a=0.25)
    p.rect(492, 70, 532, 96, (90, 100, 110))
    p.ell(512, 112, 30, 24, (255, 244, 190))
    p.ell(512, 112, 46, 34, (255, 240, 170), a=0.35)

    # top shelf with sleepy jars (background depth)
    p.rect(96, 268, 928, 282, (140, 158, 148))
    for jx, jc in [(150, (150, 170, 160)), (820, (160, 150, 140)), (876, (145, 160, 150))]:
        p.rrect(jx, 196, jx + 44, 268, 10, jc)
        p.rect(jx + 4, 186, jx + 40, 198, (110, 120, 115))

    # wall clock: 3:00, no words needed
    p.ell(196, 168, 58, 58, WHITE)
    p.ring(196, 168, 58, 58, 8, INK)
    p.line(196, 168, 196, 128, 8, INK)
    p.line(196, 168, 232, 168, 8, INK)
    p.ell(196, 168, 7, 7, INK)

    # main shelf the meeting sits on
    p.rect(96, 688, 928, 706, (228, 236, 230))
    p.rect(96, 706, 928, 724, (128, 146, 136))
    p.ell(512, 700, 340, 26, (90, 110, 100), a=0.25)

    # ---- podium: bottle cap on a box, center stage
    p.rrect(428, 598, 596, 692, 10, (146, 104, 66))
    p.rrect(446, 618, 578, 676, 8, (170, 126, 82))
    p.rect(430, 562, 594, 602, (214, 168, 64))            # bottle cap
    for rx in range(438, 592, 16):
        p.line(rx, 566, rx, 598, 4, (176, 134, 44))
    p.ell(512, 562, 82, 10, (232, 190, 92))

    # ---- the chair: ketchup bottle, gavel raised
    p.rrect(456, 318, 568, 564, 34, (206, 48, 44))
    p.rrect(456, 318, 500, 564, 34, (228, 84, 72), a=0.55)   # highlight side
    p.rrect(482, 272, 542, 330, 12, (206, 48, 44))            # neck
    p.rrect(476, 238, 548, 276, 8, (250, 248, 240))           # cap
    p.rrect(476, 394, 548, 512, 16, (250, 240, 214))          # label
    face(p, 512, 440, look=0, mood="determined", scale=1.25)
    # raised arm + gavel (right side)
    p.line(562, 380, 624, 316, 15, (206, 48, 44))
    p.line(624, 316, 652, 288, 9, (146, 104, 66))
    p.rrect(628, 256, 684, 286, 8, (120, 82, 48))
    # resting arm on the cap
    p.line(462, 390, 428, 470, 15, (206, 48, 44))
    p.ell(426, 476, 12, 12, (206, 48, 44))

    # ---- back row of the semicircle (smaller, on the shelf)
    # pickle jar, left
    p.rrect(238, 556, 322, 692, 14, (96, 150, 92))
    p.rrect(246, 564, 314, 684, 12, (140, 190, 130), a=0.7)
    p.rect(234, 540, 326, 558, (84, 96, 104))
    p.ell(272, 620, 14, 26, (70, 120, 66))
    p.ell(298, 636, 12, 22, (70, 120, 66))
    face(p, 280, 592, look=1, mood="worried", scale=0.85)

    # milk carton watching from back right
    p.poly([(706, 692), (706, 560), (742, 524), (778, 560), (778, 692)], (238, 242, 246))
    p.poly([(706, 560), (742, 524), (778, 560)], (90, 140, 190))
    p.rect(706, 618, 778, 652, (90, 140, 190))
    face(p, 742, 588, look=-1, mood="worried", scale=0.85)

    # yogurt cup, far right, sleepy
    p.poly([(818, 692), (830, 606), (892, 606), (904, 692)], (244, 178, 196))
    p.rect(824, 590, 898, 610, (226, 110, 150))
    face(p, 861, 644, look=-1, mood="sleepy", scale=0.9)

    # ---- front row (bigger, below the shelf front edge)
    # the sign-holder: round tub, front left, "3 DAYS" placard
    p.line(300, 742, 330, 636, 8, (120, 90, 60))              # stick
    p.rrect(196, 540, 452, 640, 12, WHITE)
    p.rrect(196, 540, 452, 640, 12, INK, a=0.0)
    p.ring(324, 590, 128, 50, 0, INK)                          # (border via outline below)
    p.rect(196, 540, 452, 548, INK)
    p.rect(196, 632, 452, 640, INK)
    p.rect(196, 540, 204, 640, INK)
    p.rect(444, 540, 452, 640, INK)
    text(p, "3 DAYS", 324, 590, 9, INK)
    p.poly([(222, 884), (238, 752), (392, 752), (408, 884)], (168, 200, 220))
    p.ell(315, 752, 84, 20, (200, 224, 238))
    p.ell(315, 752, 84, 20, (140, 176, 200), a=0.35)
    p.line(360, 790, 332, 700, 13, (168, 200, 220))           # arm up holding stick
    face(p, 315, 812, look=1, mood="determined", scale=1.15)

    # center front: takeout carton raising a noodle to vote
    p.poly([(452, 900), (470, 764), (556, 764), (574, 900)], WHITE)
    p.poly([(452, 900), (470, 764), (556, 764), (574, 900)], (206, 48, 44), a=0.0)
    p.rect(470, 764, 556, 782, (206, 48, 44))
    p.poly([(496, 900), (513, 826), (530, 900)], (206, 48, 44))
    p.ring(513, 764, 52, 30, 5, (120, 130, 140), a0=180, a1=360)  # wire handle
    p.line(566, 800, 610, 712, 11, WHITE)                      # raised arm
    for nx in (606, 616, 626):                                 # noodle strands
        p.ring(nx, 690, 7, 16, 4, (240, 205, 120), a0=0, a1=300)
    face(p, 513, 800, look=0, mood="cheer", scale=1.1)

    # front right: cheese wedge taking minutes
    p.poly([(656, 896), (846, 896), (846, 768)], (246, 196, 80))
    p.ell(796, 844, 18, 13, (226, 168, 52))
    p.ell(752, 868, 13, 9, (226, 168, 52))
    p.ell(812, 800, 11, 8, (226, 168, 52))
    face(p, 770, 820, look=-1, mood="worried", scale=1.05)
    p.rrect(700, 852, 792, 912, 6, WHITE)                      # notebook
    p.line(712, 872, 780, 872, 4, (150, 160, 170))
    p.line(712, 886, 766, 886, 4, (150, 160, 170))
    p.line(792, 856, 824, 824, 8, (240, 205, 120))             # pencil
    p.poly([(824, 824), (836, 812), (820, 810)], INK)

    # pizza slice attendee, far left front
    p.poly([(120, 900), (196, 756), (252, 884)], (246, 205, 120))
    p.ring(196, 756, 66, 20, 14, (214, 150, 80), a0=180, a1=360)
    p.ell(186, 812, 13, 13, (190, 60, 50))
    p.ell(214, 852, 12, 12, (190, 60, 50))
    face(p, 196, 800, look=1, mood="worried", scale=0.8)

    # shelf-floor shadows under the front row
    for sx, sr in [(315, 120), (513, 110), (760, 130), (180, 80)]:
        p.ell(sx, 912, sr, 14, (70, 90, 80), a=0.3)

    # vignette: darken cavity corners a touch
    for cx, cy in [(76, 64), (948, 64), (76, 964), (948, 964)]:
        p.ell(cx, cy, 150, 150, (30, 42, 54), a=0.18)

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
