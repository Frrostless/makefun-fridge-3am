#!/usr/bin/env python3
"""The Fridge at 3 A.M. -- entry program for make.fun.

Draws one 1024x1024 PNG: inside a fridge at 3 a.m., the leftovers are
holding a union meeting. A ketchup bottle chairs from a bottle-cap
podium, gavel raised; takeout containers, a pickle jar, a pizza slice
and a cheese wedge sit in a semicircle, and one tub holds up a tiny
"3 DAYS" sign: they are voting on who gets eaten first. A wall clock
reads 3:00.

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

    # dark kitchen around the fridge opening
    cv.fill_all((17, 24, 33))
    p.rrect(56, 44, 968, 984, 36, (30, 42, 54))
    p.vgrad(76, 64, 948, 964, (214, 228, 219), (164, 186, 172))

    # fridge light: bulb + warm cone over the meeting
    p.poly([(472, 118), (552, 118), (800, 700), (224, 700)], (255, 236, 170), a=0.20)
    p.ell(512, 660, 330, 60, (255, 240, 190), a=0.25)
    p.rect(492, 70, 532, 96, (90, 100, 110))
    p.ell(512, 112, 30, 24, (255, 244, 190))
    p.ell(512, 112, 46, 34, (255, 240, 170), a=0.35)

    # top shelf in two segments (gap behind the chair), sleepy jars
    p.rect(96, 268, 430, 282, (140, 158, 148))
    p.rect(594, 268, 928, 282, (140, 158, 148))
    for jx, jc in [(352, (150, 170, 160)), (820, (160, 150, 140)), (876, (145, 160, 150))]:
        p.rrect(jx, 196, jx + 44, 268, 10, jc)
        p.rect(jx + 4, 186, jx + 40, 198, (110, 120, 115))

    # wall clock: 3:00, no words needed
    p.ell(196, 168, 58, 58, WHITE)
    p.ring(196, 168, 58, 58, 8, INK)
    p.line(196, 168, 196, 128, 8, INK)
    p.line(196, 168, 232, 168, 8, INK)
    p.ell(196, 168, 7, 7, INK)

    # main shelf the meeting sits on, and the fridge floor below
    p.rect(96, 688, 928, 706, (228, 236, 230))
    p.rect(96, 706, 928, 724, (128, 146, 136))
    p.rect(96, 904, 928, 922, (228, 236, 230))
    p.rect(96, 922, 928, 940, (128, 146, 136))

    # ---- podium: bottle cap on a box, center stage
    p.ell(512, 700, 150, 16, (90, 110, 100), a=0.3)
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
    face(p, 512, 440, look=0, mood="stern", scale=1.25)
    # raised arm + gavel, clear of the shelf line
    p.line(562, 372, 630, 296, 15, (206, 48, 44))
    p.line(630, 296, 664, 256, 9, (146, 104, 66))
    p.rrect(640, 220, 700, 254, 8, (120, 82, 48))
    p.rect(640, 220, 652, 254, (96, 64, 36))
    p.rect(688, 220, 700, 254, (96, 64, 36))
    # gavel motion ticks: order, order
    p.line(622, 206, 640, 222, 4, INK, a=0.5)
    p.line(670, 196, 670, 214, 4, INK, a=0.5)
    p.line(718, 206, 700, 222, 4, INK, a=0.5)
    # resting arm on the cap
    p.line(462, 390, 428, 470, 15, (206, 48, 44))
    p.ell(426, 476, 12, 12, (206, 48, 44))

    # ---- back row of the semicircle (smaller, on the shelf)
    # pickle jar, left, clear of the sign
    p.ell(168, 696, 62, 10, (90, 110, 100), a=0.3)
    p.rrect(124, 556, 212, 692, 14, (96, 150, 92))
    p.rrect(132, 564, 204, 684, 12, (140, 190, 130), a=0.7)
    p.rect(120, 540, 216, 558, (84, 96, 104))
    p.ell(152, 628, 13, 24, (70, 120, 66))
    p.ell(184, 644, 11, 20, (70, 120, 66))
    face(p, 168, 596, look=1, mood="worried", scale=0.85)

    # milk carton watching from back right
    p.ell(742, 696, 56, 10, (90, 110, 100), a=0.3)
    p.poly([(706, 692), (706, 560), (742, 524), (778, 560), (778, 692)], (238, 242, 246))
    p.poly([(706, 560), (742, 524), (778, 560)], (90, 140, 190))
    p.rect(706, 618, 778, 652, (90, 140, 190))
    face(p, 742, 588, look=-1, mood="worried", scale=0.85)

    # yogurt cup, far right, sleepy
    p.ell(861, 696, 56, 10, (90, 110, 100), a=0.3)
    p.poly([(818, 692), (830, 606), (892, 606), (904, 692)], (244, 178, 196))
    p.rect(824, 590, 898, 610, (226, 110, 150))
    face(p, 861, 644, look=-1, mood="sleepy", scale=0.9)

    # ---- the sign: held high by the front-left tub
    p.line(324, 756, 348, 616, 8, (120, 90, 60))              # stick
    p.rrect(210, 500, 470, 616, 10, WHITE)
    p.rect(210, 500, 470, 508, INK)
    p.rect(210, 608, 470, 616, INK)
    p.rect(210, 500, 218, 616, INK)
    p.rect(462, 500, 470, 616, INK)
    text(p, "3 DAYS", 340, 558, 6.8, INK)

    # ---- front row (bigger, on the fridge floor)
    for sx, sr in [(180, 84), (315, 120), (513, 110), (760, 130)]:
        p.ell(sx, 910, sr, 12, (70, 90, 80), a=0.3)

    # pizza slice attendee, far left front: tip down, crust on top
    p.poly([(112, 764), (248, 764), (180, 904)], (246, 205, 120))
    p.poly([(110, 752), (250, 752), (242, 780), (118, 780)], (214, 150, 80))
    p.ell(148, 834, 12, 12, (190, 60, 50))
    p.ell(210, 844, 11, 11, (190, 60, 50))
    face(p, 180, 798, look=1, mood="worried", scale=0.75)

    # the sign-holder: round tub, front left
    p.poly([(222, 904), (238, 752), (392, 752), (408, 904)], (168, 200, 220))
    p.ell(315, 752, 84, 20, (200, 224, 238))
    p.ell(315, 752, 84, 20, (140, 176, 200), a=0.35)
    p.line(362, 792, 348, 700, 13, (168, 200, 220))           # arm up to the stick
    face(p, 315, 816, look=1, mood="stern", scale=1.15)

    # center front: takeout carton raising noodles to vote
    p.poly([(452, 904), (470, 764), (556, 764), (574, 904)], WHITE)
    p.rect(470, 764, 556, 782, (206, 48, 44))
    p.poly([(496, 904), (513, 826), (530, 904)], (206, 48, 44))
    p.ring(513, 766, 50, 28, 5, (120, 130, 140), a0=180, a1=360)  # wire handle
    p.line(566, 802, 612, 716, 11, WHITE)                      # raised arm
    for nx, ph in [(604, 0), (616, 6), (628, 0)]:              # noodle strands
        pts = [(nx, 706), (nx - 5, 724 + ph), (nx + 4, 740 + ph), (nx - 3, 756 + ph)]
        for i in range(len(pts) - 1):
            p.line(*pts[i], *pts[i + 1], 5, (240, 205, 120))
    face(p, 513, 802, look=0, mood="cheer", scale=1.1)

    # front right: cheese wedge taking minutes
    p.poly([(656, 904), (846, 904), (846, 768)], (246, 196, 80))
    p.ell(800, 852, 18, 13, (226, 168, 52))
    p.ell(810, 798, 11, 8, (226, 168, 52))
    face(p, 762, 812, look=-1, mood="worried", scale=1.05)
    p.rrect(688, 848, 786, 908, 6, WHITE)                      # notebook
    p.line(700, 868, 774, 868, 4, (150, 160, 170))
    p.line(700, 882, 758, 882, 4, (150, 160, 170))
    p.line(778, 858, 806, 828, 9, (240, 205, 120))             # pencil
    p.line(806, 828, 814, 818, 5, INK)

    # cold sparkles in the light cone
    for sx, sy, sr in [(300, 330, 9), (724, 380, 8), (660, 210, 7)]:
        p.line(sx - sr, sy, sx + sr, sy, 3, WHITE, a=0.55)
        p.line(sx, sy - sr, sx, sy + sr, 3, WHITE, a=0.55)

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
