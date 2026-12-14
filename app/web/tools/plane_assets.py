"""Draw the assistant, Flower the paper plane, and all its animations — original artwork made by this script, part of
InfraFlow AI and under the same terms (no third-party art, usable commercially).

    python web/tools/plane_assets.py            # every animation → infraflow/pet/*.mp4, avatar.png, web/src/pet/manifest.json
    python web/tools/plane_assets.py --stills   # a contact sheet of key frames (/tmp/plane_sheet.png) to look at first

Format ("stacked alpha", as web/src/pet/player.js plays it): an H.264 MP4 twice as tall as the picture — colour on top,
transparency below — drawn into one transparent WebGL canvas, in every browser including Safari/iOS.
The plane faces left (the app mirrors it); it hovers above a ground line at FEET of the picture height.
"""
import hashlib
import json
import math
import pathlib
import subprocess
import sys

import cv2
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE.parent
OUT = WEB.parent / "infraflow" / "pet"
W, H, FPS = 336, 264, 24
GROUND = 248                       # FEET = 0.94
CX, CY = 168, 178                  # the plane's centre when hovering


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


OUTLINE, WING, FARW, KEEL, CREASE = rgb("2B2F6B"), rgb("FBFBFF"), rgb("C3C9F4"), rgb("DCE0FA"), rgb("B7BDEE")
PURPLE, BLUE, EYE, TONGUE, BLUSH = rgb("6C5CE7"), rgb("3D8BFF"), rgb("23264F"), rgb("FF7A9A"), rgb("FFC0D0")
GOLD, PINK, SKY, MINT, CORAL, WHITE, SHADOW = rgb("FFC93C"), rgb("FF5C8A"), rgb("74C0FC"), rgb("38D9A9"), rgb("FF8A5B"), rgb("FFFFFF"), rgb("1E2150")


# ---------------------------------------------------------------- drawing
class Frame:
    def __init__(self):
        self.c = np.empty((H, W, 3), np.uint8)
        self.c[:] = OUTLINE                       # under transparent pixels: the outline colour, so edges never fringe light
        self.a = np.zeros((H, W), np.uint8)

    @staticmethod
    def _p(pts):
        return [np.round(np.asarray(pts, np.float64) * 16).astype(np.int32).reshape(-1, 1, 2)]

    def poly(self, pts, fill=None, line=OUTLINE, width=3, alpha=255, closed=True):
        p = self._p(pts)
        width = int(width + 0.5)
        if fill is not None:
            cv2.fillPoly(self.c, p, fill, cv2.LINE_AA, 4)
            cv2.fillPoly(self.a, p, alpha, cv2.LINE_AA, 4)
        if line is not None and width:
            cv2.polylines(self.c, p, closed, line, width, cv2.LINE_AA, 4)
            cv2.polylines(self.a, p, closed, 255, width, cv2.LINE_AA, 4)

    def line(self, pts, color=OUTLINE, width=3):
        self.poly(pts, None, color, width, closed=False)

    def ellipse(self, c, rx, ry, fill=None, line=OUTLINE, width=3, ang=0, alpha=255):
        n = 40
        pts = [(c[0] + rx * math.cos(2 * math.pi * i / n) * math.cos(math.radians(ang)) - ry * math.sin(2 * math.pi * i / n) * math.sin(math.radians(ang)),
                c[1] + rx * math.cos(2 * math.pi * i / n) * math.sin(math.radians(ang)) + ry * math.sin(2 * math.pi * i / n) * math.cos(math.radians(ang)))
               for i in range(n)]
        self.poly(pts, fill, line, width, alpha)

    def out(self) -> np.ndarray:
        """colour on top, transparency below (3 channels each)."""
        return np.vstack([self.c, np.repeat(self.a[:, :, None], 3, axis=2)])


def lerp(a, b, k):
    return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)


def arc(c, rx, ry, a0, a1, n=14):
    return [(c[0] + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)), c[1] + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


# ---------------------------------------------------------------- the plane
N, T1, F, K, T2, F2 = (-92, 12), (76, -76), (70, 6), (62, 44), (94, -52), (80, 2)
EYES = ((4, -19), (32, -23))
MOUTH = (19, -6)
BLUSH_AT = ((-9, -7), (45, -14))


def pose(**k):
    p = {"dx": 0, "dy": 0, "ang": 0, "sx": 1, "sy": 1, "flip": 1, "wing": 0, "eyes": "open", "look": (0, 0), "mouth": "smile", "blush": 0.6,
         "fx": None, "back": None, "shadow": True}
    p.update(k)
    return p


def transformer(p):
    a = math.radians(p["ang"])
    ca, sa = math.cos(a), math.sin(a)
    sx, sy = p["sx"] * p["flip"], p["sy"]
    ox, oy = CX + p["dx"], CY + p["dy"]

    def T(pts):
        if isinstance(pts, tuple):
            pts = [pts]
        return [(ox + (x * sx) * ca - (y * sy) * sa, oy + (x * sx) * sa + (y * sy) * ca) for x, y in pts]
    return T


def draw_plane(fr: Frame, p):
    T = transformer(p)
    if p["shadow"]:
        bottom = max(y for _, y in T([N, K, F, T1]))
        k = max(0.3, min(1.0, 1 - (GROUND - bottom) / 200))
        fr.ellipse((CX + p["dx"], GROUND - 3), 74 * k, 7 * k, SHADOW, None, 0, alpha=int(70 * k))
    if p["back"]:
        p["back"](fr, T, p)
    w = p["wing"]
    t1, t2 = (T1[0], T1[1] + w * 18), (T2[0], T2[1] + w * 12)
    fr.poly(T([N, t2, F2]), FARW)                                  # far wing, behind
    fr.poly(T([N, F, K]), KEEL)                                    # keel
    fr.poly(T([N, t1, F]), WING)                                   # near wing
    fr.poly(T([t1, F, lerp(F, N, 0.10), lerp(t1, N, 0.10)]), PURPLE, None, 0)        # the brand stripe along the trailing edge
    fr.poly(T([lerp(t1, N, 0.10), lerp(F, N, 0.10), lerp(F, N, 0.16), lerp(t1, N, 0.16)]), BLUE, None, 0)
    fr.line(T([lerp(N, F, 0.08), lerp(F, K, 0.45)]), CREASE, 2)                        # the fold on the keel
    fr.poly(T([N, t1, F]), None)                                   # outline again over the stripe
    face(fr, T, p)
    if p["fx"]:
        p["fx"](fr, T, p)


def face(fr, T, p):
    if abs(p["flip"]) < 0.25:                                      # edge-on during a turn: no face
        return
    s = abs(p["sx"] * p["flip"])
    lx, ly = p["look"]
    if p["blush"]:
        for c in BLUSH_AT:
            (x, y), = T(c)
            fr.ellipse((x, y), 7.5 * s, 4.2, BLUSH, None, 0, ang=p["ang"])
    for i, c in enumerate(EYES):
        (x, y), = T(c)
        e = p["eyes"]
        if e in ("open", "wide"):
            if e == "wide":
                fr.ellipse((x, y), 9 * s, 11.5, WHITE, OUTLINE, 2.5, ang=p["ang"])
                fr.ellipse((x + lx, y + ly + 1), 4.6 * s, 5.8, EYE, None, 0)
                fr.ellipse((x + lx - 1.6, y + ly - 1.4), 1.6, 1.6, WHITE, None, 0)
            else:
                fr.ellipse((x + lx * 0.6, y + ly * 0.6), 6.6 * s, 9, EYE, None, 0, ang=p["ang"])
                fr.ellipse((x + lx * 0.6 - 2, y + ly * 0.6 - 3.4), 2.4, 2.4, WHITE, None, 0)
                fr.ellipse((x + lx * 0.6 + 2.2, y + ly * 0.6 + 3.4), 1.1, 1.1, WHITE, None, 0)
        elif e == "half":
            fr.ellipse((x + lx * 0.6, y + 2.5), 6.6 * s, 4.6, EYE, None, 0, ang=p["ang"])
            fr.line([(x - 8 * s, y - 1), (x + 8 * s, y - 1)], OUTLINE, 3)
        elif e == "closed":                                        # sleeping / blinking: a gentle downward curve
            fr.line(arc((x, y), 7 * s, 4, 10, 170), OUTLINE, 3.5)
        elif e == "happy":                                         # ^ ^
            fr.line(arc((x, y + 3), 7 * s, 6.5, 200, 340), OUTLINE, 3.5)
        elif e == "squeeze":                                       # > <
            d = 1 if i == 0 else -1
            fr.line([(x - 6 * s * d, y - 6), (x + 5 * s * d, y), (x - 6 * s * d, y + 6)], OUTLINE, 3.5)
        elif e == "spiral":
            pts = [(x + (0.8 + 0.42 * k) * math.cos(k * 0.55 + p.get("spin", 0)) * s, y + (0.8 + 0.42 * k) * math.sin(k * 0.55 + p.get("spin", 0)))
                   for k in range(18)]
            fr.line(pts, OUTLINE, 2)
        elif e == "down":
            fr.ellipse((x, y + 3), 6.6 * s, 6.5, EYE, None, 0)
            fr.ellipse((x - 2, y + 1), 1.8, 1.8, WHITE, None, 0)
    (mx, my), = T(MOUTH)
    m = p["mouth"]
    if m == "smile":
        fr.line(arc((mx, my - 2.5), 6 * s, 5, 20, 160), OUTLINE, 3.5)
    elif m == "big":
        fr.poly(arc((mx, my - 1.5), 8 * s, 8.5, 0, 180) + [(mx + 8 * s, my - 1.5)], EYE, OUTLINE, 2)
        fr.ellipse((mx, my + 4), 4 * s, 2.6, TONGUE, None, 0)
    elif m == "open":
        fr.ellipse((mx, my + 1), 5 * s, 6, EYE, None, 0)
        fr.ellipse((mx, my + 3.6), 3 * s, 2, TONGUE, None, 0)
    elif m == "o":
        fr.ellipse((mx, my + 1), 3.4 * s, 4.2, EYE, None, 0)
    elif m == "yawn":
        fr.ellipse((mx, my + 2), 6.5 * s, 8.5, EYE, None, 0)
        fr.ellipse((mx, my + 6), 3.8 * s, 2.6, TONGUE, None, 0)
    elif m == "flat":
        fr.line([(mx - 5 * s, my + 1), (mx + 5 * s, my + 1)], OUTLINE, 3.5)
    elif m == "wavy":
        fr.line([(mx - 7 * s + i * 1.1 * s, my + 2 * math.sin(i * 1.3)) for i in range(14)], OUTLINE, 3)
    elif m == "cat":                                               # :3
        fr.line(arc((mx - 3.2 * s, my - 1.5), 3.2 * s, 3.4, 0, 180, 8), OUTLINE, 3)
        fr.line(arc((mx + 3.2 * s, my - 1.5), 3.2 * s, 3.4, 0, 180, 8), OUTLINE, 3)


# ---------------------------------------------------------------- little things around it
FXS = 1.6                          # size of the little things around the plane


def star(fr, c, r, rot=0, color=GOLD):
    r *= FXS
    pts = [(c[0] + (r if i % 2 == 0 else r * 0.45) * math.cos(math.radians(rot - 90 + i * 36)),
            c[1] + (r if i % 2 == 0 else r * 0.45) * math.sin(math.radians(rot - 90 + i * 36))) for i in range(10)]
    fr.poly(pts, color, OUTLINE, 2)


def heart(fr, c, s, color=PINK):
    s *= FXS * 7
    pts = [(c[0] + s * 16 * math.sin(t) ** 3 / 16, c[1] - s * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 16)
           for t in np.linspace(0, 2 * math.pi, 36, endpoint=False)]
    fr.poly(pts, color, OUTLINE, 2)


def sparkle(fr, c, s, color=GOLD):
    s *= FXS
    pts = []
    for i in range(8):
        r = s if i % 2 == 0 else s * 0.28
        a = math.radians(i * 45)
        pts.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
    fr.poly(pts, color, None, 0)


def note(fr, c, s, color=PURPLE):
    s *= FXS
    x, y = c
    fr.ellipse((x, y), 4.2 * s, 3.2 * s, color, OUTLINE, 2, ang=-20)
    fr.line([(x + 3.6 * s, y - 1 * s), (x + 3.6 * s, y - 15 * s), (x + 9 * s, y - 11 * s)], OUTLINE, 2)


def drop(fr, c, s, color=SKY):
    s *= FXS
    x, y = c
    pts = [(x, y - 7 * s)] + arc((x, y), 4.5 * s, 4.5 * s, -30, 210, 16)[::-1]
    fr.poly(pts, color, OUTLINE, 2)


def puff(fr, c, s, alpha=255):
    x, y = c
    for dx, dy, r in ((-6, 0, 6), (0, -4, 7), (7, 0, 6), (1, 3, 6)):
        fr.ellipse((x + dx * s, y + dy * s), r * s, r * s, WHITE, OUTLINE, 2, alpha=alpha)
    for dx, dy, r in ((-6, 0, 4.6), (0, -4, 5.6), (7, 0, 4.6), (1, 3, 4.6)):
        fr.ellipse((x + dx * s, y + dy * s), r * s, r * s, WHITE, None, 0, alpha=alpha)


def speed(fr, x, y, n=3, length=26, gap=10):
    for i in range(n):
        fr.line([(x + i * 4, y + (i - (n - 1) / 2) * gap), (x + i * 4 + length - i * 6, y + (i - (n - 1) / 2) * gap)], CREASE, 3)


def paper(fr, c, ang=0, s=1.0, lines=True):
    x, y = c
    a = math.radians(ang)
    pts = [(-9, -12), (9, -12), (9, 12), (-9, 12)]
    rot = [(x + (px * math.cos(a) - py * math.sin(a)) * s, y + (px * math.sin(a) + py * math.cos(a)) * s) for px, py in pts]
    fr.poly(rot, WHITE, OUTLINE, 2)
    if lines:
        for k in (-5, 0, 5):
            l = [(-5, k), (5, k)]
            fr.line([(x + (px * math.cos(a) - py * math.sin(a)) * s, y + (px * math.sin(a) + py * math.cos(a)) * s) for px, py in l], CREASE, 2)


def bubble(fr, c, r):
    fr.ellipse(c, r, r * 0.8, WHITE, OUTLINE, 2)


def snowflake(fr, c, s, rot=0):
    for i in range(3):
        a = math.radians(rot + i * 60)
        fr.line([(c[0] - s * math.cos(a), c[1] - s * math.sin(a)), (c[0] + s * math.cos(a), c[1] + s * math.sin(a))], SKY, 2)


def confetti(fr, t, origin, n=16, seed=3):
    rng = np.random.default_rng(seed)
    colors = (GOLD, PINK, SKY, MINT, PURPLE, CORAL)
    for i in range(n):
        ang = rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
        v = rng.uniform(90, 170)
        x = origin[0] + math.cos(ang) * v * t
        y = origin[1] + math.sin(ang) * v * t + 160 * t * t
        if not (-10 < x < W + 10 and -10 < y < GROUND):
            continue
        rot = rng.uniform(0, 360) + 500 * t
        a = math.radians(rot)
        w, h = 6, 3.2
        fr.poly([(x + w * math.cos(a) - h * math.sin(a), y + w * math.sin(a) + h * math.cos(a)),
                 (x - w * math.cos(a) - h * math.sin(a), y - w * math.sin(a) + h * math.cos(a)),
                 (x - w * math.cos(a) + h * math.sin(a), y - w * math.sin(a) - h * math.cos(a)),
                 (x + w * math.cos(a) + h * math.sin(a), y + w * math.sin(a) - h * math.cos(a))], colors[i % 6], None, 0)


# ---------------------------------------------------------------- timing helpers
def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def win(t, a, b):
    return smooth((t - a) / (b - a)) if b > a else float(t >= a)


def bump(t, a, b):
    """0 → 1 → 0 between a and b."""
    if t <= a or t >= b:
        return 0.0
    return math.sin(math.pi * (t - a) / (b - a))


def blink(t, at):
    return any(a <= t < a + 0.14 for a in at)


def hover(t, amp=3.5, per=2.0, tilt=1.6, tper=3.0, flap=0.12, fper=1.0):
    return {"dy": amp * math.sin(2 * math.pi * t / per), "ang": tilt * math.sin(2 * math.pi * t / tper), "wing": flap * math.sin(2 * math.pi * t / fper)}


def ground_dy():
    return GROUND - 4 - (CY + K[1])                              # resting on the ground: keel just above the line


# ---------------------------------------------------------------- the animations: name → (role, seconds, pose(t))
def idle(t):
    return pose(**hover(t), eyes="closed" if blink(t, (1.4, 4.3)) else "open")


def look_around(t):
    h = hover(t)
    look = (-4 * bump(t, 0.2, 1.3), 0) if t < 1.3 else (4 * bump(t, 1.4, 2.4), 0)
    flip = math.cos(math.pi * win(t, 2.6, 3.4))
    return pose(**h, look=look, flip=flip, eyes="closed" if blink(t, (1.32,)) else "open", sx=1 + 0.04 * bump(t, 2.6, 3.4))


def dragged(t):
    return pose(dy=-6, ang=8 * math.sin(2 * math.pi * t / 1.0), wing=0.7 * math.sin(2 * math.pi * t / 0.25), eyes="wide",
                look=(0, -1), mouth="o", blush=0.8,
                fx=lambda fr, T, p: [drop(fr, T((-30, -50))[0], 0.8)] if (t % 1.0) < 0.6 else None)


def click_hop(t):
    j = bump(t, 0.25, 1.05)
    squash = 0.18 * bump(t, 0.0, 0.25) + 0.14 * bump(t, 1.05, 1.35)
    return pose(dy=-48 * j + squash * 20, sx=1 + squash, sy=1 - squash, ang=6 * j, wing=-0.6 * j, eyes="happy", mouth="big",
                fx=lambda fr, T, p: [sparkle(fr, (CX - 70 + 10 * i, CY - 70 - 30 * j + 8 * i), 7 * j) for i in range(2)] if j > 0.2 else None)


def click_wave(t):
    h = hover(t)
    wave = math.sin(2 * math.pi * t / 0.45) * win(t, 0.1, 0.3) * (1 - win(t, 1.5, 1.8))
    return pose(**{**h, "wing": -0.55 + 0.6 * wave if 0.1 < t < 1.8 else h["wing"]}, eyes="happy" if 0.2 < t < 1.6 else "open", mouth="big",
                fx=lambda fr, T, p: sparkle(fr, T((70, -90))[0], 8 * bump(t, 0.3, 1.6)) if 0.3 < t < 1.6 else None)


def click_giggle(t):
    w = bump(t, 0.05, 1.8)
    return pose(dy=-4 * abs(math.sin(2 * math.pi * t / 0.3)) * w, ang=7 * math.sin(2 * math.pi * t / 0.3) * w, eyes="happy", mouth="big", blush=1,
                fx=lambda fr, T, p: [note(fr, (CX - 60 + 30 * i, CY - 70 - 20 * w - 6 * i), 0.7 * w, (PINK, PURPLE)[i % 2]) for i in range(2)] if w > 0.3 else None)


def click_shy(t):
    s = bump(t, 0.05, 1.9)
    return pose(dx=6 * s, ang=-10 * s, sx=1 - 0.05 * s, wing=-0.5 * s, eyes="down" if s > 0.3 else "open", mouth="wavy", blush=1.0,
                fx=lambda fr, T, p: [heart(fr, (CX + 50 + 8 * i, CY - 72 - 18 * s - 10 * i), 0.9 * s) for i in range(2)] if s > 0.25 else None)


def bump_dizzy(t):
    hit = bump(t, 0.0, 0.35)
    wob = math.sin(2 * math.pi * t / 0.7) * (1 - win(t, 1.8, 2.8))
    p = pose(dy=ground_dy() * 0.4 * (1 - win(t, 1.6, 2.6)) + 8 * hit, sx=1 + 0.15 * hit, sy=1 - 0.15 * hit, ang=-12 * wob, eyes="spiral",
             mouth="wavy", fx=lambda fr, T, p: [star(fr, (CX + 46 * math.cos(2 * math.pi * (t / 0.9 + i / 3)), CY - 74 + 10 * math.sin(2 * math.pi * (t / 0.9 + i / 3))),
                                                       7, 40 * t) for i in range(3)] if t < 2.4 else None)
    p["spin"] = t * 9
    if t > 2.5:
        p.update(eyes="open", mouth="flat")
    return p


def glide(t):
    return pose(dy=-4 + 2 * math.sin(2 * math.pi * t / 1.0), ang=-4, wing=-0.2, mouth="smile", look=(-3, 0),
                fx=lambda fr, T, p: speed(fr, CX + 104, CY - 14, 3, 30) if 0.4 < t < 3.4 else None)


def hop_along(t):
    j = abs(math.sin(math.pi * t / 0.5)) * win(t, 0.2, 0.35) * (1 - win(t, 2.6, 2.8))
    return pose(dy=-18 * j, ang=5 * j, wing=-0.4 * j, eyes="happy" if j > 0.6 else "open", mouth="big" if j > 0.6 else "smile")


def swoop(t):
    k = win(t, 0.6, 2.4)
    return pose(dy=26 * math.sin(math.pi * k), ang=-14 * math.cos(math.pi * k) * bump(t, 0.5, 2.5), wing=-0.3, eyes="open", mouth="big", look=(-3, 0),
                fx=lambda fr, T, p: speed(fr, CX + 106, CY - 10 + 26 * math.sin(math.pi * k), 3, 40) if 0.7 < t < 2.4 else None)


def thinking(t):
    h = hover(t, amp=2, per=2.0)

    def fx(fr, T, p):
        bubble(fr, (CX + 72, CY - 70), 6)
        bubble(fr, (CX + 86, CY - 92), 9)
        fr.ellipse((CX + 108, CY - 130), 38, 24, WHITE, OUTLINE, 2)
        for i in range(3):
            up = 3 * max(0.0, math.sin(2 * math.pi * (t / 1.2 - i * 0.18)))
            fr.ellipse((CX + 94 + i * 14, CY - 130 - up), 4, 4, PURPLE if i == 1 else BLUE, None, 0)
    return pose(**{**h, "ang": 6 + h["ang"]}, look=(3, -3), eyes="closed" if blink(t, (2.9,)) else "open", mouth="o", fx=fx)


def busy(t):
    tap = abs(math.sin(math.pi * t / 0.4)) * win(t, 0.2, 0.4) * (1 - win(t, 3.4, 3.7))

    def back(fr, T, p):
        paper(fr, (CX - 106, GROUND - 16), -8, 1.2)
    def fx(fr, T, p):
        n = int((t - 0.2) / 0.8)
        for i in range(max(0, min(n, 4))):
            sparkle(fr, (CX - 120 + i * 9, CY - 64 - i * 6), 6, (MINT, GOLD)[i % 2])
    return pose(dx=-6, dy=10 * tap, ang=-14 * tap, eyes="squeeze" if tap > 0.8 else "open", look=(-3, 2), mouth="flat" if tap > 0.5 else "smile",
                back=back, fx=fx)


def filing(t):
    h = hover(t, amp=2)

    def back(fr, T, p):
        n = min(5, int(t / 0.7))
        for i in range(n):
            paper(fr, (CX + 118, GROUND - 8 - i * 5), 90 + (i % 2) * 3, 1.0, False)
        k = (t % 0.7) / 0.7
        if t < 3.5 and n < 6:
            x, y = lerp((CX - 40, CY - 80), (CX + 118, GROUND - 10 - n * 5), smooth(k))
            paper(fr, (x, y - 30 * math.sin(math.pi * k)), 360 * k, 1.0)
    return pose(**h, look=(4, 2), eyes="happy" if (t % 0.7) > 0.55 else "open", back=back)


def waiting(t):
    tap = abs(math.sin(2 * math.pi * t / 0.9))

    def fx(fr, T, p):
        c = (CX + 4, CY - 92)
        fr.ellipse(c, 16, 16, WHITE, OUTLINE, 2)
        a = 2 * math.pi * t / 4.0 - math.pi / 2
        fr.line([c, (c[0] + 11 * math.cos(a), c[1] + 11 * math.sin(a))], OUTLINE, 2)
        fr.line([c, (c[0] + 7 * math.cos(a / 12 - 1), c[1] + 7 * math.sin(a / 12 - 1))], OUTLINE, 3)
    return pose(dy=-3 * tap, ang=2 * math.sin(2 * math.pi * t / 1.8), look=(3 * math.sin(2 * math.pi * t / 2.0), -2), mouth="flat", fx=fx)


def celebrate(t):
    k = win(t, 0.2, 1.5)
    r = 44

    def fx(fr, T, p):
        if t > 1.2:
            confetti(fr, t - 1.2, (CX, CY - 60), 22)
    loop = 360 * k
    return pose(dx=-r * math.sin(math.radians(loop)), dy=-r * (1 - math.cos(math.radians(loop))), ang=loop, eyes="happy", mouth="big", wing=-0.3,
                fx=fx, shadow=True)


def sigh(t):
    d = win(t, 0.2, 0.9) * (1 - win(t, 1.9, 2.4))

    def fx(fr, T, p):
        if d > 0.3:
            drop(fr, T((-20, -50))[0], 0.9)
        if 0.6 < t < 1.8:
            k = (t - 0.6) / 1.2
            puff(fr, (CX - 120 - 20 * k, CY - 4 - 10 * k), 0.6 + 0.5 * k)
    return pose(dy=14 * d, ang=-12 * d, wing=0.4 * d, eyes="half" if d > 0.3 else "open", mouth="wavy", fx=fx, blush=0.2)


def chat_screen(t):
    h = hover(t)
    talk = int(t * 7) % 2 == 0 and t < 2.6
    return pose(**h, mouth="open" if talk else "smile", eyes="closed" if blink(t, (1.8,)) else "open", look=(-2, 0),
                fx=lambda fr, T, p: [fr.line(arc((CX - 112, CY - 26), 8 + 7 * i, 10 + 7 * i, 140, 220, 8), CREASE, 3) for i in range(2)] if talk else None)


def chat_daydream(t):
    h = hover(t, amp=4, per=3.0)
    return pose(**h, eyes="half", look=(3, -3), mouth="cat" if int(t * 3) % 2 else "smile", blush=1,
                fx=lambda fr, T, p: [sparkle(fr, (CX + 40 + 30 * math.sin(t + i * 2), CY - 80 - ((t * 25 + i * 30) % 70)), 6, (GOLD, PINK, SKY)[i]) for i in range(3)])


def sleep_start(t):
    k = win(t, 0.2, 1.8)
    return pose(dy=ground_dy() * k + 2 * math.sin(2 * math.pi * t / 2.0) * (1 - k), ang=-3 * k, wing=0.3 * k,
                eyes="closed" if t > 1.5 else ("half" if t > 0.6 else "open"), mouth="yawn" if 0.4 < t < 1.3 else "smile", blush=0.4)


def sleep_loop(t):
    b = math.sin(2 * math.pi * t / 3.0)
    return pose(dy=ground_dy() - 1.2 * b, sy=1 + 0.02 * b, sx=1 - 0.01 * b, ang=-3, wing=0.3 + 0.05 * b, eyes="closed", mouth="o", blush=0.4)


def sleep_end(t):
    k = win(t, 1.0, 2.2)
    st = bump(t, 0.4, 1.2)
    return pose(dy=ground_dy() * (1 - k) - 6 * st, ang=-3 * (1 - k) + 6 * st, wing=0.3 * (1 - k) - 0.7 * st, sx=1 + 0.05 * st, sy=1 + 0.06 * st,
                eyes="closed" if t < 0.35 else ("squeeze" if st > 0.5 else "open"), mouth="yawn" if st > 0.4 else "smile")


def bow(t):
    b = bump(t, 0.3, 1.6)
    h = hover(t)
    return pose(dy=h["dy"] + 6 * b, ang=-22 * b, wing=-0.4 * bump(t, 1.4, 2.2), eyes="happy" if b > 0.4 else "open", mouth="big" if t > 1.4 else "smile",
                fx=lambda fr, T, p: sparkle(fr, (CX - 90, CY - 50), 8 * bump(t, 1.3, 2.3)) if t > 1.3 else None)


def twirl(t):
    k = win(t, 0.2, 1.6)
    return pose(dy=-12 * bump(t, 0.1, 1.8), ang=360 * k, eyes="happy", mouth="big",
                fx=lambda fr, T, p: [sparkle(fr, (CX + 70 * math.cos(2 * math.pi * (k + i / 4)), CY - 10 + 40 * math.sin(2 * math.pi * (k + i / 4))), 6) for i in range(4)] if 0.3 < t < 1.7 else None)


def stretch(t):
    s = bump(t, 0.3, 2.2)
    return pose(dy=-8 * s, sx=1 + 0.08 * s, sy=1 - 0.04 * s, wing=-0.9 * s, ang=4 * s, eyes="squeeze" if s > 0.6 else "open", mouth="yawn" if s > 0.6 else "smile")


def yawn(t):
    y = bump(t, 0.3, 2.0)
    return pose(**hover(t), sy=1 + 0.05 * y, eyes="squeeze" if y > 0.5 else "half" if y > 0.2 else "open", mouth="yawn" if y > 0.3 else "smile",
                fx=lambda fr, T, p: drop(fr, T((40, -30))[0], 0.6) if 1.6 < t < 2.4 else None)


def notes(t):
    h = hover(t, amp=4, per=1.5, tilt=5, tper=1.5)
    return pose(**h, eyes="happy", mouth="o" if int(t * 3) % 2 else "smile",
                fx=lambda fr, T, p: [note(fr, (CX - 70 + 40 * i + 8 * math.sin(t * 3 + i), CY - 60 - ((t * 30 + i * 25) % 60)), 0.8, (PURPLE, BLUE, PINK)[i]) for i in range(3)])


def startled(t):
    j = bump(t, 0.05, 0.6)
    return pose(dy=-30 * j, sx=1 - 0.06 * j, sy=1 + 0.1 * j, wing=-0.8 * j, eyes="wide", mouth="o" if t < 1.0 else "smile",
                fx=lambda fr, T, p: (fr.poly([(CX + 60, CY - 120), (CX + 70, CY - 120), (CX + 67, CY - 92), (CX + 63, CY - 92)], CORAL, OUTLINE, 2),
                                     fr.ellipse((CX + 65, CY - 84), 3.4, 3.4, CORAL, OUTLINE, 2)) if 0.05 < t < 1.1 else None)


def loop_the_loop(t):
    k = win(t, 0.3, 2.3)
    r = 50
    trail = [(CX - r * math.sin(2 * math.pi * q), CY - r * (1 - math.cos(2 * math.pi * q))) for q in np.linspace(max(0, k - 0.35), k, 12)]

    def back(fr, T, p):
        if 0.05 < k < 0.999 and len(trail) > 1:
            fr.line(trail, CREASE, 4)
    return pose(dx=-r * math.sin(2 * math.pi * k), dy=-r * (1 - math.cos(2 * math.pi * k)), ang=360 * k, eyes="happy", mouth="big", back=back)


def heart_trail(t):
    k = win(t, 0.3, 2.6)
    back_home = win(t, 2.7, 3.3)
    q = 2 * math.pi * k
    hx = lambda u: 3.6 * 16 * math.sin(u) ** 3                                                              # noqa: E731
    hy = lambda u: -3.6 * (13 * math.cos(u) - 5 * math.cos(2 * u) - 2 * math.cos(3 * u) - math.cos(4 * u)) - 58   # noqa: E731
    pts = [(CX + hx(u), CY + hy(u)) for u in np.linspace(0, q, max(2, int(70 * k)))]

    def back(fr, T, p):
        if len(pts) > 1 and t < 3.0:
            fr.line(pts, PINK, 4)
        if t > 2.6:
            heart(fr, (CX, CY - 70 - 10 * win(t, 2.6, 3.8)), 1.3 * bump(t, 2.6, 3.8) + 0.01)
    dx, dy = hx(q), hy(q)
    vx, vy = hx(q + 0.02) - dx, hy(q + 0.02) - dy
    if vx > 0:                                     # flying right: turn round rather than upside down
        flip, ang = -1, math.degrees(math.atan2(vy, vx))
    else:
        flip, ang = 1, math.degrees(math.atan2(-vy, -vx))
    sc = 0.5 + 0.5 * back_home if t > 2.6 else (0.5 + 0.5 * (1 - win(t, 0.0, 0.3)))
    if t > 2.6:
        dx, dy, ang, flip = dx * (1 - back_home), dy * (1 - back_home), 0, 1
    return pose(dx=dx, dy=dy, ang=ang, flip=flip, sx=sc, sy=sc, eyes="happy", mouth="big", blush=1, back=back)


def bloom(t):
    """Flower lives up to its name: a flower grows out of a fold."""
    g = win(t, 0.6, 1.8)
    h = hover(t)

    def fx(fr, T, p):
        if g <= 0:
            return
        (bx, by), = T((40, -40))
        top = (bx + 4, by - 34 * g)
        fr.line([(bx, by), (bx + 3, by - 17 * g), top], MINT, 3)
        fr.ellipse((bx + 6, by - 16 * g), 6 * g, 3 * g, MINT, OUTLINE, 2, ang=-30)
        for i in range(5):
            a = 2 * math.pi * i / 5 + t
            fr.ellipse((top[0] + 7 * g * math.cos(a), top[1] + 7 * g * math.sin(a)), 5.5 * g, 5.5 * g, PINK, OUTLINE, 2)
        fr.ellipse(top, 4.5 * g, 4.5 * g, GOLD, OUTLINE, 2)
    return pose(**h, eyes="happy" if g > 0.5 else "open", look=(3, -3), mouth="big" if g > 0.5 else "o", blush=1, fx=fx)


def coffee(t):
    k = win(t, 0.2, 0.8) * (1 - win(t, 3.0, 3.4))
    dip = bump(t, 1.0, 1.8)

    def back(fr, T, p):
        if k <= 0:
            return
        x, y = CX - 100, GROUND - 12 + 40 * (1 - k)
        fr.poly([(x - 13, y - 18), (x + 13, y - 18), (x + 10, y + 8), (x - 10, y + 8)], CORAL, OUTLINE, 2)
        fr.ellipse((x + 15, y - 6), 5, 7, None, OUTLINE, 3)
        fr.ellipse((x, y - 18), 13, 3, rgb("6B4226"), OUTLINE, 2)
        for i in range(2):
            ph = (t * 1.4 + i * 0.5) % 1
            fr.line([(x - 4 + 8 * i + 3 * math.sin(ph * 6 + j), y - 24 - ph * 22 - j * 3) for j in range(5)], CREASE, 2)
    return pose(dx=-8 * k, dy=16 * dip, ang=-22 * dip, eyes="happy" if t > 1.6 else "open", look=(-3, 2), mouth="cat" if t > 1.8 else "smile",
                blush=0.8 if t > 1.8 else 0.5, back=back,
                fx=lambda fr, T, p: heart(fr, (CX - 70, CY - 76 - 20 * (t - 2.0)), 0.8) if 2.0 < t < 3.2 else None)


def snow(t):
    rng = np.random.default_rng(11)
    flakes = [(rng.uniform(20, W - 20), rng.uniform(0, 1), rng.uniform(0.6, 1.2)) for _ in range(10)]
    shake = bump(t, 2.6, 3.4)
    on = t < 2.8

    def fx(fr, T, p):
        for x, ph, s in flakes:
            y = ((ph + t * 0.22 * s) % 1) * (GROUND - 20)
            snowflake(fr, (x + 6 * math.sin(t * 2 + ph * 9), y), 5 * s, t * 60)
        if on and t > 1.0:                          # a little cap of snow on the leading edge
            g = min(1, (t - 1) / 1.2)
            c = lerp(N, T1, 0.4)
            L = math.hypot(T1[0] - N[0], T1[1] - N[1])
            u = ((T1[0] - N[0]) / L, (T1[1] - N[1]) / L)
            n = (u[1], -u[0])                        # the side away from the wing: up
            dome = [(c[0] + u[0] * 16 * g * math.cos(a) + n[0] * 8 * g * math.sin(a), c[1] + u[1] * 16 * g * math.cos(a) + n[1] * 8 * g * math.sin(a))
                    for a in np.linspace(0, math.pi, 16)]
            fr.poly(T(dome), WHITE, None, 0)
            fr.line(T(dome), OUTLINE, 2)
    h = hover(t)
    return pose(**{**h, "ang": h["ang"] + 10 * math.sin(2 * math.pi * t / 0.18) * shake}, look=(0, -3) if t < 2.5 else (0, 0),
                eyes="squeeze" if shake > 0.3 else "open", mouth="o" if t < 2.5 else "big", fx=fx)


CLIPS = {   # name: (role, seconds, pose function)  — names kept where the app's code refers to them
    "idle": ("idle", 6.0, idle), "look-around": ("turn", 3.6, look_around), "dragged": ("drag", 2.0, dragged),
    "click-hop": ("click", 1.6, click_hop), "click-wave": ("click", 2.0, click_wave), "click-giggle": ("click", 2.0, click_giggle),
    "click-shy": ("click", 2.0, click_shy), "bump-dizzy": ("impact", 3.0, bump_dizzy),
    "glide": ("move", 3.8, glide), "hop-along": ("move", 3.0, hop_along), "swoop": ("move", 3.0, swoop),
    "thinking": ("work", 3.6, thinking), "busy": ("work", 3.8, busy), "filing": ("work", 4.2, filing), "waiting": ("work", 3.6, waiting),
    "celebrate": ("work", 3.0, celebrate), "sigh": ("work", 2.6, sigh),
    "chat-screen": ("whisper", 3.0, chat_screen), "chat-daydream": ("whisper", 3.0, chat_daydream),
    "sleep-start": ("sleep", 2.4, sleep_start), "sleep-loop": ("sleep", 3.0, sleep_loop), "sleep-end": ("sleep", 2.4, sleep_end),
    "bow": ("greet", 2.4, bow),
    "twirl": ("small", 2.0, twirl), "stretch": ("small", 2.6, stretch), "yawn": ("small", 2.6, yawn), "notes": ("small", 3.0, notes),
    "startled": ("small", 1.8, startled),
    "loop-the-loop": ("play", 2.8, loop_the_loop), "heart-trail": ("play", 3.8, heart_trail), "bloom": ("play", 3.2, bloom),
    "coffee": ("snack", 3.6, coffee), "snow": ("winter", 3.6, snow),
}


def render(fn, t) -> Frame:
    fr = Frame()
    draw_plane(fr, fn(t))
    return fr


def encode(name, fn, sec):
    n = round(sec * FPS)
    tmp = OUT / f"{name}.part.mp4"
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H * 2}", "-r", str(FPS), "-i", "-",
                             "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)],
                            stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(render(fn, i / FPS).out().tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit(f"ffmpeg failed for {name}")
    tmp.replace(OUT / f"{name}.mp4")
    return n / FPS


def avatar():
    """The picture for the chat window: the whole plane, nose up so it fills a square, on transparency."""
    fr = render(lambda t: pose(eyes="open", mouth="big", blush=0.9, shadow=False, ang=24, sx=1.05, sy=1.05, dx=-8, dy=-48), 0)
    ys, xs = np.nonzero(fr.a > 8)
    cx, cy = (xs.min() + xs.max()) // 2, (ys.min() + ys.max()) // 2
    half = max(xs.max() - xs.min(), ys.max() - ys.min()) // 2 + 6
    pad = np.zeros((H + 2 * half, W + 2 * half, 4), np.uint8)
    pad[half:half + H, half:half + W] = np.dstack([fr.c, fr.a])
    crop = pad[cy:cy + 2 * half, cx:cx + 2 * half]
    out = cv2.resize(crop, (160, 160), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(OUT / "avatar.png"), cv2.cvtColor(out, cv2.COLOR_RGBA2BGRA))


def sheet(path="/tmp/plane_sheet.png"):
    """Key frames of every animation on a light background, to look at before encoding."""
    cells = []
    for name, (_, sec, fn) in CLIPS.items():
        row = []
        for q in (0.15, 0.4, 0.65, 0.9):
            fr = render(fn, sec * q)
            a = fr.a[:, :, None].astype(np.float32) / 255
            img = (fr.c.astype(np.float32) * a + np.array(rgb("EEF0FA"), np.float32) * (1 - a)).astype(np.uint8)
            cv2.putText(img, f"{name} {sec * q:.1f}s", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (90, 90, 120), 1, cv2.LINE_AA)
            cv2.line(img, (0, GROUND), (W, GROUND), (210, 210, 225), 1)
            row.append(img)
        cells.append(np.hstack(row))
    big = np.vstack(cells)
    cv2.imwrite(path, cv2.cvtColor(big, cv2.COLOR_RGB2BGR))
    return path


def main():
    if "--stills" in sys.argv:
        print(sheet())
        return
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"size": [W, H], "fps": FPS, "anims": {}}
    version = lambda f: hashlib.sha1((OUT / f).read_bytes()).hexdigest()[:10]      # noqa: E731
    for name, (role, sec, fn) in CLIPS.items():
        if not only or name in only:
            encode(name, fn, sec)
        # v: the file's own fingerprint, in its address (/pet/idle.mp4?v=…) — a browser that kept an older picture under
        # the same name (a week's cache) fetches the new one at once
        manifest["anims"][name] = {"role": role, "sec": round(round(sec * FPS) / FPS, 3), "v": version(f"{name}.mp4")}
    avatar()
    manifest["avatar"] = version("avatar.png")
    (WEB / "src" / "pet" / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"{len(CLIPS)} animations → {OUT}")


if __name__ == "__main__":
    main()
