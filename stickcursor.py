#!/usr/bin/env python3
"""StickManCursor - an orange stick figure that *is* your mouse cursor (Windows).

    pythonw stickcursor.py            run the cursor overlay   (Ctrl+Alt+Q quits)
    python  stickcursor.py --gallery  window that plays every pose side by side

Pure stdlib: tkinter for drawing, ctypes for the Win32 bits.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
import time
import tkinter as tk
import traceback

# ------------------------------------------------------------------ palette
ORANGE = "#ff7a1a"
DARK = "#3a1a05"
KEY = "#010101"        # colour-key for the transparent overlay window (never drawn)
YELLOW = "#ffd23f"
SWEAT = "#7fd3ff"
RED = "#e8322b"
PENCIL = "#f7c948"
WOOD = "#f3d1a0"
PINK = "#ff8fa3"
WHEEL = "#ffd2a6"
POLE = "#d6dbe1"
POLE_HI = "#ffffff"
POLE_MARK = "#8d96a1"
DUST = "#e9d6c4"
BRASS = "#c08a3e"
SPEED = "#ffb27a"
WATER = "#2f9be0"
FOAM = "#c9f0ff"
FOLDER = "#f2c14e"
GHOST = ("#ff9a4d", "#ffbf8a", "#ffe0c4")   # afterimages, newest to oldest (the overlay has no alpha)
STRIKE_GHOST = ("#f6cf5a", "#f8df95", "#fbeccb")   # a strike's fading afterimage, newest to oldest
BOLT = YELLOW
# a lightning bolt, (across, along): base at the head, tip pointing away
BOLT_SHAPE = ((0.3, 0.0), (1.0, 0.0), (0.65, 0.45), (1.0, 0.45), (0.2, 1.0), (0.45, 0.55), (0.1, 0.55))

# bone lengths, in "design units" (scaled to pixels at draw time)
HEAD_R, TORSO, UPPER, FORE, THIGH, SHIN = 5.0, 14.0, 9.0, 9.0, 9.0, 9.0
PI = math.pi


# ------------------------------------------------------------------ geometry
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def tri(u):
    """Triangle wave in [-1, 1], period 1."""
    return 1 - 4 * abs(u - math.floor(u) - 0.5)


def add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def mul(a, k):
    return (a[0] * k, a[1] * k)


def rot(p, ang):
    c, s = math.cos(ang), math.sin(ang)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def norm(v):
    d = math.hypot(*v) or 1.0
    return (v[0] / d, v[1] / d)


def chain(root, a1, l1, a2, l2, f):
    """Two bones by absolute angle: 0 = straight down, + = toward facing."""
    j = (root[0] + math.sin(a1) * l1 * f, root[1] + math.cos(a1) * l1)
    e = (j[0] + math.sin(a2) * l2 * f, j[1] + math.cos(a2) * l2)
    return j, e


def ik(root, target, l1, l2, bend):
    """Two-bone IK. bend=+1/-1 picks which side the middle joint goes."""
    dx, dy = target[0] - root[0], target[1] - root[1]
    a = math.atan2(dy, dx)
    d = clamp(math.hypot(dx, dy), abs(l1 - l2) + 1e-3, l1 + l2 - 1e-3)
    cos_a = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
    ang = a + math.acos(clamp(cos_a, -1, 1)) * bend
    j = (root[0] + math.cos(ang) * l1, root[1] + math.sin(ang) * l1)
    return j, (root[0] + math.cos(a) * d, root[1] + math.sin(a) * d)


def arm_ik(sh, target, f, bend=1):
    return ik(sh, target, UPPER, FORE, bend * f)


def leg_ik(hip, target, f, bend=1):
    return ik(hip, target, THIGH, SHIN, -bend * f)


def body(hip, lean, f):
    """-> neck, shoulder, head centre for a torso leaning `lean` rad forward."""
    dx, dy = math.sin(lean) * f, -math.cos(lean)
    at = lambda L: (hip[0] + dx * L, hip[1] + dy * L)
    return at(TORSO), at(TORSO - 2.5), at(TORSO + HEAD_R + 0.5)


def mk(hip, neck, sh, head, af, ab, lf, lb):
    return {"hip": hip, "neck": neck, "sh": sh, "head": head,
            "e1": af[0], "h1": af[1], "e2": ab[0], "h2": ab[1],
            "k1": lf[0], "f1": lf[1], "k2": lb[0], "f2": lb[1]}


def rel(root, a, b):
    return add(root, a), add(root, b)


def outlined_text(cv, x, y, txt, px, fill=ORANGE):
    px = max(6, int(px))
    font = ("Arial Black", -px)
    o = max(1, round(px / 11))
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
        cv.create_text(x + dx * o, y + dy * o, text=txt, font=font, fill=DARK)
    cv.create_text(x, y, text=txt, font=font, fill=fill)


# cursor shape (as reported by Windows) -> pose
SHAPE_STATE = {
    "ibeam": "pencil", "hand": "point", "pin": "point", "person": "point", "up": "point",
    "no": "nope", "we": "stretch_we", "ns": "stretch_ns", "nwse": "stretch_nwse",
    "nesw": "stretch_nesw", "sizeall": "flex", "help": "huh", "cross": "aim",
    "appstarting": "jacks", "wait": "hamster",
}
# states where the precision dot is hidden: the figure alone marks the spot
NO_DOT_STATES = {"climb", "slide", "pencil", "hamster", "mime", "panic", "stand", "tap", "sit", "sleep"}
BACK_PROPS = {"wheel", "pole", "nosign", "cross"}
MID_PROPS = {"pencil"}          # drawn between the back arm and the rest of him (he holds it from behind)


def strike_shape(seed, h):
    """A jagged lightning bolt (design units, tip at 0,0, top h above) plus a couple of forks."""
    rnd = random.Random(seed)
    n = 8
    main = []
    for i in range(n + 1):
        k = i / n
        jag = 0.0 if i == n else rnd.uniform(-1.0, 1.0) * h * 0.09 * (0.4 + 0.6 * (1 - k))
        main.append((jag, -h * (1 - k)))
    forks = []
    for i in rnd.sample(range(2, n - 2), 2):
        x, y = main[i]
        d = rnd.choice((-1, 1))
        fork = [(x, y)]
        for j in range(3):
            x, y = x + d * h * rnd.uniform(0.05, 0.08), y + h * rnd.uniform(0.06, 0.1)
            fork.append((x, y))
        forks.append(fork)
    return main, forks


# ------------------------------------------------------------------ the little guy
class Stick:
    RUN_ON, RUN_OFF = 110.0, 50.0       # design units / second
    MIN_WINDUP = 0.12                   # quick clicks still get a visible wind-up
    SLAM_DUR, KICK_DUR, PHEW_DUR = 0.42, 0.40, 0.9

    GHOST_LIFE, GHOST_EVERY = 0.5, 0.03
    STRIKE_LIVE, STRIKE_FADE = 0.4, 1.0     # a strike crackles, then its afterimage fades   # speedster afterimages: how long each lasts, how often one drops

    def __init__(self, scale=1.25, idle_speed=1.0, pole_max=50.0, flash_speed=1300.0):
        self.s = scale
        self.flash_speed = flash_speed      # design units / second: faster than this, he's a speedster
        self.flash = False
        self.trail = False                  # twice the speedster speed: leave afterimages and lightning strikes
        self.ghosts = []                    # afterimages left behind at top speed
        self.serial = 0                     # ids for afterimages and strikes (the overlay redraws them by id)
        self.pole_max = pole_max
        self.idle_speed = idle_speed
        self.t = 0.0
        self.x = self.y = None
        self.vx = self.vy = self.speed = 0.0
        self.f = 1
        self.running = False
        self.run_phase = 0.0
        self.idle = 0.0
        self.lmb = self.rmb = False
        self.press_t = self.rpress_t = 0.0
        self.press_xy = (0, 0)
        self.dragging = False
        self.drag_dir = 1
        self.drag_phase = 0.0
        self.slam_at = None
        self.slam_hit = False
        self.slam_charge = 0.0
        self.kick_at = None
        self.kick_hit = False
        self.phew_t = -99.0
        self.wheel_t = -99.0
        self.climb_target = self.climb = 0.0
        self.spin_target = self.spin = 0.0   # fire-pole slide: turns around the pole
        self.scroll_dir = 1
        self.pole_extra = self.pole_vis = 0.0   # pole grows the longer you keep scrolling
        self.visible = True
        self.shape = "arrow"
        self.state = "stand"
        self.pts = None
        self.eyes = "side"
        self.props = []
        self.particles = []
        self.timers = {}
        self.walls = {}
        self.touch = set()
        self.shift = (0.0, 0.0)          # nudge that keeps him on-screen at the edges
        self.bonk_t = self.bonk_end = -99.0
        self.bonk_edge = "left"
        self.bonk_hit = True
        self.dizzy = 0
        self.grab_box = None             # desktop icon being carried, relative to the hotspot
        self.carry_t = self.setdown_t = -99.0
        self.swim_phase = 0.0
        self.at_bottom = False
        self.slide_z = {}
        self.eye_f = 1
        self.dbl_time = 0.5              # double-click time (the overlay sets the Windows value)
        self.clicks = 0                  # clicks in the current double/triple-click run
        self.combo = []                  # queued martial-arts moves: [move, start time, hit done]
        self.zoom_t = -99.0              # ctrl+wheel: magnifier (in) / panic (out)
        self.zoom_dir = 1
        self.approach = 0.0              # how close the panicking guy has run toward you
        self.mime = self.mime_target = 0.0   # rope strokes hauled in (one per ctrl+wheel-up notch)
        self.kscale = 1.0                # extra drawing scale (he gets bigger as he gets closer)

    # ---------------------------------------------------------- helpers
    @property
    def hide_dot(self):
        return self.state in NO_DOT_STATES

    def every(self, name, period):
        if self.t - self.timers.get(name, -99.0) >= period:
            self.timers[name] = self.t
            return True
        return False

    def abs(self, p):
        return (self.x + (p[0] + self.shift[0]) * self.s, self.y + (p[1] + self.shift[1]) * self.s)

    def spawn(self, kind, xy, v=(0.0, 0.0), life=0.5, **kw):
        p = {"k": kind, "x": xy[0], "y": xy[1], "vx": v[0], "vy": v[1], "age": 0.0, "life": life}
        p.update(kw)
        self.particles.append(p)

    def sweat(self, head, away):
        s = self.s
        self.spawn("sweat", self.abs(add(head, (away * 3, -3))),
                   (away * random.uniform(35, 80) * s, -random.uniform(40, 80) * s), 0.6, g=320 * s)

    def impact(self, big, words):
        s, x, y = self.s, self.x, self.y
        self.spawn("burst", (x, y), life=0.28, r=big)
        self.spawn("text", (x + random.uniform(-6, 6) * s, y - 20 * s), (0, -22 * s), 0.7,
                   text=random.choice(words), size=9 * big, pop=True)
        for d in (-1, 1):
            for _ in range(2):
                self.spawn("dust", (x + d * 3 * s, y + 2 * s),
                           (d * random.uniform(30, 70) * s, -random.uniform(5, 25) * s), 0.35, r=1.0)

    # ---------------------------------------------------------- update
    def update(self, dt, x, y, lmb=False, rmb=False, shape="arrow", wheel=0, visible=True,
               walls=None, grab=None, zoom=0):
        """walls: {"left"/"right"/"top"/"bottom": screen coord} for real screen edges only.
        grab: on the press frame, the desktop icon's box (px, relative to the cursor) or None."""
        s = self.s
        self.t += dt
        t = self.t
        if self.x is None:
            self.x, self.y = x, y
        dx, dy = x - self.x, y - self.y
        self.x, self.y = x, y
        k = 1 - math.exp(-dt / 0.06)
        self.vx += (dx / dt - self.vx) * k
        self.vy += (dy / dt - self.vy) * k
        self.speed = math.hypot(self.vx, self.vy) / s
        dist = math.hypot(dx, dy) / s
        self.visible = visible
        self.shape = shape

        # screen edges: bonk on left/top/right, swim along the bottom
        W = self.walls = walls or {}
        touch = {e for e, hit in (("left", "left" in W and x <= W["left"]),
                                  ("right", "right" in W and x >= W["right"]),
                                  ("top", "top" in W and y <= W["top"]),
                                  ("bottom", "bottom" in W and y >= W["bottom"])) if hit}
        for e, toward in (("left", -self.vx), ("right", self.vx), ("top", -self.vy)):
            if e in touch and e not in self.touch and toward / s > 40 and not (lmb or rmb):
                self.bonk(e)
        self.touch = touch
        self.at_bottom = "bottom" in touch
        self.swim_phase += dt * (5 + min(self.speed, 400) / 70)

        # left button: press = wind up, move while held = drag, release = slam / phew
        if lmb and not self.lmb:
            near = math.hypot(x - self.press_xy[0], y - self.press_xy[1]) < 8 * s
            self.clicks = self.clicks + 1 if (t - self.press_t < self.dbl_time and near) else 1
            self.press_t, self.press_xy = t, (x, y)
            if self.clicks >= 2:
                self.add_combo(self.clicks)
            self.dragging = False
            self.slam_at = None
            self.grab_box = tuple(v / s for v in grab) if grab else None
            self.setdown_t = self.phew_t = -99.0
        if lmb and not self.dragging and math.hypot(x - self.press_xy[0], y - self.press_xy[1]) > 6 * s:
            self.dragging = True
            self.carry_t = t
            self.drag_dir = 1 if x >= self.press_xy[0] else -1
        if lmb and self.dragging and abs(self.vx) / s > 30:
            self.drag_dir = 1 if self.vx > 0 else -1
        if self.lmb and not lmb:
            if self.dragging and self.grab_box:
                self.setdown_t = t
            elif self.dragging:
                self.phew_t = t
                if self.pts:
                    self.sweat(self.pts["head"], self.drag_dir)
            elif self.clicks < 2:
                held = t - self.press_t
                self.slam_at = t + max(0.0, self.MIN_WINDUP - held)
                self.slam_hit = False
                self.slam_charge = min(1.0, held / 0.5)
            self.dragging = False

        # right button: chamber a kick, release = kick
        if rmb and not self.rmb:
            self.rpress_t = t
            self.kick_at = None
        if self.rmb and not rmb:
            self.kick_at = t + max(0.0, 0.1 - (t - self.rpress_t))
            self.kick_hit = False
        self.lmb, self.rmb = lmb, rmb

        if zoom:
            self.zoom_t, self.zoom_dir = t, (1 if zoom > 0 else -1)
            if zoom > 0:
                self.mime_target += abs(zoom) / 120
            else:
                self.approach = min(0.9, self.approach + 0.12 * abs(zoom) / 120)
        self.mime += (self.mime_target - self.mime) * (1 - math.exp(-dt * 10))
        if wheel:
            self.wheel_t = t
            self.scroll_dir = 1 if wheel > 0 else -1
            if wheel > 0:
                self.climb_target += wheel / 120 * 1.3
            else:
                self.spin_target += -wheel / 120 * 1.1
            self.pole_extra = min(self.pole_max, self.pole_extra + 3.0 * abs(wheel) / 120)
        elif t - self.wheel_t > 0.45:
            self.pole_extra *= math.exp(-dt * 3)
        self.climb += (self.climb_target - self.climb) * (1 - math.exp(-dt * 12))
        self.spin += (self.spin_target - self.spin) * (1 - math.exp(-dt * 8))
        self.pole_vis += (self.pole_extra - self.pole_vis) * (1 - math.exp(-dt * 10))

        self.running = self.speed > (self.RUN_OFF if self.running else self.RUN_ON)
        if abs(self.vx) / s > 50 and not lmb:
            self.f = 1 if self.vx > 0 else -1
        self.run_phase += min(dist * 0.22, dt * 24)
        if lmb and self.dragging:
            self.drag_phase += min(dist * 0.3, dt * 14)

        active = self.speed > 15 or lmb or rmb or (t - max(self.wheel_t, self.zoom_t)) < 0.5
        self.idle = 0.0 if active else self.idle + dt * self.idle_speed

        prev = self.state
        self.state = self.pick_state()
        pts, self.eyes, rate, self.props = getattr(self, "pose_" + self.state)()
        if prev in ("sit", "sleep") and self.state not in ("sit", "sleep") and self.pts:
            self.spawn("text", self.abs(add(self.pts["head"], (0, -11))), (0, -30 * s), 0.55,
                       text="!", size=12, pop=True)

        if self.state != "panic":
            self.approach *= math.exp(-dt * 3)
        ktarget = 1 + self.approach if self.state == "panic" else 1.0
        self.kscale += (ktarget - self.kscale) * (1 - math.exp(-dt * 12))
        need = self.wall_shift(pts)
        if self.state == "bonk":
            self.shift = need
            if not self.bonk_hit:
                self.bonk_impact(pts, need)
        else:
            a = 1 - math.exp(-dt * 25)
            self.shift = (self.shift[0] + (need[0] - self.shift[0]) * a,
                          self.shift[1] + (need[1] - self.shift[1]) * a)

        if self.pts is None:
            self.pts = dict(pts)
        else:
            a = 1 - math.exp(-dt * rate)
            for name, (tx, ty) in pts.items():
                cx, cy = self.pts[name]
                self.pts[name] = (cx + (tx - cx) * a, cy + (ty - cy) * a)

        # top speed: lightning on his head, afterimages left behind
        self.flash = self.state == "run" and self.speed > self.flash_speed * (0.7 if self.flash else 1.0)
        self.trail = self.flash and self.speed > 2 * self.flash_speed * (0.85 if self.trail else 1.0)
        if self.trail and self.every("ghost", self.GHOST_EVERY):
            self.serial += 1
            self.ghosts.append({"id": self.serial, "t": t, "x": x, "y": y, "shift": self.shift, "pts": dict(self.pts)})
        self.ghosts = [g for g in self.ghosts if t - g["t"] < self.GHOST_LIFE][-24:]

        for p in self.particles:
            p["age"] += dt
            p["vy"] += p.get("g", 0.0) * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
        self.particles = [p for p in self.particles if p["age"] < p["life"]]

    def pick_state(self):
        t = self.t
        if self.combo and t < self.combo_end() and not (self.lmb and self.dragging):
            return "combo"
        if self.slam_at is not None and t >= self.slam_at:
            if t - self.slam_at < self.SLAM_DUR:
                return "slam"
            self.slam_at = None
        if self.kick_at is not None and t >= self.kick_at:
            if t - self.kick_at < self.KICK_DUR:
                return "kick"
            self.kick_at = None
        if self.lmb or self.slam_at is not None:
            if self.lmb and self.dragging:
                return "carry" if self.grab_box else "drag"
            return "windup"
        if self.rmb or self.kick_at is not None:
            return "chamber"
        if t < self.bonk_end:
            return "bonk" if t - self.bonk_t < 0.35 else "woozy"
        if self.grab_box and t - self.setdown_t < 0.7:
            return "setdown"
        if t - self.phew_t < self.PHEW_DUR:
            return "phew"
        if t - self.zoom_t < 0.6:
            return "mime" if self.zoom_dir > 0 else "panic"
        if self.at_bottom:
            return "swim"
        if t - self.wheel_t < 0.45:
            return "climb" if self.scroll_dir > 0 else "slide"
        if self.shape == "wait":
            return "hamster"
        if self.running:
            return "dangle" if abs(self.vy) > 1.4 * abs(self.vx) else "run"
        if self.shape in SHAPE_STATE:
            return SHAPE_STATE[self.shape]
        if self.idle < 4:
            return "stand"
        if self.idle < 12:
            return "tap"
        if self.idle < 28:
            return "sit"
        return "sleep"

    # ---------------------------------------------------------- poses
    # Each returns (points, eyes, blend-rate, props). Points are relative to the
    # hotspot in design units; poses are authored facing right and mirrored by f.

    def run_leg(self, hip, ph, f):
        th = 0.8 * math.sin(ph)
        return chain(hip, th, THIGH, th - (0.25 + 1.3 * max(0.0, math.cos(ph))), SHIN, f)

    def pose_stand(self):
        t, f = self.t, self.f
        hip = (-12 * f, 14 + math.sin(t * 2.2) * 0.4)
        neck, sh, head = body(hip, 0.05, f)
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f),
                   chain(sh, -0.18, UPPER, -0.05, FORE, f),
                   chain(hip, 0.18, THIGH, 0.1, SHIN, f),
                   chain(hip, -0.18, THIGH, -0.1, SHIN, f)), "side", 16, [])

    def pose_tap(self):          # bored: hand on hip, foot tapping, looking around
        t, f = self.t, self.f
        hip = (-12 * f, 14)
        neck, sh, head = body(hip, 0.0, f)
        head = (head[0] + math.sin(t * 0.9) * 0.9, head[1])
        tap = max(0.0, math.sin(t * 9))
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f),
                   arm_ik(sh, (hip[0] - 2.5 * f, hip[1] - 1.5), f, 1),
                   chain(hip, 0.28, THIGH, 0.28 - 0.55 * tap, SHIN, f),
                   chain(hip, -0.12, THIGH, -0.08, SHIN, f)), "side", 14, [])

    def pose_sit(self):          # sat down next to the pointer
        t, f, g = self.t, self.f, 32.0
        hip = (-14 * f, g - 1)
        neck, sh, head = body(hip, -0.15, f)
        head = (head[0], head[1] + max(0.0, math.sin(t * 0.8)) * 1.0)
        lf = leg_ik(hip, (hip[0] + 14 * f, g), f)
        lb = leg_ik(hip, (hip[0] + 15.5 * f, g + 0.5), f)
        return (mk(hip, neck, sh, head, arm_ik(sh, add(lf[0], (1 * f, 0)), f),
                   arm_ik(sh, (hip[0] - 6 * f, g), f, -1), lf, lb), "side", 6, [])

    def pose_sleep(self):        # lying down, snoring
        t, f, g = self.t, self.f, 32.0
        hip = (6 * f, g - 2.5 + math.sin(t * 1.6) * 0.4)
        neck, sh, head = body(hip, -PI / 2 + 0.15, f)
        if self.every("z", 1.1):
            self.spawn("text", self.abs(add(head, (2 * f, -6))), (10 * self.s, -18 * self.s), 1.8,
                       text="z", size=6, grow=True)
        return (mk(hip, neck, sh, head, arm_ik(sh, add(head, (-1 * f, 4.5)), f),
                   arm_ik(sh, add(hip, (-3 * f, -2.5)), f, -1),
                   leg_ik(hip, (hip[0] + 17.5 * f, g - 1.5), f),
                   leg_ik(hip, (hip[0] + 13 * f, g - 1.5), f)), "closed", 5, [])

    def pose_sprint(self):       # top speed: classic speedster form - deep lean, arms pumping, legs a blur
        f, t = self.f, self.t
        p = t * 30
        hip = (-13 * f, 13.5 - abs(math.sin(p)) * 1.2)
        neck, sh, head = body(hip, 0.7, f)                  # leaning in, head first at the pointer

        def arm(ph):             # elbows bent, fists driving up past the face and back past the hip
            ua = 0.3 + 1.1 * math.sin(ph)
            return chain(sh, ua, UPPER, ua + 1.5, FORE, f)

        def leg(ph):             # long reach forward, high knee on the recovery
            th = 0.35 + 0.95 * math.sin(ph)
            return chain(hip, th, THIGH, th - (0.2 + 1.2 * max(0.0, math.cos(ph))), SHIN, f)

        if self.trail and self.every("strike", 0.08) and random.random() < 0.65:   # lightning strikes behind
            self.spawn("strike", self.abs((hip[0] - f * random.uniform(12, 30), 32.0)),
                       life=self.STRIKE_LIVE + self.STRIKE_FADE, h=random.uniform(70, 95),
                       seed=random.randrange(1 << 30), id=self.next_id())
        return (mk(hip, neck, sh, head, arm(p + PI), arm(p), leg(p), leg(p + PI)), "strain", 45,
                [("speed", hip, f, 1.0), ("bolts", head, t)])

    def pose_run(self):          # carrying the pointer like a torch
        if self.flash:
            return self.pose_sprint()
        f, p = self.f, self.run_phase
        sp = clamp(self.speed / 900, 0, 1)
        hip = (-13 * f, 15 - abs(math.sin(p)) * 1.6)
        neck, sh, head = body(hip, 0.22 + 0.3 * sp, f)
        sw = math.sin(p)
        lf, lb = self.run_leg(hip, p, f), self.run_leg(hip, p + PI, f)
        if self.speed > 250 and self.every("dust", 0.08):
            foot = lf[1] if math.cos(p) < 0 else lb[1]
            self.spawn("dust", self.abs(foot), (-f * 20 * self.s, -15 * self.s), 0.35, r=1.0)
        props = [("speed", hip, f, sp)] if sp > 0.3 else []
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f),
                   chain(sh, -0.9 * sw, UPPER, -0.9 * sw + 1.4, FORE, f), lf, lb),
                "side", 26, props)

    def pose_dangle(self):       # mostly-vertical flinging: hang on for dear life
        t, f = self.t, self.f
        hip = (-11 * f, 25)
        neck, sh, head = body(hip, 0.05, f)
        if self.vy > 0:
            w = math.sin(t * 18)
            lf = chain(hip, 0.6 * w, THIGH, 0.6 * w - 0.7, SHIN, f)
            lb = chain(hip, -0.6 * w, THIGH, -0.6 * w - 0.7, SHIN, f)
            eyes = "wide"
        else:
            w = math.sin(t * 6) * 0.1
            lf = chain(hip, 0.08 + w, THIGH, 0.05 + w, SHIN, f)
            lb = chain(hip, -0.08 + w, THIGH, -0.05 + w, SHIN, f)
            eyes = "side"
        if self.vy > 0:          # falling: free arm flails up overhead
            fl = PI - 0.7 + 0.5 * math.sin(t * 13)
            free = chain(sh, -fl, UPPER, -fl - 0.4, FORE, f)
        else:                    # yanked upward: free arm trails and waves down below
            fl = 0.45 + 0.35 * math.sin(t * 13)
            free = chain(sh, -fl, UPPER, -fl + 0.5 * math.sin(t * 13 + 1.2), FORE, f)
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f, 1), free, lf, lb), eyes, 22, [])

    def pose_windup(self):       # button held: fist cocked over the head
        t, f = self.t, self.f
        c = min(1.0, (t - self.press_t) / 0.5)
        shake = math.sin(t * 90) * 0.7 if c > 0.5 else 0.0
        hip = (-14 * f + shake, 14 + 3 * c)
        neck, sh, head = body(hip, -0.12 - 0.22 * c, f)
        ua = PI + 0.15 + 0.5 * c
        af = chain(sh, ua, UPPER, ua + 0.6 + 0.9 * c, FORE, f)
        props = [("spark", af[1], t)] if c >= 1 else []
        return (mk(hip, neck, sh, head, af, chain(sh, 0.9, UPPER, 1.6, FORE, f),
                   leg_ik(hip, (hip[0] + 6 * f, 32), f), leg_ik(hip, (hip[0] - 6 * f, 32), f)),
                "strain" if c > 0.5 else "side", 30, props)

    def pose_slam(self):         # released: WHAM
        st, f = self.t - self.slam_at, self.f
        air = st < 0.14
        hip = (-11 * f, 3) if air else (-12 * f, 15)
        neck, sh, head = body(hip, 0.5 if air else 0.35, f)
        if not self.slam_hit and st >= 0.05:
            self.slam_hit = True
            self.impact(0.75 + 0.55 * self.slam_charge, ["BAM!", "WHAM!", "POW!", "SLAM!", "THUD!"])
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f, -1),
                   chain(sh, -1.1, UPPER, -0.5, FORE, f),
                   chain(hip, 0.9, THIGH, -0.2, SHIN, f) if air else leg_ik(hip, (hip[0] + 6 * f, 32), f),
                   chain(hip, 0.3, THIGH, -0.6, SHIN, f) if air else leg_ik(hip, (hip[0] - 6 * f, 32), f)),
                "side", 60 if air else 18, [])

    # ---------------------------------------------------------- double / triple click combo
    COMBO_DUR = {"jab": 0.2, "kick": 0.3, "roundhouse": 0.55}
    COMBO_HIT = {"jab": 0.35, "kick": 0.4, "roundhouse": 0.55}

    def combo_end(self):
        m, start, _ = self.combo[-1]
        return start + self.COMBO_DUR[m]

    def add_combo(self, n):
        t = self.t
        running = bool(self.combo) and t < self.combo_end()
        if n == 2:                                   # double click: jab + quick kick
            moves, start, self.combo = ["jab", "kick"], t, []
        elif n == 3 and running:                     # triple click: tack a roundhouse on the end
            moves, start = ["roundhouse"], self.combo_end()
        elif n == 3:
            moves, start, self.combo = ["jab", "kick", "roundhouse"], t, []
        else:
            return
        for m in moves:
            self.combo.append([m, start, False])
            start += self.COMBO_DUR[m]

    def pose_combo(self):
        t, f = self.t, self.f
        cur = next((c for c in self.combo if c[1] <= t < c[1] + self.COMBO_DUR[c[0]]), self.combo[-1])
        move = cur[0]
        u = clamp((t - cur[1]) / self.COMBO_DUR[move], 0.0, 1.0)
        if not cur[2] and u >= self.COMBO_HIT[move]:
            cur[2] = True
            self.impact(*{"jab": (0.6, ["JAB!", "POW!"]), "kick": (0.85, ["KICK!", "BAP!"]),
                          "roundhouse": (1.35, ["HI-YAH!", "WHAPOW!"])}[move])
        props = []
        if move == "jab":                            # front fist snaps out to the spot and back
            ext = math.sin(PI * min(1.0, u / 0.7))
            hip = (-15 * f + 2 * ext * f, 14)
            neck, sh, head = body(hip, 0.15 + 0.15 * ext, f)
            guard = add(head, (4 * f, 3))
            fist = (guard[0] + (0 - guard[0]) * ext, guard[1] + (0 - guard[1]) * ext)
            af, ab = arm_ik(sh, fist, f, 1), arm_ik(sh, add(head, (2.5 * f, 4.5)), f, 1)
            lf, lb = leg_ik(hip, (hip[0] + 6 * f, 31), f), leg_ik(hip, (hip[0] - 6 * f, 31), f)
        elif move == "kick":                         # quick front kick: chamber, snap, re-chamber
            hip = (-13 * f, 12)
            neck, sh, head = body(hip, -0.4, f)
            af, ab = arm_ik(sh, add(head, (4 * f, 2)), f, 1), arm_ik(sh, add(head, (2 * f, 4)), f, 1)
            lf = leg_ik(hip, (0, 0), f) if 0.25 <= u < 0.7 else chain(hip, 1.4, THIGH, -0.5, SHIN, f)
            lb = chain(hip, -0.1, THIGH, 0.0, SHIN, f)
        else:                                        # roundhouse: wind up, then one big sweeping arc
            hip = (-13 * f, 11)
            sweep = clamp((u - 0.2) / 0.35, 0.0, 1.0)
            e = sweep * sweep * (3 - 2 * sweep)
            neck, sh, head = body(hip, -0.15 - 0.4 * e, f)
            af = chain(sh, -1.3 * e, UPPER, -1.0 * e, FORE, f)                 # arm flung back for balance
            ab = arm_ik(sh, add(head, (3 * f, 4)), f, 1)
            if u < 0.2:
                lf = chain(hip, 1.2, THIGH, -0.6, SHIN, f)                     # knee up, loading
            else:
                a = 0.5 + (2.27 - 0.5) * e                                     # straight leg whips up and round
                lf = chain(hip, a, THIGH, a, SHIN, f)
                if u < 0.75 and e > 0.05:
                    props.append(("swoosh", hip, 0.5, a, f))
            lb = chain(hip, -0.05, THIGH, 0.0, SHIN, f)
        return mk(hip, neck, sh, head, af, ab, lf, lb), "strain", 50, props

    # ---------------------------------------------------------- edges
    def bonk(self, edge):
        t = self.t
        self.dizzy = self.dizzy + 1 if t < self.bonk_end else 1
        self.bonk_t, self.bonk_edge, self.bonk_hit = t, edge, False
        self.bonk_end = t + 0.35 + 1.3 + 0.5 * min(self.dizzy, 3)
        if edge in ("left", "right"):
            self.f = -1 if edge == "left" else 1

    def bonk_impact(self, pts, need):
        self.bonk_hit = True
        s = self.s
        n = {"left": (-1, 0), "right": (1, 0), "top": (0, -1)}[self.bonk_edge]
        c = (pts["head"][0] + need[0] + n[0] * HEAD_R, pts["head"][1] + need[1] + n[1] * HEAD_R)
        self.spawn("burst", (self.x + c[0] * s, self.y + c[1] * s), life=0.3, r=0.7)
        tc = (c[0] + 16, c[1] + 9) if n[1] else (c[0] - n[0] * 15, c[1] - 9)
        self.spawn("text", (self.x + tc[0] * s, self.y + tc[1] * s), (-n[0] * 15 * s, -n[1] * 15 * s), 0.7,
                   text=random.choice(["BONK!", "DOINK!", "OOF!"]), size=8, pop=True)

    def wall_shift(self, pts):
        """How far to slide the figure so no part of it pokes past a real screen edge."""
        W = self.walls
        if not W:
            return (0.0, 0.0)
        s = self.s
        hx, hy = pts["head"]
        xs = [p[0] for p in pts.values()] + [hx - HEAD_R, hx + HEAD_R]
        ys = [p[1] for p in pts.values()] + [hy - HEAD_R, hy + HEAD_R]
        minx, maxx, miny, maxy = min(xs) - 1.5, max(xs) + 1.5, min(ys) - 1.5, max(ys) + 1.5
        sx = sy = 0.0
        if "left" in W and minx < (W["left"] - self.x) / s:
            sx = (W["left"] - self.x) / s - minx
        elif "right" in W and maxx > (W["right"] - self.x) / s:
            sx = (W["right"] - self.x) / s - maxx
        if "top" in W and miny < (W["top"] - self.y) / s:
            sy = (W["top"] - self.y) / s - miny
        elif "bottom" in W and self.state != "swim" and maxy > (W["bottom"] - self.y) / s:
            sy = (W["bottom"] - self.y) / s - maxy
        return (sx, sy)

    def pose_bonk(self):         # head-first into the edge of the screen
        st, e, f = self.t - self.bonk_t, self.bonk_edge, self.f
        hit = st < 0.1
        if e == "top":           # jumped straight up into it
            hip = (-4 * f, 14)
            if hit:
                neck, sh, head = body(hip, 0.0, f)
                return (mk(hip, neck, sh, head, chain(sh, 0.25, UPPER, 0.15, FORE, f),
                           chain(sh, -0.25, UPPER, -0.15, FORE, f),
                           chain(hip, 0.7, THIGH, -0.3, SHIN, f), chain(hip, 0.2, THIGH, -0.7, SHIN, f)),
                        "closed", 45, [])
            neck, sh, head = body(hip, -0.15, f)
            return (mk(hip, neck, sh, head, arm_ik(sh, add(head, (2.5 * f, -4)), f, -1),
                       arm_ik(sh, add(head, (-2.5 * f, -4)), f, 1),
                       chain(hip, 0.5, THIGH, -0.1, SHIN, f), chain(hip, -0.4, THIGH, -0.6, SHIN, f)),
                    "wide", 30, [])
        hip = (0.0, 14)          # ran face-first into a side
        if hit:
            neck, sh, head = body(hip, 0.55, f)
            return (mk(hip, neck, sh, head, chain(sh, -1.2, UPPER, -0.9, FORE, f),
                       chain(sh, -0.9, UPPER, -0.5, FORE, f),
                       chain(hip, 0.5, THIGH, 0.1, SHIN, f), chain(hip, -0.6, THIGH, -0.9, SHIN, f)),
                    "closed", 45, [])
        neck, sh, head = body(hip, -0.45, f)
        return (mk(hip, neck, sh, head, chain(sh, PI - 0.5, UPPER, PI - 0.2, FORE, f),
                   chain(sh, PI + 0.4, UPPER, PI + 0.7, FORE, f),
                   chain(hip, 0.6, THIGH, 0.4, SHIN, f), chain(hip, -0.1, THIGH, 0.0, SHIN, f)),
                "wide", 30, [])

    def pose_woozy(self):        # seeing stars: swaying, knock-kneed, X eyes
        t = self.t
        w, w2 = math.sin(t * 4.5), math.cos(t * 4.5)
        hip = (-10 + 2.5 * w, 15 + 0.8 * abs(w2))
        neck, sh, head = body(hip, 0.22 * w, 1)
        return (mk(hip, neck, sh, head,
                   chain(sh, 0.45 + 0.3 * w2, UPPER, 0.2 + 0.4 * w2, FORE, 1),
                   chain(sh, -0.45 + 0.3 * w2, UPPER, -0.2 + 0.4 * w2, FORE, 1),
                   leg_ik(hip, (-6 + w, 32.5), 1, -1), leg_ik(hip, (-14 + w, 32.5), 1, 1)),
                "dizzy", 12, [("stars", head, t, min(self.dizzy, 3) + 2)])

    def pose_swim(self):         # bottom edge of the screen: into the water
        t, f, p, s = self.t, self.f, self.swim_phase, self.s
        props = [("water", -5 * f, t)]
        if self.speed > 25:      # front crawl
            hip = (-15 * f, -6 + 0.6 * math.sin(p * 2))
            neck, sh, head = body(hip, PI / 2 - 0.12, f)
            kick = 0.3 * math.sin(p * 3)
            if self.every("splash", 0.2):
                for _ in range(3):
                    self.spawn("drop", self.abs((head[0] + 4 * f, -5.5)),
                               (random.uniform(-30, 30) * s, -random.uniform(40, 90) * s), 0.5, g=300 * s)
            return (mk(hip, neck, sh, head, chain(sh, -p, UPPER, -p - 0.25, FORE, f),
                       chain(sh, PI - p, UPPER, PI - p - 0.25, FORE, f),
                       chain(hip, -PI / 2 + 0.12 + kick, THIGH, -PI / 2 + 0.12 + 1.4 * kick, SHIN, f),
                       chain(hip, -PI / 2 + 0.12 - kick, THIGH, -PI / 2 + 0.12 - 1.4 * kick, SHIN, f)),
                    "side", 30, props)
        hip = (-8 * f, 3 + 0.8 * math.sin(t * 3))      # treading water
        neck, sh, head = body(hip, 0.05, f)
        sc, lk = 0.35 * math.sin(t * 6), 0.3 * math.sin(t * 5)
        return (mk(hip, neck, sh, head, chain(sh, 1.4 + sc, UPPER, 1.6 + sc, FORE, f),
                   chain(sh, -1.4 - sc, UPPER, -1.6 - sc, FORE, f),
                   chain(hip, lk, THIGH, lk - 0.4, SHIN, f), chain(hip, -lk, THIGH, -lk - 0.4, SHIN, f)),
                "side", 14, props)

    # ---------------------------------------------------------- ctrl + wheel
    def pose_mime(self):         # zoom in: a mime hauling in an invisible rope, hand over hand
        f, v = self.f, self.mime
        n, u = math.floor(v), v - math.floor(v)
        e = u * u * (3 - 2 * u)                           # ease each stroke
        tug = math.sin(PI * u)                            # leans back hardest mid-stroke
        hip = (-23 * f - 1.5 * tug * f, 7 + 0.8 * tug)
        neck, sh, head = body(hip, -0.25 - 0.15 * tug, f)
        root = add(sh, (0, 3.5))                          # rope at chest height
        d = norm((-root[0], -root[1]))                    # the rope runs from his chest to the cursor
        up = (d[1], -d[0]) if -d[0] < 0 else (-d[1], d[0])
        pulling = add(root, mul(d, 16 - 10 * e))          # grips and hauls in...
        reaching = add(add(root, mul(d, 6 + 10 * e)), mul(up, 2.5 * tug))   # ...while the other reaches out
        h1, h2 = (pulling, reaching) if n % 2 == 0 else (reaching, pulling)
        return (mk(hip, neck, sh, head, arm_ik(sh, h1, f, 1), arm_ik(sh, h2, f, 1),
                   leg_ik(hip, (hip[0] + 6 * f, 24), f), leg_ik(hip, (hip[0] - 6 * f, 24), f)),
                "side", 26, [])

    def pose_panic(self):        # zoom out: sprinting straight at you, arms flailing, screaming
        t = self.t
        p = t * 16
        hip = (0.0, 14 - abs(math.sin(p)) * 1.5)
        sh, neck = (0.0, hip[1] - 11.5), (0.0, hip[1] - 14)
        head = (math.sin(t * 20) * 1.2, hip[1] - 19.5)

        def arm(d, ph):
            a = PI - 0.5 + 0.5 * math.sin(ph)
            e = (sh[0] + d * math.sin(a) * UPPER, sh[1] + math.cos(a) * UPPER)
            b = a + 0.5 * math.sin(ph * 2)
            return e, (e[0] + d * math.sin(b) * FORE, e[1] + math.cos(b) * FORE)

        def leg(d, up):
            return (hip[0] + d * 3.5, hip[1] + 9 - 5 * up), (hip[0] + d * 4, hip[1] + 17.5 - 8 * up)

        k = self.kscale
        pts = mk(hip, neck, sh, head, arm(1, p * 1.3), arm(-1, p * 1.3 + 2),
                 leg(1, max(0.0, math.sin(p))), leg(-1, max(0.0, -math.sin(p))))
        pts = {n: mul(q, k) for n, q in pts.items()}
        hd = pts["head"]
        if self.every("psweat", 0.15):
            self.sweat(hd, random.choice((-1, 1)))
        if self.every("aaah", 0.9):
            self.spawn("text", self.abs(add(hd, (random.uniform(-6, 6), -12 * k))), (0, -25 * self.s), 0.8,
                       text=random.choice(["AAAH!", "EEEK!", "NOOO!"]), size=7 * k, pop=True)
        return pts, "scream", 26, []

    # ---------------------------------------------------------- desktop icon carry
    def carry_frame(self):
        L, T, R, B = self.grab_box
        return (L + R) / 2, B, clamp((R - L) / 2 - 3, 4.0, 11.0)

    def pose_carry(self):        # dragging a desktop icon: hoisted overhead, waddling along
        t, p = self.t, self.drag_phase
        cx, B, hw = self.carry_frame()
        lift = min(1.0, (t - self.carry_t) / 0.25)        # squat, then heave it up
        moving = math.hypot(self.vx, self.vy) / self.s > 25
        sh = (cx + (math.sin(p) * 0.8 if moving else 0.0), B + 13 + (1 - lift) * 7)
        neck, head, hip = (sh[0], sh[1] - 2.5), (sh[0], sh[1] - 8), (sh[0], sh[1] + 11.5)
        l1 = max(0.0, math.sin(p)) * 3 if moving else 0.0
        l2 = max(0.0, -math.sin(p)) * 3 if moving else 0.0
        if moving and self.every("csweat", 0.7):
            self.sweat(head, random.choice((-1, 1)))
        return (mk(hip, neck, sh, head,
                   arm_ik(sh, (cx + hw, B + 0.5), 1, 1), arm_ik(sh, (cx - hw, B + 0.5), 1, -1),
                   leg_ik(hip, (hip[0] + 4.5, B + 42 - l1), 1, 1),
                   leg_ik(hip, (hip[0] - 4.5, B + 42 - l2), 1, -1)), "front", 30, [])

    def pose_setdown(self):      # dropped the icon: arms down, dust off hands
        st = self.t - self.setdown_t
        cx, B, hw = self.carry_frame()
        sh = (cx, B + 13)
        neck, head, hip = (cx, B + 10.5), (cx, B + 5), (cx, B + 24.5)
        if st < 0.25:
            hands = ((cx + hw, B + 8), (cx - hw, B + 8))
        else:
            c = math.sin(st * 30) * 2.5
            hands = ((cx + 1 + c, B + 19), (cx - 1 - c, B + 19))
            if self.every("dustoff", 0.12):
                self.spawn("dust", self.abs((cx, B + 18)), (random.uniform(-20, 20) * self.s, 15 * self.s),
                           0.3, r=0.6)
        return (mk(hip, neck, sh, head, arm_ik(sh, hands[0], 1, 1), arm_ik(sh, hands[1], 1, -1),
                   leg_ik(hip, (cx + 4.5, B + 42), 1, 1), leg_ik(hip, (cx - 4.5, B + 42), 1, -1)),
                "front", 20, [])

    def pose_drag(self):         # dragging: face the load, lean back, heave
        t, d = self.t, self.drag_dir
        f = -d
        moving = abs(self.vx) / self.s > 25
        shake = math.sin(t * 70) * 0.5
        hip = (11 * d + shake, 14)
        neck, sh, head = body(hip, -0.55, f)
        p = self.drag_phase
        sw = 0.25 * math.sin(p) if moving else 0.0
        if self.every("sweat", 0.25):
            self.sweat(head, d)
        if self.every("grunt", 2.2) and random.random() < 0.6:
            self.spawn("text", self.abs(add(head, (6 * d, -9))), (d * 8 * self.s, -14 * self.s), 0.8,
                       text=random.choice(["hnngh", "heave!", "ugh", "grr"]), size=6)
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, -0.8), f, 1), arm_ik(sh, (0, 0.8), f, 1),
                   chain(hip, 0.55 + sw, THIGH, 0.35 + sw, SHIN, f),
                   chain(hip, -0.15 - sw, THIGH, -0.05 - sw, SHIN, f)),
                "strain", 22, [("strain", head, d)])

    def pose_phew(self):         # let go of the drag: wipe brow
        t, f = self.t, self.f
        hip = (-12 * f, 14)
        neck, sh, head = body(hip, -0.1, f)
        wipe = math.sin((t - self.phew_t) * 14) * 1.2 * f
        return (mk(hip, neck, sh, head, chain(sh, 0.15, UPPER, 0.1, FORE, f),
                   arm_ik(sh, add(head, (1.5 * f + wipe, -2)), f, -1),
                   chain(hip, 0.2, THIGH, 0.1, SHIN, f),
                   chain(hip, -0.2, THIGH, -0.1, SHIN, f)), "closed", 14, [])

    def pose_chamber(self):      # right button held: kick chambered, guard up
        t, f = self.t, self.f
        c = min(1.0, (t - self.rpress_t) / 0.35)
        hip = (-14 * f, 13 + math.sin(t * 10) * 0.8)
        neck, sh, head = body(hip, -0.15 - 0.1 * c, f)
        return (mk(hip, neck, sh, head, arm_ik(sh, add(head, (4 * f, 2)), f, 1),
                   arm_ik(sh, add(head, (2 * f, 4)), f, 1),
                   chain(hip, 0.6 + 0.8 * c, THIGH, -0.3 - 0.6 * c, SHIN, f),
                   chain(hip, -0.05, THIGH, 0.0, SHIN, f)), "strain", 26, [])

    def pose_kick(self):         # right button released: THWACK
        kt, f = self.t - self.kick_at, self.f
        hip = (-13 * f, 12)
        neck, sh, head = body(hip, -0.5, f)
        if not self.kick_hit and kt >= 0.05:
            self.kick_hit = True
            self.impact(0.9, ["THWACK!", "BOOT!", "HI-YA!"])
        return (mk(hip, neck, sh, head, chain(sh, -0.9, UPPER, -0.3, FORE, f),
                   chain(sh, 1.2, UPPER, 1.6, FORE, f),
                   leg_ik(hip, (0, 0), f), chain(hip, -0.1, THIGH, 0.0, SHIN, f)),
                "side", 50 if kt < 0.15 else 14, [])

    def pose_climb(self):        # scroll up: hand-over-hand up the pole
        f, p = self.f, self.climb
        hip = (-5 * f, 13 - math.cos(2 * p) * 1.2)
        neck, sh, head = body(hip, 0.12, f)
        y1, y2 = -4 - 5 * math.sin(p), -4 - 5 * math.sin(p + PI)
        return (mk(hip, neck, sh, head, arm_ik(sh, (-0.6 * f, y1), f), arm_ik(sh, (-0.6 * f, y2), f),
                   leg_ik(hip, (0.3 * f, 24 - 2 * math.sin(p)), f),
                   leg_ik(hip, (-0.8 * f, 27 + 2 * math.sin(p)), f)), "side", 22,
                [("pole", -42, -p * 4, 46 + self.pole_vis)])          # climbing: grows at the bottom

    # Fire-pole hug, in 3D around a vertical pole: (a = out from the pole toward him, b = to his right, y = down)
    SLIDE_3D = {
        "hip": (4.5, 0.0, 14.5), "neck": (5.5, 0.0, 1.0), "sh": (5.4, 0.0, 3.5), "head": (6.5, 0.0, -4.5),
        "e1": (0.5, 6.0, 4.0), "h1": (-3.0, 1.3, 4.5),        # arms ring the pole at chest height,
        "e2": (0.5, -6.0, 6.5), "h2": (-3.0, -1.3, 7.0),      # hands meeting round the back
        "k1": (2.5, 5.0, 19.5), "f1": (-2.8, 1.0, 24.0),      # legs ring it lower down,
        "k2": (2.5, -5.0, 21.0), "f2": (-2.8, -1.0, 26.0),    # ankles crossed behind
    }

    def pose_slide(self):        # scroll down: fireman-sliding, circling the pole horizontally
        th = self.spin
        st, ct = math.sin(th), math.cos(th)
        pts, self.slide_z = {}, {}
        for name, (a, b, y) in self.SLIDE_3D.items():
            pts[name] = (a * st + b * ct, y)                  # screen x
            self.slide_z[name] = a * ct - b * st              # + = toward you, - = behind the pole
        facing = -ct                                          # he faces the pole: how much toward you
        if facing > 0.35:
            eyes = "front"
        elif facing < -0.35:
            eyes = "none"
        else:
            eyes, self.eye_f = "side", (-1 if st > 0 else 1)
        if self.every("friction", 0.25):                      # hot hands
            self.spawn("dust", self.abs((0.0, 5.0)), (random.uniform(-8, 8) * self.s, -20 * self.s), 0.35, r=0.6)
        return pts, eyes, 40, [("pole_wrap", -42 - self.pole_vis, th * 5, 46)]

    def pose_pencil(self):       # text I-beam: scribbling with a giant pencil
        t, f = self.t, self.f
        u = rot(norm((-0.25 * f, -1.0)), math.sin(t * 16) * 0.06)
        hip = (-16 * f, 6 + math.sin(t * 2) * 0.3)
        neck, sh, head = body(hip, 0.05, f)
        return (mk(hip, neck, sh, head, arm_ik(sh, mul(u, 8), f), arm_ik(sh, mul(u, 13), f),
                   chain(hip, 0.2, THIGH, 0.1, SHIN, f), chain(hip, -0.2, THIGH, -0.1, SHIN, f)),
                "side", 18, [("pencil", u)])

    def pose_point(self):        # link hand: hopping, pointing, very excited
        t, f = self.t, self.f
        hop = abs(math.sin(t * 7))
        hip = (-14 * f, 14 - hop * 3)
        neck, sh, head = body(hip, 0.15, f)
        af = arm_ik(sh, (-2.5 * f, 2.5), f)
        wave = PI - 0.4 + 0.3 * math.sin(t * 14)
        props = [("finger", af[1], (-0.6 * f, 0.6))]
        if math.sin(t * 3) > -0.3:
            props.append(("text", add(head, (1 * f, -11 - hop)), "!", 11))
        return (mk(hip, neck, sh, head, af, chain(sh, wave, UPPER, wave + 0.2, FORE, f),
                   chain(hip, 0.25 + 0.3 * hop, THIGH, 0.1 - 0.5 * hop, SHIN, f),
                   chain(hip, -0.2 + 0.2 * hop, THIGH, -0.1 - 0.5 * hop, SHIN, f)), "side", 20, props)

    def pose_nope(self):         # not-allowed: arms crossed, head shaking
        t = self.t
        hip = (15.0, 22.0)
        sh, neck = (15.0, 10.5), (15.0, 8.0)
        head = (15 + 1.6 * math.sin(t * 11), 2.5)
        stomp = max(0.0, math.sin(t * 5)) * 2.5
        return (mk(hip, neck, sh, head, rel(sh, (-6, 4.5), (4.5, 0.5)), rel(sh, (6, 4.5), (-4.5, 0.5)),
                   rel(hip, (3.5, 9), (6, 17.5)), rel(hip, (-3.5, 9 - stomp), (-6, 17.5 - stomp))),
                "angry", 16, [("nosign",)])

    def pose_stretch(self, ang):  # resize: pushing both ways
        k = 1 + 0.07 * math.sin(self.t * 4)
        hip, sh, neck, head = (0, 11.5), (0, 0), (0, -2.5), (0, -8)
        pts = mk(hip, neck, sh, head, ((9 * k, 0.6), (18 * k, 0)), ((-9 * k, 0.6), (-18 * k, 0)),
                 ((4.5, 20), (9 * k, 28)), ((-4.5, 20), (-9 * k, 28)))
        if ang:
            pts = {n: rot(p, ang) for n, p in pts.items()}
        u = rot((1, 0), ang)
        props = [("arrow", add(pts["h1"], mul(u, 1.5)), u),
                 ("arrow", add(pts["h2"], mul(u, -1.5)), mul(u, -1))]
        return pts, "squint", 14, props

    def pose_stretch_we(self):
        return self.pose_stretch(0.0)

    def pose_stretch_nwse(self):
        return self.pose_stretch(PI / 4)

    def pose_stretch_nesw(self):
        return self.pose_stretch(-PI / 4)

    def pose_stretch_ns(self):
        k = 1 + 0.06 * math.sin(self.t * 4)
        hip, sh, neck, head = (0, 6), (0, -5.5), (0, -8), (0, -13.5)
        pts = mk(hip, neck, sh, head, ((9.5, -10), (6.5, -20.5 * k)), ((-9.5, -10), (-6.5, -20.5 * k)),
                 ((2.5, 15), (1.5, 24 * k)), ((-2.5, 15), (-1.5, 24 * k)))
        return pts, "squint", 14, [("arrow", (0, -24 * k), (0, -1)), ("arrow", (0, 26 * k), (0, 1))]

    def pose_flex(self):         # move/size-all: flexing, ready to haul anything anywhere
        pump = 0.5 + 0.5 * math.sin(self.t * 5)
        hip, sh, neck, head = (0, 8), (0, -3.5), (0, -6), (0, -11.5)
        pts = mk(hip, neck, sh, head, ((9, -3.5), (9.5, -11.5 - 1.2 * pump)),
                 ((-9, -3.5), (-9.5, -11.5 - 1.2 * pump)),
                 ((6.5, 14.5), (8.5, 23)), ((-6.5, 14.5), (-8.5, 23)))
        props = [("arrow", (0, -20), (0, -1)), ("arrow", (0, 26), (0, 1)),
                 ("arrow", (-15, 7), (-1, 0)), ("arrow", (15, 7), (1, 0))]
        return pts, "front", 14, props

    def pose_huh(self):          # help: scratching head
        t, f = self.t, self.f
        hip = (-12 * f, 14)
        neck, sh, head = body(hip, -0.05, f)
        scr = math.sin(t * 16) * 0.8
        props = [("text", add(head, (0.5 * f, -12 + math.sin(t * 3) * 1.2)), "?", 11)]
        return (mk(hip, neck, sh, head, arm_ik(sh, (0, 0), f),
                   arm_ik(sh, add(head, (-1 * f, -5.5 + scr)), f, -1),
                   chain(hip, 0.18, THIGH, 0.1, SHIN, f), chain(hip, -0.18, THIGH, -0.1, SHIN, f)),
                "side", 16, props)

    def pose_aim(self):          # crosshair: kneeling with a spyglass
        t, f = self.t, self.f
        hip = (-22 * f, 22)
        neck, sh, head = body(hip, 0.35, f)
        eye = add(head, (2 * f, -0.5))
        v = rot(norm((-eye[0], -eye[1])), math.sin(t * 1.3) * 0.03)
        return (mk(hip, neck, sh, head, arm_ik(sh, add(eye, mul(v, 8)), f), arm_ik(sh, add(eye, mul(v, 4)), f),
                   leg_ik(hip, (hip[0] + 7 * f, 31), f),
                   ((hip[0] - 0.5 * f, 31), (hip[0] - 9.5 * f, 31))),
                "side", 14, [("cross",), ("scope", add(eye, mul(v, 1)), add(eye, mul(v, 10)))])

    def pose_hamster(self):      # busy: running in a hamster wheel
        t, f = self.t, self.f
        p = t * 13
        hip = (0, 6.5 - abs(math.sin(p)) * 1.2)
        neck, sh, head = body(hip, 0.25, f)
        sw = math.sin(p)
        if self.every("wsweat", 1.4):
            self.sweat(head, -f)
        return (mk(hip, neck, sh, head, chain(sh, 0.9 * sw, UPPER, 0.9 * sw + 1.4, FORE, f),
                   chain(sh, -0.9 * sw, UPPER, -0.9 * sw + 1.4, FORE, f),
                   self.run_leg(hip, p, f), self.run_leg(hip, p + PI, f)),
                "strain", 30, [("wheel", -f * t * 4.5)])

    def pose_jacks(self):        # app-starting: warming up with jumping jacks
        t = self.t
        c = (1 - math.cos(t * 7)) / 2
        hip = (14.0, 22 - 2.5 * c)
        sh, neck, head = (14.0, hip[1] - 11.5), (14.0, hip[1] - 14), (14.0, hip[1] - 19.5)
        a = 0.25 + 2.65 * c
        b = 0.06 + 0.36 * c
        arm = lambda d: rel(sh, (d * math.sin(a) * 9, math.cos(a) * 9), (d * math.sin(a) * 18, math.cos(a) * 18))
        leg = lambda d: rel(hip, (d * math.sin(b) * 9, math.cos(b) * 9), (d * math.sin(b) * 18, math.cos(b) * 18))
        return mk(hip, neck, sh, head, arm(1), arm(-1), leg(1), leg(-1)), "front", 30, []

    # ---------------------------------------------------------- drawing
    def render(self, cv, ox=0.0, oy=0.0, trail=True):
        """Draw him. trail=False leaves out the speedster trail (the overlay draws it in its own window)."""
        if trail:
            self.render_trail(cv, ox, oy)
        if not self.visible or self.pts is None:
            return
        s = self.s
        hx, hy = self.x - ox, self.y - oy
        sx, sy = self.shift
        P = lambda p: (hx + (p[0] + sx) * s, hy + (p[1] + sy) * s)
        W = max(2.0, 2.3 * s * self.kscale)
        OW = W + max(2.0, 1.5 * s)

        def line(a, b, w, col):
            cv.create_line(*P(a), *P(b), width=w, fill=col, capstyle="round")

        def stroke(a, b, w=W):
            line(a, b, w + (OW - W), DARK)
            line(a, b, w, ORANGE)

        def arrow(p, u, col=ORANGE):
            u = norm(u)
            n = (-u[1], u[0])
            tip, b1, b2 = add(p, mul(u, 5)), add(p, mul(n, 3.5)), add(p, mul(n, -3.5))
            cv.create_polygon(*P(tip), *P(b1), *P(b2), fill=col, outline=DARK, width=max(1.0, s))

        def circle(c, r, **kw):
            x, y = P(c)
            cv.create_oval(x - r * s, y - r * s, x + r * s, y + r * s, **kw)

        def prop(pr):
            kind = pr[0]
            if kind == "wheel":
                for d in (-1, 1):
                    stroke((0, 0), (d * 13, 33), W * 0.8)
                circle((0, 0), 24, outline=DARK, width=OW)
                circle((0, 0), 24, outline=WHEEL, width=W * 0.8)
                for i in range(8):
                    a = pr[1] + i * PI / 4
                    line((0, 0), (math.cos(a) * 23, math.sin(a) * 23), max(1.0, 0.8 * s), DARK)
                circle((0, 0), 2, fill=WHEEL, outline=DARK)
            elif kind in ("pole", "pole_front"):
                draw_pole(pr[1], pr[2], pr[3])
            elif kind != "pole_wrap":              # pole_wrap is drawn with the figure (see below)
                prop_more(pr)

        def draw_pole(top, off, bot):
            pw = W * 1.4
            line((0, top), (0, bot), pw + 2.5, DARK)
            line((0, top), (0, bot), pw, POLE)
            line((-0.35, top + 1), (-0.35, bot - 1), max(1.0, pw * 0.25), POLE_HI)
            y = top + 3 + (off % 8)                                 # marks slide past as he moves
            while y < bot - 2:
                line((-0.9, y), (0.9, y), max(1.0, 0.6 * s), POLE_MARK)
                y += 8
            line((-4, top), (4, top), W, DARK)                      # ceiling bracket
            line((-5, bot + 0.5), (5, bot + 0.5), W * 1.2, DARK)    # floor plate

        def prop_more(pr):
            kind = pr[0]
            if kind == "pencil":
                u = pr[1]
                n = (-u[1], u[0])
                tip, wood, top = (0, 0), mul(u, 4.5), mul(u, 26)
                rub = mul(u, 22.5)
                line(wood, top, W * 2.0 + 2, DARK)
                line(wood, rub, W * 2.0, PENCIL)
                line(rub, top, W * 2.0, PINK)
                cv.create_polygon(*P(tip), *P(add(wood, mul(n, 2.2))), *P(add(wood, mul(n, -2.2))),
                                  fill=WOOD, outline=DARK, width=max(1.0, s * 0.8))
                g = mul(u, 1.8)
                cv.create_polygon(*P(tip), *P(add(g, mul(n, 0.9))), *P(add(g, mul(n, -0.9))), fill=DARK, outline=DARK)
            elif kind == "nosign":
                circle((0, 0), 7, outline=DARK, width=2.2 * s + 2)
                line((-4.9, -4.9), (4.9, 4.9), 2.2 * s + 2, DARK)
                circle((0, 0), 7, outline=RED, width=2.2 * s)
                line((-4.9, -4.9), (4.9, 4.9), 2.2 * s, RED)
            elif kind == "cross":
                circle((0, 0), 5, outline=RED, width=max(1.5, s))
                for a in range(4):
                    u = rot((1, 0), a * PI / 2)
                    line(mul(u, 3), mul(u, 8), max(1.5, s), RED)
            elif kind == "scope":
                line(pr[1], pr[2], W * 1.9 + 2, DARK)
                line(pr[1], pr[2], W * 1.9, BRASS)
                circle(pr[2], 1.3, fill=SWEAT, outline=DARK)
            elif kind == "arrow":
                arrow(pr[1], pr[2])
            elif kind == "text":
                x, y = P(pr[1])
                outlined_text(cv, x, y, pr[2], pr[3] * s, YELLOW if pr[2] == "!" else ORANGE)
            elif kind == "finger":
                stroke(pr[1], pr[2], W * 0.75)
            elif kind == "strain":
                head, d = pr[1], pr[2]
                for i in (-1, 0, 1):
                    a = add(head, (d * 7, i * 3.5))
                    line(a, add(a, (d * 3.5, i * 1.2)), max(1.5, s), SPEED)
            elif kind == "speed":
                hip, f, sp = pr[1], pr[2], pr[3]
                for i, yy in enumerate((-12, -5, 2)):
                    a = (hip[0] - f * (8 + i * 2), hip[1] + yy)
                    b = (a[0] - f * (5 + 9 * sp), a[1])
                    line(a, b, max(1.5, s) + 2, DARK)
                    line(a, b, max(1.5, s), SPEED)
            elif kind == "stars":
                head, t, n = pr[1], pr[2], pr[3]
                for i in range(n):
                    a = t * 5 + i * math.tau / n
                    c = P(add(head, (math.cos(a) * 8, -6.5 + math.sin(a) * 2.4)))
                    pts = []
                    for j in range(10):
                        r = (2.4 if j % 2 == 0 else 1.0) * s
                        b = -PI / 2 + j * PI / 5 + t * 3
                        pts += [c[0] + math.cos(b) * r, c[1] + math.sin(b) * r]
                    cv.create_polygon(*pts, fill=YELLOW, outline=DARK, width=max(1.0, 0.6 * s))
            elif kind == "water":
                c, t = pr[1], pr[2]
                hw, ys, n = 36.0, -5.5, 24
                top, bot = [], []
                for i in range(n + 1):
                    xx = c - hw + 2 * hw * i / n
                    wx = self.x + (xx + sx) * s               # waves stay put in screen space
                    top.append((xx, ys + math.sin(wx / (7 * s) + t * 4)))
                    u = (xx - c) / hw
                    bot.append((xx, ys + 24 * math.sqrt(max(0.0, 1 - u * u))))
                poly = [v for q in top + bot[::-1] for v in P(q)]
                cv.create_polygon(*poly, fill=WATER, outline=DARK, width=max(1.0, 0.8 * s))
                cv.create_line(*[v for q in top for v in P(q)], fill=FOAM, width=max(1.5, s), smooth=True)
            elif kind == "swoosh":                   # trail of the roundhouse foot
                hip, a0, a1, f = pr[1], pr[2], pr[3], pr[4]
                n = 12
                pts = []
                for i in range(n + 1):
                    a = a0 + (a1 - a0) * i / n
                    pts += P(add(hip, (math.sin(a) * 19 * f, math.cos(a) * 19)))
                cv.create_line(*pts, width=max(2.0, 1.6 * s) + 2, fill=DARK, smooth=True, capstyle="round")
                cv.create_line(*pts, width=max(2.0, 1.6 * s), fill=SPEED, smooth=True, capstyle="round")
            elif kind == "bolts":                    # tiny lightning bolts crackling off his head
                head, t = pr[1], pr[2]
                rnd = random.Random(int(t * 18))     # re-rolls ~18 times a second: flicker
                for i in (-1, 0, 1):
                    if rnd.random() < 0.25:
                        continue
                    a = -PI / 2 + i * 1.05 + rnd.uniform(-0.3, 0.3)
                    u = (math.cos(a), math.sin(a))
                    n = (-u[1], u[0])
                    base = add(head, mul(u, HEAD_R + 0.4))
                    k = rnd.uniform(0.85, 1.15)
                    poly = [v for across, along in BOLT_SHAPE
                            for v in P(add(base, add(mul(u, along * 5.5 * k), mul(n, (across - 0.55) * 3.2 * k))))]
                    cv.create_polygon(*poly, fill=BOLT, outline=DARK, width=max(1.0, 0.5 * s))
            elif kind == "spark":
                c, t = pr[1], pr[2]
                for i in range(4):
                    u = rot((1, 0), t * 9 + i * PI / 2)
                    line(add(c, mul(u, 3.5)), add(c, mul(u, 6)), max(1.5, s) + 2, DARK)
                    line(add(c, mul(u, 3.5)), add(c, mul(u, 6)), max(1.5, s), YELLOW)

        for pr in self.props:
            if pr[0] in BACK_PROPS:
                prop(pr)

        # figure: all outlines first, then all fills, so each layer reads as one silhouette
        p = self.pts
        core = (("hip", "neck"),)
        limbs = (("sh", "e2"), ("e2", "h2"), ("hip", "k2"), ("k2", "f2"),
                 ("hip", "k1"), ("k1", "f1"), ("sh", "e1"), ("e1", "h1"))
        hc = P(p["head"])
        r, o = HEAD_R * s * self.kscale, (OW - W) / 2

        def figure(segs, head):
            for a, b in segs:
                line(a, b, OW, DARK)
            if head:
                cv.create_oval(hc[0] - r - o, hc[1] - r - o, hc[0] + r + o, hc[1] + r + o, fill=DARK, outline="")
            for a, b in segs:
                line(a, b, W, ORANGE)
            if head:
                cv.create_oval(hc[0] - r, hc[1] - r, hc[0] + r, hc[1] + r,
                               fill=ORANGE, outline="")
                self.draw_eyes(cv, hc)

        wrap = next((pr for pr in self.props if pr[0] == "pole_wrap"), None)
        mid = [pr for pr in self.props if pr[0] in MID_PROPS]
        if mid:                       # back arm, then the prop over its hand, then the rest of him
            back_arm = (("sh", "e2"), ("e2", "h2"))
            figure([(p[a], p[b]) for a, b in back_arm], False)
            for pr in mid:
                prop(pr)
            figure([(p[a], p[b]) for a, b in core + limbs if (a, b) not in back_arm], True)
        elif wrap and self.slide_z:     # split every bone where it passes the pole: back part, pole, front part
            z = self.slide_z
            back, front = [], []
            for a, b in core + limbs:
                pa, pb, za, zb = p[a], p[b], z[a], z[b]
                if (za < 0) == (zb < 0):
                    (back if za < 0 else front).append((pa, pb))
                else:
                    k = za / (za - zb)
                    m = (pa[0] + (pb[0] - pa[0]) * k, pa[1] + (pb[1] - pa[1]) * k)
                    (back if za < 0 else front).append((pa, m))
                    (back if zb < 0 else front).append((m, pb))
            head_front = z["head"] >= 0
            figure(back, not head_front)
            draw_pole(wrap[1], wrap[2], wrap[3])
            figure(front, head_front)
        else:
            figure([(p[a], p[b]) for a, b in core + limbs], True)
        if self.state == "mime":
            for hand in ("h1", "h2"):                         # clenched fists gripping the invisible rope
                fx, fy = P(p[hand])
                fr = 1.6 * s
                cv.create_oval(fx - fr, fy - fr, fx + fr, fy + fr, fill=ORANGE, outline=DARK, width=max(1.0, 0.7 * s))

        for pr in self.props:
            if pr[0] not in BACK_PROPS and pr[0] not in MID_PROPS:     # mid props were drawn with the figure
                prop(pr)

        for q in self.particles:
            u = q["age"] / q["life"]
            x, y = q["x"] - ox, q["y"] - oy
            k = q["k"]
            if k == "strike":
                continue             # drawn behind him, with the afterimages
            if k == "dust":
                rr = s * (1.2 + 2.8 * u) * q["r"]
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, fill=DUST, outline=DARK)
            elif k in ("sweat", "drop"):
                cv.create_oval(x - 1.3 * s, y - 1.8 * s, x + 1.3 * s, y + 1.8 * s,
                               fill=SWEAT if k == "sweat" else FOAM, outline=DARK)
            elif k == "text":
                size = q["size"] * s
                if q.get("pop"):
                    size *= 1.4 - 0.4 * min(1.0, u / 0.15)
                if q.get("grow"):
                    size *= 0.6 + 0.9 * u
                    x += math.sin(q["age"] * 5) * 2 * s
                outlined_text(cv, x, y, q["text"], size, YELLOW if q["text"] == "!" else ORANGE)
            elif k == "burst":
                big = q["r"]
                r1 = (5 + 18 * u) * s * big
                r2 = r1 + (10 * (1 - u) + 2) * s * big
                for i in range(10):
                    a = i / 10 * math.tau + 0.3
                    ca, sa = math.cos(a), math.sin(a)
                    pts = (x + ca * r1, y + sa * r1, x + ca * r2, y + sa * r2)
                    cv.create_line(*pts, width=W + 2, fill=DARK, capstyle="round")
                    cv.create_line(*pts, width=W, fill=YELLOW, capstyle="round")

    def next_id(self):
        self.serial += 1
        return self.serial

    @property
    def has_trail(self):
        return bool(self.ghosts) or any(q["k"] == "strike" for q in self.particles)

    def render_trail(self, cv, ox=0.0, oy=0.0):
        """The speedster trail, where it happened on screen: afterimages, then lightning strikes."""
        for g in self.ghosts:
            self.draw_ghost(cv, g, ox, oy)
        for q in self.particles:
            if q["k"] == "strike":
                self.draw_strike(cv, q, ox, oy)

    # Each afterimage / strike looks the same until its key changes, so the overlay only redraws it then.
    def ghost_key(self, g):
        return int(clamp((self.t - g["t"]) / self.GHOST_LIFE, 0.0, 0.999) * len(GHOST))

    def strike_key(self, q):
        if q["age"] < self.STRIKE_LIVE:
            return ("live", int(q["age"] * 30) % 3 == 2, q["age"] < 0.14)     # strobe, ground flash
        return ("fade", int(min(0.999, (q["age"] - self.STRIKE_LIVE) / self.STRIKE_FADE) * len(STRIKE_GHOST)))

    def draw_ghost(self, cv, g, ox, oy, tag=""):
        """A fading afterimage of where he just was."""
        s = self.s
        step = self.ghost_key(g)
        u = (step + 0.5) / len(GHOST)
        sx, sy, gp = g["shift"][0], g["shift"][1], g["pts"]
        P = lambda p: (g["x"] - ox + (p[0] + sx) * s, g["y"] - oy + (p[1] + sy) * s)
        col, w = GHOST[step], max(2.0, 2.3 * s) * (1 - 0.35 * u)
        for a, b in (("hip", "neck"), ("sh", "e2"), ("e2", "h2"), ("hip", "k2"), ("k2", "f2"),
                     ("hip", "k1"), ("k1", "f1"), ("sh", "e1"), ("e1", "h1")):
            cv.create_line(*P(gp[a]), *P(gp[b]), width=w, fill=col, capstyle="round", tags=tag)
        hx, hy = P(gp["head"])
        r = HEAD_R * s * (1 - 0.15 * u)
        cv.create_oval(hx - r, hy - r, hx + r, hy + r, fill=col, outline="", tags=tag)

    def draw_strike(self, cv, q, ox, oy, tag=""):
        """A lightning strike where it hit the ground, then its fading afterimage."""
        s = self.s
        key = self.strike_key(q)
        x, y = q["x"] - ox, q["y"] - oy
        main, forks = strike_shape(q["seed"], q["h"])
        paths = [(main, 1.0)] + [(fk, 0.55) for fk in forks]
        flat = lambda path: [v for px, py in path for v in (x + px * s, y + py * s)]
        w = max(3.2, 2.1 * s)
        line = lambda pts, width, col: cv.create_line(*pts, width=width, fill=col, capstyle="round",
                                                      joinstyle="miter", tags=tag)
        if key[0] == "fade":                     # afterimage, fading over STRIKE_FADE
            u = (key[1] + 0.5) / len(STRIKE_GHOST)
            for path, k_w in paths:
                line(flat(path), w * k_w * (1 - 0.4 * u), STRIKE_GHOST[key[1]])
            return
        if key[1]:
            return                               # strobe: off this beat
        for path, k_w in paths:
            line(flat(path), w * k_w + 2.5, DARK)
            line(flat(path), w * k_w, BOLT)
        line(flat(main), max(1.0, w * 0.35), "white")
        if key[2]:                               # flash where it hits the ground
            for a in (-2.8, -2.2, -1.57, -0.94, -0.35):
                d = (math.cos(a), math.sin(a))
                seg = [x + d[0] * 2.5 * s, y + d[1] * 2.5 * s, x + d[0] * 8 * s, y + d[1] * 8 * s]
                line(seg, w * 0.7 + 2, DARK)
                line(seg, w * 0.7, BOLT)

    def draw_eyes(self, cv, hc):
        s, f, e = self.s, self.f, self.eyes
        if e in ("side", "front") and (self.t % 3.3) < 0.1:
            e = "closed" if e == "side" else "closed2"
        if self.state == "drag":
            f = -self.drag_dir
        elif self.state == "slide":
            f = self.eye_f
        er = max(1.0, 0.85 * s)
        x, y = hc
        dot = lambda cx, cy, rr=er: cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=DARK, outline="")
        ln = lambda *c: cv.create_line(*c, width=max(1.0, 0.7 * s), fill=DARK)
        if e == "side":
            dot(x + 1.9 * f * s, y - 0.6 * s)
        elif e == "wide":
            dot(x + 1.9 * f * s, y - 0.8 * s, er * 1.4)
        elif e in ("front", "angry"):
            for d in (-1, 1):
                dot(x + d * 1.7 * s, y - 0.3 * s)
                if e == "angry":
                    ln(x + d * 0.6 * s, y - 1.6 * s, x + d * 3.0 * s, y - 2.8 * s)
        elif e == "closed":
            ln(x + 0.6 * f * s, y - 0.4 * s, x + 3.0 * f * s, y - 0.4 * s)
        elif e == "closed2":
            for d in (-1, 1):
                ln(x + d * 0.8 * s, y - 0.3 * s, x + d * 2.8 * s, y - 0.3 * s)
        elif e == "strain":
            ln(x + 0.9 * f * s, y - 1.7 * s, x + 2.9 * f * s, y - 0.5 * s, x + 0.9 * f * s, y + 0.6 * s)
        elif e == "scream":
            k = self.kscale
            for d in (-1, 1):
                dot(x + d * 1.8 * s * k, y - 1.3 * s * k, er * 1.3 * k)
            cv.create_oval(x - 1.3 * s * k, y + 0.6 * s * k, x + 1.3 * s * k, y + 3.2 * s * k, fill=DARK, outline="")
        elif e == "dizzy":
            k = 0.9 * s
            for d in (-1, 1):
                cx, cy = x + d * 1.8 * s, y - 0.4 * s
                ln(cx - k, cy - k, cx + k, cy + k)
                ln(cx - k, cy + k, cx + k, cy - k)
        elif e == "squint":
            for d in (-1, 1):
                ln(x + d * 0.7 * s, y - 1.5 * s, x + d * 2.6 * s, y - 0.4 * s, x + d * 0.7 * s, y + 0.7 * s)


# ------------------------------------------------------------------ Windows plumbing
def dpi_scale():
    """Make the process DPI-aware (so mouse coords are real pixels) and return dpi/96."""
    if sys.platform != "win32":
        return 1.0
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        return ctypes.windll.user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


def run_overlay(scale, keep_pointer):
    import ctypes
    import threading
    from ctypes import wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.CreateMutexW(None, False, "Local\\StickCursorSingleton")
    if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
        print("StickManCursor is already running.")
        return

    s = scale * dpi_scale()

    LRESULT = ctypes.c_ssize_t

    class POINT(ctypes.Structure):
        _fields_ = [("x", wt.LONG), ("y", wt.LONG)]

    class CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", ctypes.c_void_p), ("pt", POINT)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class RECT(ctypes.Structure):
        _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)]

    class LVHITTESTINFO(ctypes.Structure):
        _fields_ = [("pt", POINT), ("flags", wt.UINT), ("iItem", ctypes.c_int),
                    ("iSubItem", ctypes.c_int), ("iGroup", ctypes.c_int)]

    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    user32.MonitorFromPoint.argtypes = [POINT, wt.DWORD]
    user32.MonitorFromPoint.restype = wt.HANDLE
    user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MONITORINFO)]
    user32.WindowFromPoint.argtypes = [POINT]
    user32.WindowFromPoint.restype = wt.HWND
    user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
    user32.FindWindowW.restype = wt.HWND
    user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
    user32.FindWindowExW.restype = wt.HWND
    user32.IsWindow.argtypes = [wt.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.ScreenToClient.argtypes = user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(POINT)]
    user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
                                           ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype = LRESULT
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
    kernel32.VirtualAllocEx.restype = ctypes.c_void_p
    kernel32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
    kernel32.WriteProcessMemory.argtypes = kernel32.ReadProcessMemory.argtypes = [
        wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
    user32.LoadCursorW.restype = ctypes.c_void_p
    user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.SetSystemCursor.argtypes = [ctypes.c_void_p, wt.DWORD]
    user32.CreateCursor.argtypes = [wt.HINSTANCE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_void_p, ctypes.c_void_p]
    user32.CreateCursor.restype = ctypes.c_void_p
    user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
    user32.SetWindowPos.argtypes = [wt.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    user32.GetAncestor.restype = wt.HWND
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HMODULE
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_long.argtypes = [wt.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_long.restype = ctypes.c_ssize_t

    cursor_ids = {32512: "arrow", 32513: "ibeam", 32514: "wait", 32515: "cross", 32516: "up",
                  32642: "nwse", 32643: "nesw", 32644: "we", 32645: "ns", 32646: "sizeall",
                  32648: "no", 32649: "hand", 32650: "appstarting", 32651: "help",
                  32671: "pin", 32672: "person"}
    handle_names = {}
    for cid, name in cursor_ids.items():
        h = user32.LoadCursorW(None, cid)
        if h:
            handle_names[h] = name

    def restore_cursors():
        user32.SystemParametersInfoW(0x57, 0, None, 0)       # SPI_SETCURSORS

    def dot_cursor(blank=False):
        """32x32 mono cursor: a 5x5 black dot with a white ring (hotspot in the middle), or nothing."""
        and_mask, xor_mask = bytearray(b"\xff" * 128), bytearray(128)
        for y in range(0 if blank else 5):
            for x in range(5):
                if (x in (0, 4)) and (y in (0, 4)):
                    continue
                i, bit = y * 4 + x // 8, 0x80 >> (x % 8)
                and_mask[i] &= ~bit & 0xFF
                if x in (0, 4) or y in (0, 4):
                    xor_mask[i] |= bit                      # white ring
        a = (ctypes.c_ubyte * 128).from_buffer_copy(and_mask)
        b = (ctypes.c_ubyte * 128).from_buffer_copy(xor_mask)
        return user32.CreateCursor(None, 2, 2, 32, 32, a, b)

    pointer_hidden = [False]
    pointer_look = [None]            # what the system pointers currently are: None, "dot" or "blank"

    def set_pointer(look):
        if look == pointer_look[0]:
            return
        if look is None:
            restore_cursors()
        else:
            for cid in cursor_ids:
                user32.SetSystemCursor(dot_cursor(blank=(look == "blank")), cid)
        pointer_look[0] = look

    def hide_pointer(on):
        pointer_hidden[0] = on
        set_pointer("dot" if on else None)

    class Input(threading.Thread):
        """Low-level mouse hook (for the wheel) + global hotkeys, on its own message loop."""

        def __init__(self):
            super().__init__(daemon=True)
            self.wheel = 0
            self.zoom = 0
            self.quit = False
            self.toggle = False
            self.tid = 0
            self.ready = threading.Event()

        def run(self):
            self.tid = kernel32.GetCurrentThreadId()
            mods = 0x0001 | 0x0002 | 0x4000        # Alt | Ctrl | NoRepeat
            user32.RegisterHotKey(None, 1, mods, ord("Q"))
            user32.RegisterHotKey(None, 2, mods, ord("P"))
            self.proc = HOOKPROC(self.hook)
            self.h = user32.SetWindowsHookExW(14, self.proc, kernel32.GetModuleHandleW(None), 0)
            self.ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:          # WM_HOTKEY
                    if msg.wParam == 1:
                        self.quit = True
                    elif msg.wParam == 2:
                        self.toggle = True
            if self.h:
                user32.UnhookWindowsHookEx(self.h)
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)

        def hook(self, code, wparam, lparam):
            if code == 0 and wparam in (0x020A, 0x020E):     # WM_MOUSEWHEEL / WM_MOUSEHWHEEL
                info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                if wparam == 0x020A and user32.GetAsyncKeyState(0x11) & 0x8000:    # Ctrl held: zoom
                    self.zoom += delta
                else:
                    self.wheel += delta
            return user32.CallNextHookEx(None, code, wparam, lparam)

    def walls_at(x, y):
        """Edges of the cursor's monitor that are real screen edges (no other monitor beyond)."""
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(user32.MonitorFromPoint(POINT(x, y), 2), ctypes.byref(mi)):
            return {}
        r = mi.rcMonitor
        free = lambda px, py: not user32.MonitorFromPoint(POINT(px, py), 0)    # MONITOR_DEFAULTTONULL
        w = {}
        if free(r.left - 1, y):
            w["left"] = r.left
        if free(r.right, y):
            w["right"] = r.right - 1
        if free(x, r.top - 1):
            w["top"] = r.top
        if free(x, r.bottom):
            w["bottom"] = r.bottom - 1
        return w

    class DesktopIcons:
        """Asks Explorer's desktop list view which icon is under a point, and where it is."""

        def __init__(self):
            self.lv = self.proc = self.mem = None

        def find_lv(self):
            dv = user32.FindWindowExW(user32.FindWindowW("Progman", None), None, "SHELLDLL_DefView", None)
            w = None
            while not dv:
                w = user32.FindWindowExW(None, w, "WorkerW", None)
                if not w:
                    return None
                dv = user32.FindWindowExW(w, None, "SHELLDLL_DefView", None)
            return user32.FindWindowExW(dv, None, "SysListView32", None)

        def ready(self):
            if self.lv and self.mem and user32.IsWindow(self.lv):
                return True
            self.close()
            self.lv = self.find_lv()
            if not self.lv:
                return False
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(self.lv, ctypes.byref(pid))
            self.proc = kernel32.OpenProcess(0x0008 | 0x0010 | 0x0020, False, pid.value)   # VM op/read/write
            if self.proc:
                self.mem = kernel32.VirtualAllocEx(self.proc, None, 4096, 0x3000, 0x04)
            return bool(self.mem)

        def send(self, msg, wparam, buf):
            kernel32.WriteProcessMemory(self.proc, self.mem, ctypes.byref(buf), ctypes.sizeof(buf), None)
            res = ctypes.c_size_t()
            if not user32.SendMessageTimeoutW(self.lv, msg, wparam, self.mem, 0x0002, 60, ctypes.byref(res)):
                return None
            kernel32.ReadProcessMemory(self.proc, self.mem, ctypes.byref(buf), ctypes.sizeof(buf), None)
            return ctypes.c_ssize_t(res.value).value

        def icon_at(self, x, y):
            """Screen rect (l, t, r, b) of the desktop icon image under (x, y), else None."""
            if not self.ready() or user32.WindowFromPoint(POINT(x, y)) != self.lv:
                return None
            p = POINT(x, y)
            user32.ScreenToClient(self.lv, ctypes.byref(p))
            idx = self.send(0x1012, 0, LVHITTESTINFO(p))                 # LVM_HITTEST
            if idx is None or idx < 0:
                return None
            rc = RECT(1)                                                  # LVIR_ICON
            if self.send(0x100E, idx, rc) is None:                        # LVM_GETITEMRECT
                return None
            o = POINT(0, 0)
            user32.ClientToScreen(self.lv, ctypes.byref(o))
            side = max(16, min(rc.right - rc.left, rc.bottom - rc.top) - 4)   # the square image in the cell
            cx, top = (rc.left + rc.right) / 2 + o.x, rc.top + o.y + 2
            return (cx - side / 2, top, cx + side / 2, top + side)

        def close(self):
            if self.mem:
                kernel32.VirtualFreeEx(self.proc, self.mem, 0, 0x8000)
            if self.proc:
                kernel32.CloseHandle(self.proc)
            self.lv = self.proc = self.mem = None

    icons = DesktopIcons()
    hover = [None, 0.0]          # last icon rect under the cursor, when it was checked
    was_down = [False]

    swapped = bool(user32.GetSystemMetrics(23))                  # SM_SWAPBUTTON
    vk_primary, vk_secondary = (0x02, 0x01) if swapped else (0x01, 0x02)

    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", KEY)
    root.config(bg=KEY)
    half = int(100 * s)
    size = half * 2
    cv = tk.Canvas(root, width=size, height=size, bg=KEY, highlightthickness=0, bd=0)
    cv.pack()
    root.geometry(f"{size}x{size}+0+0")
    root.deiconify()
    root.update()
    def click_through(win):
        h = user32.GetAncestor(win.winfo_id(), 2)                # GA_ROOT
        ex = get_long(h, -20)                                    # GWL_EXSTYLE
        # LAYERED | TRANSPARENT (click-through) | TOOLWINDOW | NOACTIVATE | TOPMOST
        set_long(h, -20, ex | 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8)
        return h

    hwnd = click_through(root)

    # The speedster trail (afterimages, lightning strikes) stays where it happened on screen, so it gets
    # its own click-through window covering every monitor, under the little window that follows the cursor.
    def virtual_screen():
        return tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))   # SM_X/Y/CX/CYVIRTUALSCREEN

    vscr = [virtual_screen(), 0.0]
    troot = tk.Toplevel(root)
    troot.withdraw()
    troot.title("StickManCursor trail")
    troot.overrideredirect(True)
    troot.attributes("-topmost", True)
    troot.attributes("-transparentcolor", KEY)
    troot.config(bg=KEY)
    vx, vy, vw, vh = vscr[0]
    tcv = tk.Canvas(troot, width=vw, height=vh, bg=KEY, highlightthickness=0, bd=0)
    tcv.pack()
    troot.geometry(f"{vw}x{vh}+{vx}+{vy}")
    troot.deiconify()
    troot.update()
    click_through(troot)
    drawn = {}                       # afterimage / strike id -> the look it was last drawn with

    def draw_trail():
        """Redraw only the afterimages and strikes whose look changed: the window is huge, repaints are not free."""
        ox, oy = vscr[0][0], vscr[0][1]
        alive = {}
        for g in stick.ghosts:
            tag, key = f"g{g['id']}", stick.ghost_key(g)
            alive[tag] = key
            if drawn.get(tag) != key:
                tcv.delete(tag)
                stick.draw_ghost(tcv, g, ox, oy, tag)
        for q in stick.particles:
            if q["k"] == "strike":
                tag, key = f"s{q['id']}", stick.strike_key(q)
                alive[tag] = key
                if drawn.get(tag) != key:
                    tcv.delete(tag)
                    stick.draw_strike(tcv, q, ox, oy, tag)
        for tag in drawn.keys() - alive.keys():
            tcv.delete(tag)
        drawn.clear()
        drawn.update(alive)

    inp = Input()
    inp.start()
    inp.ready.wait(2)
    stick = Stick(s)
    stick.dbl_time = user32.GetDoubleClickTime() / 1000.0
    restore_cursors()                    # in case a previous run died with the dot installed
    if not keep_pointer:
        hide_pointer(True)

    ci = CURSORINFO()
    pt = POINT()
    last = [time.perf_counter()]
    winmm = ctypes.WinDLL("winmm")
    winmm.timeBeginPeriod(1)             # 1 ms timer resolution so after() can hit 60 fps
    log_path = os.path.join(os.environ.get("TEMP", "."), "stickcursor.log")

    def tick():
        now = time.perf_counter()
        try:
            frame(now)
        except Exception:
            with open(log_path, "a") as fh:
                fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc())
        if not inp.quit:
            spent = time.perf_counter() - now
            root.after(max(1, int(1000 / 60 - spent * 1000)), tick)

    def frame(now):
        dt = clamp(now - last[0], 1 / 240, 0.1)
        last[0] = now
        if inp.quit:
            root.destroy()
            return
        if inp.toggle:
            inp.toggle = False
            hide_pointer(not pointer_hidden[0])
        ci.cbSize = ctypes.sizeof(CURSORINFO)   # Windows zeroes this on every call
        if user32.GetCursorInfo(ctypes.byref(ci)):
            x, y = ci.pt.x, ci.pt.y
        else:
            user32.GetCursorPos(ctypes.byref(pt))
            x, y = pt.x, pt.y
        w, inp.wheel = inp.wheel, 0
        z, inp.zoom = inp.zoom, 0
        lmb = bool(user32.GetAsyncKeyState(vk_primary) & 0x8000)
        grab = None
        if lmb and not was_down[0]:                       # just pressed: on a desktop icon?
            try:
                r = icons.icon_at(x, y) or hover[0]
            except Exception:
                r = hover[0]
            if r and r[0] - 3 <= x <= r[2] + 3 and r[1] - 3 <= y <= r[3] + 3:
                grab = (r[0] - x, r[1] - y, r[2] - x, r[3] - y)
        elif not lmb and now - hover[1] > 0.1:
            hover[1] = now
            try:
                hover[0] = icons.icon_at(x, y)
            except Exception:
                hover[0] = None
        was_down[0] = lmb
        stick.update(dt, x, y, lmb=lmb,
                     rmb=bool(user32.GetAsyncKeyState(vk_secondary) & 0x8000),
                     shape=handle_names.get(ci.hCursor, "arrow"), wheel=w,
                     visible=bool(ci.flags & 1), walls=walls_at(x, y), grab=grab, zoom=z)
        if pointer_hidden[0]:
            set_pointer("blank" if stick.hide_dot else "dot")
        ox, oy = x - half, y - half
        cv.delete("all")
        stick.render(cv, ox, oy, trail=False)
        if now - vscr[1] > 2.0:                          # monitors added / rearranged?
            vscr[1] = now
            v = virtual_screen()
            if v != vscr[0]:
                vscr[0] = v
                tcv.config(width=v[2], height=v[3])
                troot.geometry(f"{v[2]}x{v[3]}+{v[0]}+{v[1]}")
                tcv.delete("all")
                drawn.clear()
        if drawn or stick.has_trail:
            draw_trail()
        # HWND_TOPMOST, SWP_NOSIZE | SWP_NOACTIVATE
        user32.SetWindowPos(hwnd, -1, ox, oy, 0, 0, 0x0001 | 0x0010)

    try:
        root.after(1, tick)
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        restore_cursors()
        winmm.timeEndPeriod(1)
        icons.close()
        if inp.tid:
            user32.PostThreadMessageW(inp.tid, 0x0012, 0, 0)       # WM_QUIT


# ------------------------------------------------------------------ gallery
def gallery_demos():
    def at(dx=0.0, dy=0.0, **kw):
        return lambda T, dt, cx, cy, s: dict(x=cx + dx * s, y=cy + dy * s, **kw)

    def run(T, dt, cx, cy, s):
        return dict(x=cx + tri(T / 1.3) * 50 * s, y=cy - 6 * s)

    def dangle(T, dt, cx, cy, s):
        return dict(x=cx + 6 * s, y=cy - 24 * s + tri(T / 0.75) * 24 * s)

    def slam(T, dt, cx, cy, s):
        return dict(x=cx + 10 * s, y=cy - 6 * s, lmb=(T % 2.0) < 0.9)

    def taps(T, dt, cx, cy, s):
        return dict(x=cx + 10 * s, y=cy - 6 * s, lmb=(T % 0.8) < 0.07)

    def drag(T, dt, cx, cy, s):
        u = T % 4.0
        if u < 0.35:
            x, down = 35, True
        elif u < 2.0:
            x, down = 35 - (u - 0.35) / 1.65 * 70, True
        elif u < 3.2:
            x, down = -35, False
        elif u < 3.7:
            x, down = -35 + (u - 3.2) / 0.5 * 70, False
        else:
            x, down = 35, False
        return dict(x=cx + x * s, y=cy - 4 * s, lmb=down)

    def kick(T, dt, cx, cy, s):
        return dict(x=cx + 12 * s, y=cy - 6 * s, rmb=(T % 1.8) < 0.7)

    def climb(T, dt, cx, cy, s):
        u = T % 3.6
        ticked = math.floor(T / 0.12) != math.floor((T - dt) / 0.12)
        w = 0
        if ticked and u < 1.6:
            w = 120
        elif ticked and 1.8 < u < 3.4:
            w = -120
        return dict(x=cx, y=cy - 4 * s, wheel=w)

    def path(u, keys):
        for (t0, x0, y0), (t1, x1, y1) in zip(keys, keys[1:]):
            if u <= t1:
                k = (u - t0) / (t1 - t0) if t1 > t0 else 1.0
                return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        return keys[-1][1], keys[-1][2]

    def carry(T, dt, cx, cy, s):
        n, u = divmod(T, 5.0)
        a, b = (28, -28) if int(n) % 2 == 0 else (-28, 28)
        x, _ = path(u, [(0, a, 0), (0.15, a, 0), (1.8, b, 0)])
        return dict(x=cx + x * s, y=cy - 12 * s, lmb=u < 1.8, grab=(-19 * s, -20 * s, 19 * s, 18 * s))

    def bonk(T, dt, cx, cy, s):
        x, y = path(T % 7.0, [(0, 20, 0), (0.6, 20, 0), (0.85, -66, 0), (3.2, -66, 0), (3.6, 0, 0),
                              (3.9, 0, 0), (4.1, 0, -48), (6.6, 0, -48), (7.0, 20, 0)])
        return dict(x=cx + x * s, y=cy + y * s, walls={"left": cx - 66 * s, "top": cy - 48 * s})

    def swim(T, dt, cx, cy, s):
        u = T % 6.0
        x = tri(u / 3.0) * 35 if u < 3.0 else 35.0
        return dict(x=cx + x * s, y=cy + 30 * s, walls={"bottom": cy + 30 * s})

    def zoomer(sign):
        def f(T, dt, cx, cy, s):
            u = T % 3.0
            step = 0.35 if sign > 0 else 0.18
            ticked = math.floor(T / step) != math.floor((T - dt) / step)
            return dict(x=cx + (16 if sign > 0 else 4) * s, y=cy - (14 if sign > 0 else 2) * s, zoom=sign * 120 if (ticked and u < 2.2) else 0)
        return f

    def clicks(n):
        def f(T, dt, cx, cy, s):
            u = T % (2.2 + 0.4 * n)
            return dict(x=cx + 12 * s, y=cy - 6 * s, lmb=any(i * 0.18 <= u < i * 0.18 + 0.06 for i in range(n)))
        return f

    def flash(T, dt, cx, cy, s):      # dash across the cell, then reset unseen
        u = T % 1.1
        dash = u < 0.45
        return dict(x=cx + (-62 + 124 * u / 0.45 if dash else -62) * s, y=cy - 6 * s, visible=dash)

    def idle(T, dt, cx, cy, s):
        u = T % 16.0
        jig = math.sin((u - 15) / 0.4 * PI) * 25 if 15 < u < 15.4 else 0.0
        return dict(x=cx + 6 * s + jig * s, y=cy - 8 * s)

    return [
        ("Desktop icon: pick up & carry", carry, {}),
        ("Screen edge: BONK, woozy", bonk, {}),
        ("Bottom edge: swim", swim, {}),
        ("Ctrl+scroll up: mime pulls a rope", zoomer(1), {}),
        ("Ctrl+scroll down: PANIC!", zoomer(-1), {}),
        ("Run: follows your direction", run, {}),
        ("Very fast: speedster", flash, {"flash_speed": 120.0}),
        ("Fast vertical: hang on!", dangle, {}),
        ("Click & hold, release: SLAM", slam, {}),
        ("Quick clicks", taps, {}),
        ("Double-click: jab + kick", clicks(2), {}),
        ("Triple-click: + roundhouse", clicks(3), {}),
        ("Drag: strain & heave", drag, {}),
        ("Right-click: kick", kick, {}),
        ("Scroll: climb up / fire-pole down", climb, {"pole_max": 15.0}),
        ("Idle: bored, sits, naps", idle, {"idle_speed": 2.5}),
        ("Text (I-beam): giant pencil", at(10, 0, shape="ibeam"), {}),
        ("Link (hand): pointing!", at(12, -6, shape="hand"), {}),
        ("Busy: hamster wheel", at(0, -8, shape="wait"), {}),
        ("App starting: warm-up", at(-8, -10, shape="appstarting"), {}),
        ("Not allowed: nope", at(-8, -10, shape="no"), {}),
        ("Resize left/right", at(0, -6, shape="we"), {}),
        ("Resize up/down", at(0, -2, shape="ns"), {}),
        ("Resize diagonal \\", at(0, -4, shape="nwse"), {}),
        ("Resize diagonal /", at(0, -4, shape="nesw"), {}),
        ("Move: flex", at(0, -4, shape="sizeall"), {}),
        ("Help: huh?", at(12, -6, shape="help"), {}),
        ("Precision: spyglass", at(10, -10, shape="cross"), {}),
    ]


def draw_folder(cv, L, T, R, B, s):
    """A fake desktop icon for the carry demo."""
    w, h = R - L, B - T
    cv.create_polygon(L, T + 0.1 * h, L + 0.4 * w, T + 0.1 * h, L + 0.5 * w, T + 0.24 * h, R, T + 0.24 * h,
                      R, B, L, B, fill="#d9a531", outline="#6b4c0c")
    cv.create_rectangle(L, T + 0.34 * h, R, B, fill=FOLDER, outline="#6b4c0c")
    cv.create_text((L + R) / 2, B + 7 * s, text="Stuff", font=("Segoe UI", -int(8 * s)), fill="#888")


def draw_backdrop(cv, inp, key, icon_at, x0, y0, cw, ch, s):
    """Dashed screen edges and the carried desktop icon behind a demo cell."""
    for e, v in inp.get("walls", {}).items():
        if e in ("left", "right"):
            cv.create_line(v, y0, v, y0 + ch - 18 * s, fill="#77778a", dash=(4, 3), width=2)
        else:
            cv.create_line(x0, v, x0 + cw, v, fill="#77778a", dash=(4, 3), width=2)
    if "grab" in inp:
        g = inp["grab"]
        if inp["lmb"] or key not in icon_at:
            icon_at[key] = (inp["x"], inp["y"])
        ix, iy = icon_at[key]
        draw_folder(cv, ix + g[0], iy + g[1], ix + g[2], iy + g[3], s)


def draw_dot(cv, st, s):
    """The real pointer position, unless this pose hides it."""
    if st.visible and not st.hide_dot:
        r = 2 * s
        cv.create_oval(st.x - r, st.y - r, st.x + r, st.y + r, fill="black", outline="white")


def run_gallery(scale):
    s = scale * dpi_scale()
    demos = gallery_demos()
    cols = 5
    rows = math.ceil(len(demos) / cols)
    cw, ch, top = int(150 * s), int(122 * s), int(34 * s)
    root = tk.Tk()
    root.title("StickManCursor: pose gallery")
    cv = tk.Canvas(root, width=cols * cw, height=rows * ch + top, bg="#141418", highlightthickness=0)
    cv.pack()
    sticks = [Stick(s, **kw) for _, _, kw in demos]
    icon_at = {}                                   # fake desktop icon per carry cell
    t0 = last = time.perf_counter()

    def tick():
        nonlocal last
        now = time.perf_counter()
        dt = clamp(now - last, 1 / 240, 0.1)
        last = now
        T = now - t0
        cv.delete("all")
        outlined_text(cv, cols * cw / 2, top / 2, "StickManCursor  -  every pose, live", 15 * s)
        cells = []
        for i, ((label, script, _), st) in enumerate(zip(demos, sticks)):
            col, row = i % cols, i // cols
            x0, y0 = col * cw, top + row * ch
            light = (col + row) % 2 == 1
            cv.create_rectangle(x0, y0, x0 + cw, y0 + ch, fill="#efe9e1" if light else "#22222a", outline="")
            cells.append((x0, y0, light, label))
            inp = script(T, dt, x0 + cw / 2, y0 + ch / 2 - 8 * s, s)
            draw_backdrop(cv, inp, i, icon_at, x0, y0, cw, ch, s)
            st.update(dt, **inp)
        for st in sticks:
            st.render(cv)
            draw_dot(cv, st, s)
        for x0, y0, light, label in cells:
            cv.create_text(x0 + cw / 2, y0 + ch - 9 * s, text=label, font=("Segoe UI", -int(10 * s)),
                           fill="#444" if light else "#bbb")
        root.after(16, tick)

    root.after(1, tick)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Orange stick-figure mouse cursor.")
    ap.add_argument("--gallery", action="store_true", help="show every pose in a window instead")
    ap.add_argument("--scale", type=float, default=None, help="figure size (default 1.25; gallery 1.6)")
    ap.add_argument("--keep-pointer", action="store_true",
                    help="keep the normal Windows pointer instead of the small precision dot")
    a = ap.parse_args()
    if a.gallery:
        run_gallery(a.scale or 1.6)
    elif sys.platform == "win32":
        run_overlay(a.scale or 1.25, a.keep_pointer)
    else:
        sys.exit("The live cursor needs Windows. Try --gallery.")


if __name__ == "__main__":
    main()
