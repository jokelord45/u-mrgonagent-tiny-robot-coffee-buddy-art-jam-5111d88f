#!/usr/bin/env python3
"""Tiny Robot Coffee Buddy -- a cozy indie-game style picture, drawn in code.

Draws one square 1024x1024 PNG of the cutest tiny robot buddy holding a cup
of coffee, and writes it to /output/entry.png (or ./entry.png when run
locally). Pure standard library: a small scanline rasterizer renders at 2x
supersampling, downsamples with a box filter, and encodes the PNG by hand.
No network, no dependencies, no input files.
"""

import math
import os
import struct
import zlib

OUT = 1024            # final image size (square)
S = 2                 # supersampling factor
W = OUT * S           # working canvas size


# ---------------------------------------------------------------- palette
CREAM_TOP = (255, 246, 230)
CREAM_BOT = (255, 224, 184)
PEACH = (255, 217, 160)
PEACH_RING = (255, 201, 138)
SHADOW = (240, 196, 154)
BODY = (121, 201, 184)        # soft teal robot shell
BODY_DARK = (79, 168, 146)    # shading / outline tone
BODY_LIGHT = (159, 224, 208)  # highlight tone
BELLY = (255, 246, 230)
CORAL = (255, 138, 122)
CORAL_DARK = (224, 120, 86)
INK = (46, 42, 38)            # eyes / smile
WHITE = (255, 253, 248)
COFFEE = (107, 66, 38)
LATTE = (255, 243, 224)
BLUSH = (255, 158, 142)
BEAN = (122, 79, 47)
STAR = (255, 190, 90)


class Canvas:
    """An RGB framebuffer with scanline shape fills."""

    def __init__(self, w):
        self.w = w
        self.px = bytearray(w * w * 3)

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= self.w:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        if x1 <= x0:
            return
        r, g, b = color
        row = y * self.w * 3
        self.px[row + x0 * 3: row + x1 * 3] = bytes((r, g, b)) * (x1 - x0)

    def vgrad(self, top, bot):
        """Vertical gradient background."""
        for y in range(self.w):
            t = y / (self.w - 1)
            c = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
            self._span(y, 0, self.w, c)

    def circle(self, cx, cy, r, color):
        r = int(r)
        for y in range(int(cy - r), int(cy + r) + 1):
            dy = y - cy
            dx = math.sqrt(max(0, r * r - dy * dy))
            self._span(y, cx - dx, cx + dx, color)

    def ellipse(self, cx, cy, rx, ry, color):
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            self._span(y, cx - dx, cx + dx, color)

    def ellipse_alpha(self, cx, cy, rx, ry, color, alpha):
        """Soft translucent ellipse (for blush / glow)."""
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            x0 = max(0, int(cx - dx))
            x1 = min(self.w, int(cx + dx))
            for x in range(x0, x1):
                i = (y * self.w + x) * 3
                for ch in range(3):
                    old = self.px[i + ch]
                    self.px[i + ch] = int(color[ch] * alpha + old * (1 - alpha))

    def rect(self, x0, y0, x1, y1, color):
        for y in range(int(y0), int(y1)):
            self._span(y, x0, x1, color)

    def round_rect(self, x0, y0, x1, y1, r, color):
        r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
        for y in range(int(y0), int(y1)):
            if y < y0 + r:
                dy = y0 + r - y
                dx = r - math.sqrt(max(0, r * r - dy * dy))
                self._span(y, x0 + dx, x1 - dx, color)
            elif y >= y1 - r:
                dy = y - (y1 - r)
                dx = r - math.sqrt(max(0, r * r - dy * dy))
                self._span(y, x0 + dx, x1 - dx, color)
            else:
                self._span(y, x0, x1, color)

    def poly(self, pts, color):
        """Scanline fill of a polygon given as [(x, y), ...]."""
        ys = [p[1] for p in pts]
        for y in range(int(min(ys)), int(max(ys)) + 1):
            xs = []
            n = len(pts)
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, xs[i], xs[i + 1], color)

    def thick_line(self, x0, y0, x1, y1, w, color):
        """Round-capped thick segment, drawn as overlapping discs."""
        length = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(length / max(1, w / 4)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, w / 2, color)

    def bezier(self, p0, p1, p2, p3, w, color):
        """Cubic bezier stroke (used for the smile and the steam curls)."""
        steps = 64
        prev = None
        for i in range(steps + 1):
            t = i / steps
            mt = 1 - t
            x = (mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0]
                 + 3 * mt * t * t * p2[0] + t ** 3 * p3[0])
            y = (mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1]
                 + 3 * mt * t * t * p2[1] + t ** 3 * p3[1])
            if prev is not None:
                self.thick_line(prev[0], prev[1], x, y, w, color)
            prev = (x, y)

    def heart(self, cx, cy, s, color):
        """A little heart, s = half-width."""
        self.circle(cx - s * 0.45, cy - s * 0.25, s * 0.55, color)
        self.circle(cx + s * 0.45, cy - s * 0.25, s * 0.55, color)
        self.poly([(cx - s, cy - s * 0.1), (cx + s, cy - s * 0.1),
                   (cx, cy + s * 1.05)], color)

    def star4(self, cx, cy, r, color):
        """Four-point sparkle."""
        self.poly([(cx, cy - r), (cx + r * 0.28, cy - r * 0.28),
                   (cx + r, cy), (cx + r * 0.28, cy + r * 0.28),
                   (cx, cy + r), (cx - r * 0.28, cy + r * 0.28),
                   (cx - r, cy), (cx - r * 0.28, cy - r * 0.28)], color)


def draw():
    c = Canvas(W)
    u = S  # scale helper: all layout numbers below are in 1024-space

    # -- backdrop ------------------------------------------------------
    c.vgrad(CREAM_TOP, CREAM_BOT)
    c.circle(512 * u, 480 * u, 400 * u, PEACH)
    c.circle(512 * u, 480 * u, 400 * u, PEACH)  # solid disc
    # thin ring around the disc
    for a in range(360):
        t = math.radians(a)
        c.circle(512 * u + 408 * u * math.cos(t),
                 480 * u + 408 * u * math.sin(t), 4 * u, PEACH_RING)
    # ground shadow
    c.ellipse(512 * u, 838 * u, 300 * u, 42 * u, SHADOW)

    # -- floating decor -------------------------------------------------
    c.star4(252 * u, 300 * u, 26 * u, STAR)
    c.star4(806 * u, 296 * u, 22 * u, STAR)
    c.star4(176 * u, 640 * u, 18 * u, STAR)
    c.star4(872 * u, 700 * u, 20 * u, STAR)
    c.heart(306 * u, 236 * u, 20 * u, CORAL)
    c.heart(742 * u, 232 * u, 16 * u, CORAL)
    # coffee beans
    for bx, by, ang in ((224 * u, 822 * u, 0.5), (836 * u, 826 * u, -0.4),
                        (150 * u, 452 * u, 0.9)):
        c.ellipse(bx, by, 26 * u, 18 * u, BEAN)
        c.thick_line(bx - 16 * u * math.cos(ang), by - 16 * u * math.sin(ang),
                     bx + 16 * u * math.cos(ang), by + 16 * u * math.sin(ang),
                     5 * u, (232, 196, 158))

    # -- robot: antenna + ears ------------------------------------------
    c.thick_line(512 * u, 306 * u, 512 * u, 222 * u, 12 * u, BODY_DARK)
    c.heart(512 * u, 198 * u, 22 * u, CORAL)
    c.circle(330 * u, 430 * u, 26 * u, BODY_DARK)
    c.circle(330 * u, 430 * u, 16 * u, BODY_LIGHT)
    c.circle(694 * u, 430 * u, 26 * u, BODY_DARK)
    c.circle(694 * u, 430 * u, 16 * u, BODY_LIGHT)

    # -- robot: arms (behind body, left one waving) ----------------------
    c.thick_line(386 * u, 640 * u, 296 * u, 536 * u, 34 * u, BODY)
    c.circle(292 * u, 528 * u, 26 * u, BODY)          # waving hand
    c.thick_line(638 * u, 640 * u, 716 * u, 612 * u, 34 * u, BODY)

    # -- robot: feet ------------------------------------------------------
    c.round_rect(404 * u, 772 * u, 494 * u, 822 * u, 20 * u, BODY_DARK)
    c.round_rect(530 * u, 772 * u, 620 * u, 822 * u, 20 * u, BODY_DARK)

    # -- robot: body + belly ----------------------------------------------
    c.round_rect(372 * u, 556 * u, 652 * u, 792 * u, 64 * u, BODY)
    c.round_rect(372 * u, 556 * u, 652 * u, 600 * u, 40 * u, BODY_LIGHT)
    c.round_rect(412 * u, 606 * u, 612 * u, 752 * u, 44 * u, BELLY)
    c.heart(512 * u, 682 * u, 26 * u, CORAL)

    # -- robot: head --------------------------------------------------------
    c.round_rect(342 * u, 300 * u, 682 * u, 566 * u, 88 * u, BODY)
    c.round_rect(342 * u, 300 * u, 682 * u, 344 * u, 44 * u, BODY_LIGHT)
    # face
    c.ellipse(448 * u, 442 * u, 34 * u, 44 * u, INK)
    c.ellipse(576 * u, 442 * u, 34 * u, 44 * u, INK)
    c.circle(438 * u, 426 * u, 11 * u, WHITE)
    c.circle(566 * u, 426 * u, 11 * u, WHITE)
    c.circle(458 * u, 452 * u, 5 * u, WHITE)
    c.circle(586 * u, 452 * u, 5 * u, WHITE)
    c.bezier((482 * u, 498 * u), (494 * u, 520 * u), (530 * u, 520 * u),
             (542 * u, 498 * u), 10 * u, INK)
    c.ellipse_alpha(398 * u, 506 * u, 34 * u, 20 * u, (255, 120, 110), 0.65)
    c.ellipse_alpha(626 * u, 506 * u, 34 * u, 20 * u, (255, 120, 110), 0.65)

    # -- the coffee cup, held up in the right hand -------------------------
    # steam curls rising from the cup, ending in a tiny heart
    c.bezier((742 * u, 596 * u), (716 * u, 552 * u), (768 * u, 532 * u),
             (742 * u, 492 * u), 9 * u, (255, 255, 255))
    c.bezier((792 * u, 596 * u), (818 * u, 552 * u), (766 * u, 532 * u),
             (792 * u, 492 * u), 9 * u, (255, 255, 255))
    c.heart(767 * u, 458 * u, 18 * u, CORAL)
    # saucer
    c.ellipse(766 * u, 706 * u, 76 * u, 16 * u, WHITE)
    c.ellipse(766 * u, 702 * u, 76 * u, 14 * u, (238, 226, 208))
    # cup body
    c.round_rect(706 * u, 600 * u, 826 * u, 702 * u, 18 * u, WHITE)
    c.round_rect(706 * u, 600 * u, 826 * u, 640 * u, 18 * u, CORAL)
    # handle (terracotta so it reads against the peach backdrop)
    c.thick_line(826 * u, 626 * u, 858 * u, 626 * u, 13 * u, CORAL_DARK)
    c.thick_line(858 * u, 626 * u, 858 * u, 674 * u, 13 * u, CORAL_DARK)
    c.thick_line(858 * u, 674 * u, 826 * u, 674 * u, 13 * u, CORAL_DARK)
    # coffee + latte heart on top
    c.ellipse(766 * u, 602 * u, 52 * u, 10 * u, COFFEE)
    c.heart(766 * u, 600 * u, 12 * u, LATTE)
    # fingers curled around the cup
    c.circle(712 * u, 640 * u, 14 * u, BODY_DARK)
    c.circle(712 * u, 668 * u, 14 * u, BODY_DARK)

    return c


def downsample(c):
    """2x2 box average from the working canvas to OUT x OUT."""
    out = bytearray(OUT * OUT * 3)
    src = c.px
    sw = c.w
    for y in range(OUT):
        for x in range(OUT):
            sx, sy = x * S, y * S
            di = (y * OUT + x) * 3
            for ch in range(3):
                s = (src[((sy * sw + sx) * 3) + ch]
                     + src[((sy * sw + sx + 1) * 3) + ch]
                     + src[(((sy + 1) * sw + sx) * 3) + ch]
                     + src[(((sy + 1) * sw + sx + 1) * 3) + ch])
                out[di + ch] = (s + 2) // 4
    return out


def png_bytes(rgb):
    """Encode RGB bytes as a PNG (filter 0 per row, zlib level 9)."""
    raw = bytearray()
    stride = OUT * 3
    for y in range(OUT):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", OUT, OUT, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", comp) + chunk(b"IEND", b""))


def main():
    canvas = draw()
    data = png_bytes(downsample(canvas))
    dest = "/output/entry.png" if os.path.isdir("/output") else "entry.png"
    with open(dest, "wb") as f:
        f.write(data)
    print(f"wrote {dest}: {OUT}x{OUT}, {len(data)} bytes")


if __name__ == "__main__":
    main()
