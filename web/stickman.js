/*! StickManCursor for the web - https://github.com/thyrian99/StickManCursor - MIT License
 *
 * An orange stick figure that *is* your mouse cursor. Drop it into any page:
 *
 *   <script src="stickman.js" defer></script>
 *
 * Options (data- attributes on the script tag):
 *   data-scale="1.25"            figure size
 *   data-keep-cursor="true"      leave the normal pointer visible (he just follows it)
 *   data-reduced-motion="ignore" run even when the visitor asked for reduced motion
 *
 * The edges of the browser window act as the screen edges: he bonks into the top, left and
 * right, and swims along the bottom. Cursor poses come from the CSS cursor of whatever is under
 * the pointer (links, text, resize handles, cursor: wait ...). Touch-only devices are left alone.
 *
 * window.StickMan.stop() / .start() / .busy(true|false)
 */
(function () {
  'use strict';
  if (window.StickMan) return;

  const script = document.currentScript;
  const opt = (script && script.dataset) || {};

  // ---------------------------------------------------------------- palette
  const ORANGE = '#ff7a1a', DARK = '#3a1a05', YELLOW = '#ffd23f', SWEAT = '#7fd3ff', RED = '#e8322b';
  const PENCIL = '#f7c948', WOOD = '#f3d1a0', PINK = '#ff8fa3', WHEEL = '#ffd2a6', POLE = '#d6dbe1';
  const POLE_HI = '#ffffff', POLE_MARK = '#8d96a1', DUST = '#e9d6c4', BRASS = '#c08a3e', SPEED = '#ffb27a';
  const WATER = '#2f9be0', FOAM = '#c9f0ff';
  // a lightning bolt, [across, along]: base at the head, tip pointing away
  const BOLT_SHAPE = [[0.3, 0], [1, 0], [0.65, 0.45], [1, 0.45], [0.2, 1], [0.45, 0.55], [0.1, 0.55]];
  const GHOST_LIFE = 0.5, GHOST_EVERY = 0.03, FLASH_SPEED = 1300;
  const STRIKE_LIVE = 0.4, STRIKE_FADE = 1.0;   // a strike crackles, then its afterimage fades   // speedster: design units / second

  // bone lengths in design units (scaled to pixels at draw time)
  const HEAD_R = 5, TORSO = 14, UPPER = 9, FORE = 9, THIGH = 9, SHIN = 9;
  const PI = Math.PI, TAU = 2 * Math.PI;
  const { sin, cos, min, max, hypot, atan2, acos, sqrt, floor, exp, round } = Math;
  const fabs = Math.abs;

  // ---------------------------------------------------------------- geometry
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
  const mul = (a, k) => [a[0] * k, a[1] * k];
  const rot = (p, a) => { const c = cos(a), s = sin(a); return [p[0] * c - p[1] * s, p[0] * s + p[1] * c]; };
  const norm = (v) => { const d = hypot(v[0], v[1]) || 1; return [v[0] / d, v[1] / d]; };
  const uniform = (a, b) => a + Math.random() * (b - a);
  const choice = (arr) => arr[floor(Math.random() * arr.length)];
  const pmod = (a, b) => ((a % b) + b) % b;
  function seeded(seed) {           // small deterministic PRNG, so the bolts flicker at a steady rate
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // two bones by absolute angle: 0 = straight down, + = toward facing
  function chain(root, a1, l1, a2, l2, f) {
    const j = [root[0] + sin(a1) * l1 * f, root[1] + cos(a1) * l1];
    return [j, [j[0] + sin(a2) * l2 * f, j[1] + cos(a2) * l2]];
  }

  // two-bone IK; bend = +1/-1 picks which side the middle joint goes
  function ik(root, target, l1, l2, bend) {
    const dx = target[0] - root[0], dy = target[1] - root[1];
    const a = atan2(dy, dx);
    const d = clamp(hypot(dx, dy), fabs(l1 - l2) + 1e-3, l1 + l2 - 1e-3);
    const ca = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d);
    const ang = a + acos(clamp(ca, -1, 1)) * bend;
    return [[root[0] + cos(ang) * l1, root[1] + sin(ang) * l1], [root[0] + cos(a) * d, root[1] + sin(a) * d]];
  }
  const armIk = (sh, t, f, bend = 1) => ik(sh, t, UPPER, FORE, bend * f);
  const legIk = (hip, t, f, bend = 1) => ik(hip, t, THIGH, SHIN, -bend * f);

  // -> [neck, shoulder, head centre] for a torso leaning `lean` rad forward
  function body(hip, lean, f) {
    const dx = sin(lean) * f, dy = -cos(lean);
    const at = (L) => [hip[0] + dx * L, hip[1] + dy * L];
    return [at(TORSO), at(TORSO - 2.5), at(TORSO + HEAD_R + 0.5)];
  }
  const mk = (hip, neck, sh, head, af, ab, lf, lb) => ({
    hip, neck, sh, head, e1: af[0], h1: af[1], e2: ab[0], h2: ab[1], k1: lf[0], f1: lf[1], k2: lb[0], f2: lb[1],
  });
  const rel = (root, a, b) => [add(root, a), add(root, b)];

  // cursor shape -> pose
  const SHAPE_STATE = {
    ibeam: 'pencil', hand: 'point', no: 'nope', we: 'stretch_we', ns: 'stretch_ns', nwse: 'stretch_nwse',
    nesw: 'stretch_nesw', sizeall: 'flex', help: 'huh', cross: 'aim', appstarting: 'jacks', wait: 'hamster',
  };
  // states where the precision dot is hidden: the figure alone marks the spot
  const NO_DOT = new Set(['climb', 'slide', 'pencil', 'hamster', 'mime', 'panic', 'stand', 'tap', 'sit', 'sleep']);
  const BACK_PROPS = new Set(['wheel', 'pole', 'nosign', 'cross']);
  const MID_PROPS = new Set(['pencil']);   // drawn between the back arm and the rest of him
  const COMBO_DUR = { jab: 0.2, kick: 0.3, roundhouse: 0.55 };
  const COMBO_HIT = { jab: 0.35, kick: 0.4, roundhouse: 0.55 };
  // fire-pole hug in 3D around a vertical pole: [a = out from the pole toward him, b = to his right, y = down]
  const SLIDE_3D = {
    hip: [4.5, 0, 14.5], neck: [5.5, 0, 1], sh: [5.4, 0, 3.5], head: [6.5, 0, -4.5],
    e1: [0.5, 6, 4], h1: [-3, 1.3, 4.5], e2: [0.5, -6, 6.5], h2: [-3, -1.3, 7],
    k1: [2.5, 5, 19.5], f1: [-2.8, 1, 24], k2: [2.5, -5, 21], f2: [-2.8, -1, 26],
  };
  const RUN_ON = 110, RUN_OFF = 50, MIN_WINDUP = 0.12, SLAM_DUR = 0.42, KICK_DUR = 0.4, PHEW_DUR = 0.9;

  // a jagged lightning bolt (design units, tip at 0,0, top h above) plus a couple of forks
  function strikeShape(seed, h) {
    const rnd = seeded(seed);
    const n = 8, main = [];
    for (let i = 0; i <= n; i++) {
      const k = i / n;
      const jag = i === n ? 0 : (rnd() * 2 - 1) * h * 0.09 * (0.4 + 0.6 * (1 - k));
      main.push([jag, -h * (1 - k)]);
    }
    const starts = [2, 3, 4, 5];
    const forks = [];
    for (let j = 0; j < 2; j++) {
      const i = starts.splice(floor(rnd() * starts.length), 1)[0];
      let [x, y] = main[i];
      const d = rnd() < 0.5 ? -1 : 1;
      const fork = [[x, y]];
      for (let m = 0; m < 3; m++) {
        x += d * h * (0.05 + rnd() * 0.03);
        y += h * (0.06 + rnd() * 0.04);
        fork.push([x, y]);
      }
      forks.push(fork);
    }
    return [main, forks];
  }

  // ---------------------------------------------------------------- the little guy
  class Stick {
    constructor(scale = 1.25) {
      this.s = scale;
      this.poleMax = 50;
      this.idleSpeed = 1;
      this.t = 0;
      this.x = this.y = null;
      this.vx = this.vy = this.speed = 0;
      this.f = 1;
      this.running = false;
      this.runPhase = 0;
      this.idle = 0;
      this.lmb = this.rmb = false;
      this.pressT = this.rpressT = 0;
      this.pressXY = [0, 0];
      this.dragging = false;
      this.dragDir = 1;
      this.dragPhase = 0;
      this.slamAt = null;
      this.slamHit = false;
      this.slamCharge = 0;
      this.kickAt = null;
      this.kickHit = false;
      this.phewT = -99;
      this.wheelT = -99;
      this.climbTarget = this.climb = 0;
      this.spinTarget = this.spin = 0;
      this.scrollDir = 1;
      this.poleExtra = this.poleVis = 0;
      this.visible = true;
      this.shape = 'arrow';
      this.state = 'stand';
      this.pts = null;
      this.eyes = 'side';
      this.props = [];
      this.particles = [];
      this.timers = {};
      this.walls = {};
      this.touch = new Set();
      this.shift = [0, 0];
      this.bonkT = this.bonkEnd = -99;
      this.bonkEdge = 'left';
      this.bonkHit = true;
      this.dizzy = 0;
      this.grabBox = null;
      this.carryT = this.setdownT = -99;
      this.swimPhase = 0;
      this.atBottom = false;
      this.slideZ = null;
      this.eyeF = 1;
      this.dblTime = 0.5;
      this.clicks = 0;
      this.combo = [];
      this.zoomT = -99;
      this.zoomDir = 1;
      this.approach = 0;
      this.mime = this.mimeTarget = 0;
      this.kscale = 1;
      this.flash = false;               // top speed: lightning on his head
      this.trail = false;               // twice that: leave afterimages and lightning strikes
      this.ghosts = [];                 // afterimages left behind at top speed
    }

    get hideDot() { return NO_DOT.has(this.state); }

    every(name, period) {
      if (this.t - (name in this.timers ? this.timers[name] : -99) >= period) {
        this.timers[name] = this.t;
        return true;
      }
      return false;
    }

    abs(p) { return [this.x + (p[0] + this.shift[0]) * this.s, this.y + (p[1] + this.shift[1]) * this.s]; }

    spawn(k, xy, v = [0, 0], life = 0.5, kw = {}) {
      this.particles.push(Object.assign({ k, x: xy[0], y: xy[1], vx: v[0], vy: v[1], age: 0, life }, kw));
    }

    sweat(head, away) {
      const s = this.s;
      this.spawn('sweat', this.abs(add(head, [away * 3, -3])),
        [away * uniform(35, 80) * s, -uniform(40, 80) * s], 0.6, { g: 320 * s });
    }

    impact(big, words) {
      const s = this.s, x = this.x, y = this.y;
      this.spawn('burst', [x, y], [0, 0], 0.28, { r: big });
      this.spawn('text', [x + uniform(-6, 6) * s, y - 20 * s], [0, -22 * s], 0.7,
        { text: choice(words), size: 9 * big, pop: true });
      for (const d of [-1, 1]) {
        for (let i = 0; i < 2; i++) {
          this.spawn('dust', [x + d * 3 * s, y + 2 * s], [d * uniform(30, 70) * s, -uniform(5, 25) * s], 0.35, { r: 1 });
        }
      }
    }

    // a native HTML drag started after the press: carry what was picked up
    setGrab(box) {
      this.grabBox = box.map((v) => v / this.s);
      if (!this.dragging) {
        this.dragging = true;
        this.carryT = this.t;
      }
    }

    // ------------------------------------------------------------ update
    update(dt, x, y, o) {
      const lmb = !!o.lmb, rmb = !!o.rmb, wheel = o.wheel || 0, zoom = o.zoom || 0;
      const s = this.s;
      this.t += dt;
      const t = this.t;
      if (this.x === null) { this.x = x; this.y = y; }
      const dx = x - this.x, dy = y - this.y;
      this.x = x; this.y = y;
      const k = 1 - exp(-dt / 0.06);
      this.vx += (dx / dt - this.vx) * k;
      this.vy += (dy / dt - this.vy) * k;
      this.speed = hypot(this.vx, this.vy) / s;
      const dist = hypot(dx, dy) / s;
      this.visible = o.visible !== false;
      this.shape = o.shape || 'arrow';

      // window edges: bonk on left/top/right, swim along the bottom
      const W = (this.walls = o.walls || {});
      const touch = new Set();
      if ('left' in W && x <= W.left) touch.add('left');
      if ('right' in W && x >= W.right) touch.add('right');
      if ('top' in W && y <= W.top) touch.add('top');
      if ('bottom' in W && y >= W.bottom) touch.add('bottom');
      for (const [e, toward] of [['left', -this.vx], ['right', this.vx], ['top', -this.vy]]) {
        if (touch.has(e) && !this.touch.has(e) && toward / s > 40 && !(lmb || rmb)) this.bonk(e);
      }
      this.touch = touch;
      this.atBottom = touch.has('bottom');
      this.swimPhase += dt * (5 + min(this.speed, 400) / 70);

      // left button: press = wind up, move while held = drag, release = slam / phew
      if (lmb && !this.lmb) {
        const near = hypot(x - this.pressXY[0], y - this.pressXY[1]) < 8 * s;
        this.clicks = t - this.pressT < this.dblTime && near ? this.clicks + 1 : 1;
        this.pressT = t;
        this.pressXY = [x, y];
        if (this.clicks >= 2) this.addCombo(this.clicks);
        this.dragging = false;
        this.slamAt = null;
        this.grabBox = o.grab ? o.grab.map((v) => v / s) : null;
        this.setdownT = this.phewT = -99;
      }
      if (lmb && !this.dragging && hypot(x - this.pressXY[0], y - this.pressXY[1]) > 6 * s) {
        this.dragging = true;
        this.carryT = t;
        this.dragDir = x >= this.pressXY[0] ? 1 : -1;
      }
      if (lmb && this.dragging && fabs(this.vx) / s > 30) this.dragDir = this.vx > 0 ? 1 : -1;
      if (this.lmb && !lmb) {
        if (this.dragging && this.grabBox) {
          this.setdownT = t;
        } else if (this.dragging) {
          this.phewT = t;
          if (this.pts) this.sweat(this.pts.head, this.dragDir);
        } else if (this.clicks < 2) {
          const held = t - this.pressT;
          this.slamAt = t + max(0, MIN_WINDUP - held);
          this.slamHit = false;
          this.slamCharge = min(1, held / 0.5);
        }
        this.dragging = false;
      }

      // right button: chamber a kick, release = kick
      if (rmb && !this.rmb) { this.rpressT = t; this.kickAt = null; }
      if (this.rmb && !rmb) { this.kickAt = t + max(0, 0.1 - (t - this.rpressT)); this.kickHit = false; }
      this.lmb = lmb;
      this.rmb = rmb;

      if (zoom) {
        this.zoomT = t;
        this.zoomDir = zoom > 0 ? 1 : -1;
        if (zoom > 0) this.mimeTarget += fabs(zoom) / 120;
        else this.approach = min(0.9, this.approach + 0.12 * fabs(zoom) / 120);
      }
      this.mime += (this.mimeTarget - this.mime) * (1 - exp(-dt * 10));
      if (wheel) {
        this.wheelT = t;
        this.scrollDir = wheel > 0 ? 1 : -1;
        if (wheel > 0) this.climbTarget += (wheel / 120) * 1.3;
        else this.spinTarget += (-wheel / 120) * 1.1;
        this.poleExtra = min(this.poleMax, this.poleExtra + (3 * fabs(wheel)) / 120);
      } else if (t - this.wheelT > 0.45) {
        this.poleExtra *= exp(-dt * 3);
      }
      this.climb += (this.climbTarget - this.climb) * (1 - exp(-dt * 12));
      this.spin += (this.spinTarget - this.spin) * (1 - exp(-dt * 8));
      this.poleVis += (this.poleExtra - this.poleVis) * (1 - exp(-dt * 10));

      this.running = this.speed > (this.running ? RUN_OFF : RUN_ON);
      if (fabs(this.vx) / s > 50 && !lmb) this.f = this.vx > 0 ? 1 : -1;
      this.runPhase += min(dist * 0.22, dt * 24);
      if (lmb && this.dragging) this.dragPhase += min(dist * 0.3, dt * 14);

      const active = this.speed > 15 || lmb || rmb || t - max(this.wheelT, this.zoomT) < 0.5;
      this.idle = active ? 0 : this.idle + dt * this.idleSpeed;

      const prev = this.state;
      this.state = this.pickState();
      const [pts, eyes, rate, props] = this['pose_' + this.state]();
      this.eyes = eyes;
      this.props = props;
      if ((prev === 'sit' || prev === 'sleep') && this.state !== 'sit' && this.state !== 'sleep' && this.pts) {
        this.spawn('text', this.abs(add(this.pts.head, [0, -11])), [0, -30 * s], 0.55, { text: '!', size: 12, pop: true });
      }

      if (this.state !== 'panic') this.approach *= exp(-dt * 3);
      const ktarget = this.state === 'panic' ? 1 + this.approach : 1;
      this.kscale += (ktarget - this.kscale) * (1 - exp(-dt * 12));
      const need = this.wallShift(pts);
      if (this.state === 'bonk') {
        this.shift = need;
        if (!this.bonkHit) this.bonkImpact(pts, need);
      } else {
        const a = 1 - exp(-dt * 25);
        this.shift = [this.shift[0] + (need[0] - this.shift[0]) * a, this.shift[1] + (need[1] - this.shift[1]) * a];
      }

      if (this.pts === null) {
        this.pts = {};
        for (const n in pts) this.pts[n] = pts[n].slice();
      } else {
        const a = 1 - exp(-dt * rate);
        for (const n in pts) {
          const c = this.pts[n], g = pts[n];
          this.pts[n] = [c[0] + (g[0] - c[0]) * a, c[1] + (g[1] - c[1]) * a];
        }
      }

      // top speed: lightning on his head, afterimages left behind
      this.flash = this.state === 'run' && this.speed > FLASH_SPEED * (this.flash ? 0.7 : 1);
      this.trail = this.flash && this.speed > 2 * FLASH_SPEED * (this.trail ? 0.85 : 1);
      if (this.trail && this.every('ghost', GHOST_EVERY)) {
        const copy = {};
        for (const n in this.pts) copy[n] = this.pts[n].slice();
        this.ghosts.push({ t, x, y, shift: this.shift.slice(), pts: copy });
      }
      this.ghosts = this.ghosts.filter((g) => t - g.t < GHOST_LIFE).slice(-24);

      for (const p of this.particles) {
        p.age += dt;
        p.vy += (p.g || 0) * dt;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
      }
      this.particles = this.particles.filter((p) => p.age < p.life);
    }

    pickState() {
      const t = this.t;
      if (this.combo.length && t < this.comboEnd() && !(this.lmb && this.dragging)) return 'combo';
      if (this.slamAt !== null && t >= this.slamAt) {
        if (t - this.slamAt < SLAM_DUR) return 'slam';
        this.slamAt = null;
      }
      if (this.kickAt !== null && t >= this.kickAt) {
        if (t - this.kickAt < KICK_DUR) return 'kick';
        this.kickAt = null;
      }
      if (this.lmb || this.slamAt !== null) {
        if (this.lmb && this.dragging) return this.grabBox ? 'carry' : 'drag';
        return 'windup';
      }
      if (this.rmb || this.kickAt !== null) return 'chamber';
      if (t < this.bonkEnd) return t - this.bonkT < 0.35 ? 'bonk' : 'woozy';
      if (this.grabBox && t - this.setdownT < 0.7) return 'setdown';
      if (t - this.phewT < PHEW_DUR) return 'phew';
      if (t - this.zoomT < 0.6) return this.zoomDir > 0 ? 'mime' : 'panic';
      if (this.atBottom) return 'swim';
      if (t - this.wheelT < 0.45) return this.scrollDir > 0 ? 'climb' : 'slide';
      if (this.shape === 'wait') return 'hamster';
      if (this.running) return fabs(this.vy) > 1.4 * fabs(this.vx) ? 'dangle' : 'run';
      if (this.shape in SHAPE_STATE) return SHAPE_STATE[this.shape];
      if (this.idle < 4) return 'stand';
      if (this.idle < 12) return 'tap';
      if (this.idle < 28) return 'sit';
      return 'sleep';
    }

    // ------------------------------------------------------------ poses
    // Each returns [points, eyes, blend-rate, props]. Points are relative to the hotspot in
    // design units; poses are authored facing right and mirrored by f.

    runLeg(hip, ph, f) {
      const th = 0.8 * sin(ph);
      return chain(hip, th, THIGH, th - (0.25 + 1.3 * max(0, cos(ph))), SHIN, f);
    }

    pose_stand() {
      const t = this.t, f = this.f;
      const hip = [-12 * f, 14 + sin(t * 2.2) * 0.4];
      const [neck, sh, head] = body(hip, 0.05, f);
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f), chain(sh, -0.18, UPPER, -0.05, FORE, f),
        chain(hip, 0.18, THIGH, 0.1, SHIN, f), chain(hip, -0.18, THIGH, -0.1, SHIN, f)), 'side', 16, []];
    }

    pose_tap() {                 // bored: hand on hip, foot tapping, looking around
      const t = this.t, f = this.f;
      const hip = [-12 * f, 14];
      let [neck, sh, head] = body(hip, 0, f);
      head = [head[0] + sin(t * 0.9) * 0.9, head[1]];
      const tap = max(0, sin(t * 9));
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f), armIk(sh, [hip[0] - 2.5 * f, hip[1] - 1.5], f, 1),
        chain(hip, 0.28, THIGH, 0.28 - 0.55 * tap, SHIN, f), chain(hip, -0.12, THIGH, -0.08, SHIN, f)), 'side', 14, []];
    }

    pose_sit() {                 // sat down next to the pointer
      const t = this.t, f = this.f, g = 32;
      const hip = [-14 * f, g - 1];
      let [neck, sh, head] = body(hip, -0.15, f);
      head = [head[0], head[1] + max(0, sin(t * 0.8))];
      const lf = legIk(hip, [hip[0] + 14 * f, g], f);
      const lb = legIk(hip, [hip[0] + 15.5 * f, g + 0.5], f);
      return [mk(hip, neck, sh, head, armIk(sh, add(lf[0], [f, 0]), f), armIk(sh, [hip[0] - 6 * f, g], f, -1), lf, lb),
        'side', 6, []];
    }

    pose_sleep() {               // lying down, snoring
      const t = this.t, f = this.f, g = 32;
      const hip = [6 * f, g - 2.5 + sin(t * 1.6) * 0.4];
      const [neck, sh, head] = body(hip, -PI / 2 + 0.15, f);
      if (this.every('z', 1.1)) {
        this.spawn('text', this.abs(add(head, [2 * f, -6])), [10 * this.s, -18 * this.s], 1.8, { text: 'z', size: 6, grow: true });
      }
      return [mk(hip, neck, sh, head, armIk(sh, add(head, [-f, 4.5]), f), armIk(sh, add(hip, [-3 * f, -2.5]), f, -1),
        legIk(hip, [hip[0] + 17.5 * f, g - 1.5], f), legIk(hip, [hip[0] + 13 * f, g - 1.5], f)), 'closed', 5, []];
    }

    pose_sprint() {              // top speed: classic speedster form - leaning in, arms pumping, legs a blur
      const f = this.f, t = this.t;
      const p = t * 30;
      const hip = [-13 * f, 13.5 - fabs(sin(p)) * 1.2];
      const [neck, sh, head] = body(hip, 0.7, f);       // head first at the pointer
      const arm = (ph) => {      // elbows bent, fists driving up past the face and back past the hip
        const ua = 0.3 + 1.1 * sin(ph);
        return chain(sh, ua, UPPER, ua + 1.5, FORE, f);
      };
      const leg = (ph) => {      // long reach forward, knee driving through
        const th = 0.35 + 0.95 * sin(ph);
        return chain(hip, th, THIGH, th - (0.2 + 1.2 * max(0, cos(ph))), SHIN, f);
      };
      if (this.trail && this.every('strike', 0.08) && Math.random() < 0.65) {   // lightning strikes behind
        this.spawn('strike', this.abs([hip[0] - f * uniform(12, 30), 32]), [0, 0], STRIKE_LIVE + STRIKE_FADE,
          { h: uniform(70, 95), seed: floor(Math.random() * 2 ** 30) });
      }
      return [mk(hip, neck, sh, head, arm(p + PI), arm(p), leg(p), leg(p + PI)), 'strain', 45,
        [['speed', hip, f, 1], ['bolts', head, t]]];
    }

    pose_run() {                 // carrying the pointer like a torch
      if (this.flash) return this.pose_sprint();
      const f = this.f, p = this.runPhase;
      const sp = clamp(this.speed / 900, 0, 1);
      const hip = [-13 * f, 15 - fabs(sin(p)) * 1.6];
      const [neck, sh, head] = body(hip, 0.22 + 0.3 * sp, f);
      const sw = sin(p);
      const lf = this.runLeg(hip, p, f), lb = this.runLeg(hip, p + PI, f);
      if (this.speed > 250 && this.every('dust', 0.08)) {
        const foot = cos(p) < 0 ? lf[1] : lb[1];
        this.spawn('dust', this.abs(foot), [-f * 20 * this.s, -15 * this.s], 0.35, { r: 1 });
      }
      const props = sp > 0.3 ? [['speed', hip, f, sp]] : [];
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f), chain(sh, -0.9 * sw, UPPER, -0.9 * sw + 1.4, FORE, f), lf, lb),
        'side', 26, props];
    }

    pose_dangle() {              // mostly-vertical flinging: hang on for dear life
      const t = this.t, f = this.f;
      const hip = [-11 * f, 25];
      const [neck, sh, head] = body(hip, 0.05, f);
      let lf, lb, eyes, free;
      if (this.vy > 0) {
        const w = sin(t * 18);
        lf = chain(hip, 0.6 * w, THIGH, 0.6 * w - 0.7, SHIN, f);
        lb = chain(hip, -0.6 * w, THIGH, -0.6 * w - 0.7, SHIN, f);
        eyes = 'wide';
        const fl = PI - 0.7 + 0.5 * sin(t * 13);           // falling: free arm flails up overhead
        free = chain(sh, -fl, UPPER, -fl - 0.4, FORE, f);
      } else {
        const w = sin(t * 6) * 0.1;
        lf = chain(hip, 0.08 + w, THIGH, 0.05 + w, SHIN, f);
        lb = chain(hip, -0.08 + w, THIGH, -0.05 + w, SHIN, f);
        eyes = 'side';
        const fl = 0.45 + 0.35 * sin(t * 13);              // yanked upward: free arm trails below
        free = chain(sh, -fl, UPPER, -fl + 0.5 * sin(t * 13 + 1.2), FORE, f);
      }
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f, 1), free, lf, lb), eyes, 22, []];
    }

    pose_windup() {              // button held: fist cocked over the head
      const t = this.t, f = this.f;
      const c = min(1, (t - this.pressT) / 0.5);
      const shake = c > 0.5 ? sin(t * 90) * 0.7 : 0;
      const hip = [-14 * f + shake, 14 + 3 * c];
      const [neck, sh, head] = body(hip, -0.12 - 0.22 * c, f);
      const ua = PI + 0.15 + 0.5 * c;
      const af = chain(sh, ua, UPPER, ua + 0.6 + 0.9 * c, FORE, f);
      const props = c >= 1 ? [['spark', af[1], t]] : [];
      return [mk(hip, neck, sh, head, af, chain(sh, 0.9, UPPER, 1.6, FORE, f),
        legIk(hip, [hip[0] + 6 * f, 32], f), legIk(hip, [hip[0] - 6 * f, 32], f)), c > 0.5 ? 'strain' : 'side', 30, props];
    }

    pose_slam() {                // released: WHAM
      const st = this.t - this.slamAt, f = this.f;
      const air = st < 0.14;
      const hip = air ? [-11 * f, 3] : [-12 * f, 15];
      const [neck, sh, head] = body(hip, air ? 0.5 : 0.35, f);
      if (!this.slamHit && st >= 0.05) {
        this.slamHit = true;
        this.impact(0.75 + 0.55 * this.slamCharge, ['BAM!', 'WHAM!', 'POW!', 'SLAM!', 'THUD!']);
      }
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f, -1), chain(sh, -1.1, UPPER, -0.5, FORE, f),
        air ? chain(hip, 0.9, THIGH, -0.2, SHIN, f) : legIk(hip, [hip[0] + 6 * f, 32], f),
        air ? chain(hip, 0.3, THIGH, -0.6, SHIN, f) : legIk(hip, [hip[0] - 6 * f, 32], f)), 'side', air ? 60 : 18, []];
    }

    // ------------------------------------------------------------ double / triple click combo
    comboEnd() {
      const last = this.combo[this.combo.length - 1];
      return last[1] + COMBO_DUR[last[0]];
    }

    addCombo(n) {
      const t = this.t;
      const running = this.combo.length > 0 && t < this.comboEnd();
      let moves, start;
      if (n === 2) { moves = ['jab', 'kick']; start = t; this.combo = []; }              // jab + quick kick
      else if (n === 3 && running) { moves = ['roundhouse']; start = this.comboEnd(); }   // tack a roundhouse on
      else if (n === 3) { moves = ['jab', 'kick', 'roundhouse']; start = t; this.combo = []; }
      else return;
      for (const m of moves) {
        this.combo.push([m, start, false]);
        start += COMBO_DUR[m];
      }
    }

    pose_combo() {
      const t = this.t, f = this.f;
      const cur = this.combo.find((c) => c[1] <= t && t < c[1] + COMBO_DUR[c[0]]) || this.combo[this.combo.length - 1];
      const move = cur[0];
      const u = clamp((t - cur[1]) / COMBO_DUR[move], 0, 1);
      if (!cur[2] && u >= COMBO_HIT[move]) {
        cur[2] = true;
        const hit = { jab: [0.6, ['JAB!', 'POW!']], kick: [0.85, ['KICK!', 'BAP!']], roundhouse: [1.35, ['HI-YAH!', 'WHAPOW!']] }[move];
        this.impact(hit[0], hit[1]);
      }
      const props = [];
      let hip, neck, sh, head, af, ab, lf, lb;
      if (move === 'jab') {                    // front fist snaps out to the spot and back
        const ext = sin(PI * min(1, u / 0.7));
        hip = [-15 * f + 2 * ext * f, 14];
        [neck, sh, head] = body(hip, 0.15 + 0.15 * ext, f);
        const guard = add(head, [4 * f, 3]);
        const fist = [guard[0] - guard[0] * ext, guard[1] - guard[1] * ext];
        af = armIk(sh, fist, f, 1);
        ab = armIk(sh, add(head, [2.5 * f, 4.5]), f, 1);
        lf = legIk(hip, [hip[0] + 6 * f, 31], f);
        lb = legIk(hip, [hip[0] - 6 * f, 31], f);
      } else if (move === 'kick') {            // quick front kick: chamber, snap, re-chamber
        hip = [-13 * f, 12];
        [neck, sh, head] = body(hip, -0.4, f);
        af = armIk(sh, add(head, [4 * f, 2]), f, 1);
        ab = armIk(sh, add(head, [2 * f, 4]), f, 1);
        lf = u >= 0.25 && u < 0.7 ? legIk(hip, [0, 0], f) : chain(hip, 1.4, THIGH, -0.5, SHIN, f);
        lb = chain(hip, -0.1, THIGH, 0, SHIN, f);
      } else {                                 // roundhouse: wind up, then one big sweeping arc
        hip = [-13 * f, 11];
        const sweep = clamp((u - 0.2) / 0.35, 0, 1);
        const e = sweep * sweep * (3 - 2 * sweep);
        [neck, sh, head] = body(hip, -0.15 - 0.4 * e, f);
        af = chain(sh, -1.3 * e, UPPER, -1.0 * e, FORE, f);
        ab = armIk(sh, add(head, [3 * f, 4]), f, 1);
        if (u < 0.2) {
          lf = chain(hip, 1.2, THIGH, -0.6, SHIN, f);
        } else {
          const a = 0.5 + (2.27 - 0.5) * e;
          lf = chain(hip, a, THIGH, a, SHIN, f);
          if (u < 0.75 && e > 0.05) props.push(['swoosh', hip, 0.5, a, f]);
        }
        lb = chain(hip, -0.05, THIGH, 0, SHIN, f);
      }
      return [mk(hip, neck, sh, head, af, ab, lf, lb), 'strain', 50, props];
    }

    // ------------------------------------------------------------ edges
    bonk(edge) {
      const t = this.t;
      this.dizzy = t < this.bonkEnd ? this.dizzy + 1 : 1;
      this.bonkT = t;
      this.bonkEdge = edge;
      this.bonkHit = false;
      this.bonkEnd = t + 0.35 + 1.3 + 0.5 * min(this.dizzy, 3);
      if (edge === 'left' || edge === 'right') this.f = edge === 'left' ? -1 : 1;
    }

    bonkImpact(pts, need) {
      this.bonkHit = true;
      const s = this.s;
      const n = { left: [-1, 0], right: [1, 0], top: [0, -1] }[this.bonkEdge];
      const c = [pts.head[0] + need[0] + n[0] * HEAD_R, pts.head[1] + need[1] + n[1] * HEAD_R];
      this.spawn('burst', [this.x + c[0] * s, this.y + c[1] * s], [0, 0], 0.3, { r: 0.7 });
      const tc = n[1] ? [c[0] + 16, c[1] + 9] : [c[0] - n[0] * 15, c[1] - 9];
      this.spawn('text', [this.x + tc[0] * s, this.y + tc[1] * s], [-n[0] * 15 * s, -n[1] * 15 * s], 0.7,
        { text: choice(['BONK!', 'DOINK!', 'OOF!']), size: 8, pop: true });
    }

    // how far to slide the figure so no part of it pokes past a window edge
    wallShift(pts) {
      const W = this.walls;
      if (!W || !Object.keys(W).length) return [0, 0];
      const s = this.s;
      const [hx, hy] = pts.head;
      const xs = [hx - HEAD_R, hx + HEAD_R], ys = [hy - HEAD_R, hy + HEAD_R];
      for (const n in pts) { xs.push(pts[n][0]); ys.push(pts[n][1]); }
      const minx = min(...xs) - 1.5, maxx = max(...xs) + 1.5, miny = min(...ys) - 1.5, maxy = max(...ys) + 1.5;
      let sx = 0, sy = 0;
      if ('left' in W && minx < (W.left - this.x) / s) sx = (W.left - this.x) / s - minx;
      else if ('right' in W && maxx > (W.right - this.x) / s) sx = (W.right - this.x) / s - maxx;
      if ('top' in W && miny < (W.top - this.y) / s) sy = (W.top - this.y) / s - miny;
      else if ('bottom' in W && this.state !== 'swim' && maxy > (W.bottom - this.y) / s) sy = (W.bottom - this.y) / s - maxy;
      return [sx, sy];
    }

    pose_bonk() {                // head-first into the edge of the window
      const st = this.t - this.bonkT, e = this.bonkEdge, f = this.f;
      const hit = st < 0.1;
      if (e === 'top') {         // jumped straight up into it
        const hip = [-4 * f, 14];
        if (hit) {
          const [neck, sh, head] = body(hip, 0, f);
          return [mk(hip, neck, sh, head, chain(sh, 0.25, UPPER, 0.15, FORE, f), chain(sh, -0.25, UPPER, -0.15, FORE, f),
            chain(hip, 0.7, THIGH, -0.3, SHIN, f), chain(hip, 0.2, THIGH, -0.7, SHIN, f)), 'closed', 45, []];
        }
        const [neck, sh, head] = body(hip, -0.15, f);
        return [mk(hip, neck, sh, head, armIk(sh, add(head, [2.5 * f, -4]), f, -1), armIk(sh, add(head, [-2.5 * f, -4]), f, 1),
          chain(hip, 0.5, THIGH, -0.1, SHIN, f), chain(hip, -0.4, THIGH, -0.6, SHIN, f)), 'wide', 30, []];
      }
      const hip = [0, 14];       // ran face-first into a side
      if (hit) {
        const [neck, sh, head] = body(hip, 0.55, f);
        return [mk(hip, neck, sh, head, chain(sh, -1.2, UPPER, -0.9, FORE, f), chain(sh, -0.9, UPPER, -0.5, FORE, f),
          chain(hip, 0.5, THIGH, 0.1, SHIN, f), chain(hip, -0.6, THIGH, -0.9, SHIN, f)), 'closed', 45, []];
      }
      const [neck, sh, head] = body(hip, -0.45, f);
      return [mk(hip, neck, sh, head, chain(sh, PI - 0.5, UPPER, PI - 0.2, FORE, f), chain(sh, PI + 0.4, UPPER, PI + 0.7, FORE, f),
        chain(hip, 0.6, THIGH, 0.4, SHIN, f), chain(hip, -0.1, THIGH, 0, SHIN, f)), 'wide', 30, []];
    }

    pose_woozy() {               // seeing stars: swaying, knock-kneed, X eyes
      const t = this.t;
      const w = sin(t * 4.5), w2 = cos(t * 4.5);
      const hip = [-10 + 2.5 * w, 15 + 0.8 * fabs(w2)];
      const [neck, sh, head] = body(hip, 0.22 * w, 1);
      return [mk(hip, neck, sh, head, chain(sh, 0.45 + 0.3 * w2, UPPER, 0.2 + 0.4 * w2, FORE, 1),
        chain(sh, -0.45 + 0.3 * w2, UPPER, -0.2 + 0.4 * w2, FORE, 1),
        legIk(hip, [-6 + w, 32.5], 1, -1), legIk(hip, [-14 + w, 32.5], 1, 1)),
      'dizzy', 12, [['stars', head, t, min(this.dizzy, 3) + 2]]];
    }

    pose_swim() {                // bottom edge of the window: into the water
      const t = this.t, f = this.f, p = this.swimPhase, s = this.s;
      const props = [['water', -5 * f, t]];
      if (this.speed > 25) {     // front crawl
        const hip = [-15 * f, -6 + 0.6 * sin(p * 2)];
        const [neck, sh, head] = body(hip, PI / 2 - 0.12, f);
        const kick = 0.3 * sin(p * 3);
        if (this.every('splash', 0.2)) {
          for (let i = 0; i < 3; i++) {
            this.spawn('drop', this.abs([head[0] + 4 * f, -5.5]), [uniform(-30, 30) * s, -uniform(40, 90) * s], 0.5, { g: 300 * s });
          }
        }
        return [mk(hip, neck, sh, head, chain(sh, -p, UPPER, -p - 0.25, FORE, f), chain(sh, PI - p, UPPER, PI - p - 0.25, FORE, f),
          chain(hip, -PI / 2 + 0.12 + kick, THIGH, -PI / 2 + 0.12 + 1.4 * kick, SHIN, f),
          chain(hip, -PI / 2 + 0.12 - kick, THIGH, -PI / 2 + 0.12 - 1.4 * kick, SHIN, f)), 'side', 30, props];
      }
      const hip = [-8 * f, 3 + 0.8 * sin(t * 3)];      // treading water
      const [neck, sh, head] = body(hip, 0.05, f);
      const sc = 0.35 * sin(t * 6), lk = 0.3 * sin(t * 5);
      return [mk(hip, neck, sh, head, chain(sh, 1.4 + sc, UPPER, 1.6 + sc, FORE, f), chain(sh, -1.4 - sc, UPPER, -1.6 - sc, FORE, f),
        chain(hip, lk, THIGH, lk - 0.4, SHIN, f), chain(hip, -lk, THIGH, -lk - 0.4, SHIN, f)), 'side', 14, props];
    }

    // ------------------------------------------------------------ ctrl + wheel
    pose_mime() {                // zoom in: hauling in an invisible rope, hand over hand
      const f = this.f, v = this.mime;
      const n = floor(v), u = v - n;
      const e = u * u * (3 - 2 * u);
      const tug = sin(PI * u);
      const hip = [-23 * f - 1.5 * tug * f, 7 + 0.8 * tug];
      const [neck, sh, head] = body(hip, -0.25 - 0.15 * tug, f);
      const root = add(sh, [0, 3.5]);                     // rope at chest height
      const d = norm([-root[0], -root[1]]);               // runs from his chest to the cursor
      const up = -d[0] < 0 ? [d[1], -d[0]] : [-d[1], d[0]];
      const pulling = add(root, mul(d, 16 - 10 * e));
      const reaching = add(add(root, mul(d, 6 + 10 * e)), mul(up, 2.5 * tug));
      const [h1, h2] = n % 2 === 0 ? [pulling, reaching] : [reaching, pulling];
      return [mk(hip, neck, sh, head, armIk(sh, h1, f, 1), armIk(sh, h2, f, 1),
        legIk(hip, [hip[0] + 6 * f, 24], f), legIk(hip, [hip[0] - 6 * f, 24], f)), 'side', 26, []];
    }

    pose_panic() {               // zoom out: sprinting straight at you, arms flailing, screaming
      const t = this.t;
      const p = t * 16;
      const hip = [0, 14 - fabs(sin(p)) * 1.5];
      const sh = [0, hip[1] - 11.5], neck = [0, hip[1] - 14];
      const head = [sin(t * 20) * 1.2, hip[1] - 19.5];
      const arm = (d, ph) => {
        const a = PI - 0.5 + 0.5 * sin(ph);
        const e = [sh[0] + d * sin(a) * UPPER, sh[1] + cos(a) * UPPER];
        const b = a + 0.5 * sin(ph * 2);
        return [e, [e[0] + d * sin(b) * FORE, e[1] + cos(b) * FORE]];
      };
      const leg = (d, up) => [[hip[0] + d * 3.5, hip[1] + 9 - 5 * up], [hip[0] + d * 4, hip[1] + 17.5 - 8 * up]];
      const k = this.kscale;
      const raw = mk(hip, neck, sh, head, arm(1, p * 1.3), arm(-1, p * 1.3 + 2), leg(1, max(0, sin(p))), leg(-1, max(0, -sin(p))));
      const pts = {};
      for (const n in raw) pts[n] = mul(raw[n], k);
      const hd = pts.head;
      if (this.every('psweat', 0.15)) this.sweat(hd, choice([-1, 1]));
      if (this.every('aaah', 0.9)) {
        this.spawn('text', this.abs(add(hd, [uniform(-6, 6), -12 * k])), [0, -25 * this.s], 0.8,
          { text: choice(['AAAH!', 'EEEK!', 'NOOO!']), size: 7 * k, pop: true });
      }
      return [pts, 'scream', 26, []];
    }

    // ------------------------------------------------------------ carrying a dragged thing
    carryFrame() {
      const [L, , R, B] = this.grabBox;
      return [(L + R) / 2, B, clamp((R - L) / 2 - 3, 4, 11)];
    }

    pose_carry() {               // hoisted overhead, waddling along
      const t = this.t, p = this.dragPhase;
      const [cx, B, hw] = this.carryFrame();
      const lift = min(1, (t - this.carryT) / 0.25);
      const moving = hypot(this.vx, this.vy) / this.s > 25;
      const sh = [cx + (moving ? sin(p) * 0.8 : 0), B + 13 + (1 - lift) * 7];
      const neck = [sh[0], sh[1] - 2.5], head = [sh[0], sh[1] - 8], hip = [sh[0], sh[1] + 11.5];
      const l1 = moving ? max(0, sin(p)) * 3 : 0, l2 = moving ? max(0, -sin(p)) * 3 : 0;
      if (moving && this.every('csweat', 0.7)) this.sweat(head, choice([-1, 1]));
      return [mk(hip, neck, sh, head, armIk(sh, [cx + hw, B + 0.5], 1, 1), armIk(sh, [cx - hw, B + 0.5], 1, -1),
        legIk(hip, [hip[0] + 4.5, B + 42 - l1], 1, 1), legIk(hip, [hip[0] - 4.5, B + 42 - l2], 1, -1)), 'front', 30, []];
    }

    pose_setdown() {             // put it down: arms down, dust off hands
      const st = this.t - this.setdownT;
      const [cx, B, hw] = this.carryFrame();
      const sh = [cx, B + 13], neck = [cx, B + 10.5], head = [cx, B + 5], hip = [cx, B + 24.5];
      let hands;
      if (st < 0.25) {
        hands = [[cx + hw, B + 8], [cx - hw, B + 8]];
      } else {
        const c = sin(st * 30) * 2.5;
        hands = [[cx + 1 + c, B + 19], [cx - 1 - c, B + 19]];
        if (this.every('dustoff', 0.12)) {
          this.spawn('dust', this.abs([cx, B + 18]), [uniform(-20, 20) * this.s, 15 * this.s], 0.3, { r: 0.6 });
        }
      }
      return [mk(hip, neck, sh, head, armIk(sh, hands[0], 1, 1), armIk(sh, hands[1], 1, -1),
        legIk(hip, [cx + 4.5, B + 42], 1, 1), legIk(hip, [cx - 4.5, B + 42], 1, -1)), 'front', 20, []];
    }

    pose_drag() {                // dragging: face the load, lean back, heave
      const t = this.t, d = this.dragDir;
      const f = -d;
      const moving = fabs(this.vx) / this.s > 25;
      const shake = sin(t * 70) * 0.5;
      const hip = [11 * d + shake, 14];
      const [neck, sh, head] = body(hip, -0.55, f);
      const sw = moving ? 0.25 * sin(this.dragPhase) : 0;
      if (this.every('sweat', 0.25)) this.sweat(head, d);
      if (this.every('grunt', 2.2) && Math.random() < 0.6) {
        this.spawn('text', this.abs(add(head, [6 * d, -9])), [d * 8 * this.s, -14 * this.s], 0.8,
          { text: choice(['hnngh', 'heave!', 'ugh', 'grr']), size: 6 });
      }
      return [mk(hip, neck, sh, head, armIk(sh, [0, -0.8], f, 1), armIk(sh, [0, 0.8], f, 1),
        chain(hip, 0.55 + sw, THIGH, 0.35 + sw, SHIN, f), chain(hip, -0.15 - sw, THIGH, -0.05 - sw, SHIN, f)),
      'strain', 22, [['strain', head, d]]];
    }

    pose_phew() {                // let go of the drag: wipe brow
      const t = this.t, f = this.f;
      const hip = [-12 * f, 14];
      const [neck, sh, head] = body(hip, -0.1, f);
      const wipe = sin((t - this.phewT) * 14) * 1.2 * f;
      return [mk(hip, neck, sh, head, chain(sh, 0.15, UPPER, 0.1, FORE, f), armIk(sh, add(head, [1.5 * f + wipe, -2]), f, -1),
        chain(hip, 0.2, THIGH, 0.1, SHIN, f), chain(hip, -0.2, THIGH, -0.1, SHIN, f)), 'closed', 14, []];
    }

    pose_chamber() {             // right button held: kick chambered, guard up
      const t = this.t, f = this.f;
      const c = min(1, (t - this.rpressT) / 0.35);
      const hip = [-14 * f, 13 + sin(t * 10) * 0.8];
      const [neck, sh, head] = body(hip, -0.15 - 0.1 * c, f);
      return [mk(hip, neck, sh, head, armIk(sh, add(head, [4 * f, 2]), f, 1), armIk(sh, add(head, [2 * f, 4]), f, 1),
        chain(hip, 0.6 + 0.8 * c, THIGH, -0.3 - 0.6 * c, SHIN, f), chain(hip, -0.05, THIGH, 0, SHIN, f)), 'strain', 26, []];
    }

    pose_kick() {                // right button released: THWACK
      const kt = this.t - this.kickAt, f = this.f;
      const hip = [-13 * f, 12];
      const [neck, sh, head] = body(hip, -0.5, f);
      if (!this.kickHit && kt >= 0.05) {
        this.kickHit = true;
        this.impact(0.9, ['THWACK!', 'BOOT!', 'HI-YA!']);
      }
      return [mk(hip, neck, sh, head, chain(sh, -0.9, UPPER, -0.3, FORE, f), chain(sh, 1.2, UPPER, 1.6, FORE, f),
        legIk(hip, [0, 0], f), chain(hip, -0.1, THIGH, 0, SHIN, f)), 'side', kt < 0.15 ? 50 : 14, []];
    }

    pose_climb() {               // scroll up: hand-over-hand up the pole
      const f = this.f, p = this.climb;
      const hip = [-5 * f, 13 - cos(2 * p) * 1.2];
      const [neck, sh, head] = body(hip, 0.12, f);
      const y1 = -4 - 5 * sin(p), y2 = -4 - 5 * sin(p + PI);
      return [mk(hip, neck, sh, head, armIk(sh, [-0.6 * f, y1], f), armIk(sh, [-0.6 * f, y2], f),
        legIk(hip, [0.3 * f, 24 - 2 * sin(p)], f), legIk(hip, [-0.8 * f, 27 + 2 * sin(p)], f)), 'side', 22,
      [['pole', -42, -p * 4, 46 + this.poleVis]]];                 // climbing: grows at the bottom
    }

    pose_slide() {               // scroll down: fireman-sliding, circling the pole horizontally
      const th = this.spin;
      const st = sin(th), ct = cos(th);
      const pts = {};
      this.slideZ = {};
      for (const n in SLIDE_3D) {
        const [a, b, y] = SLIDE_3D[n];
        pts[n] = [a * st + b * ct, y];
        this.slideZ[n] = a * ct - b * st;                  // + = toward you, - = behind the pole
      }
      const facing = -ct;
      let eyes;
      if (facing > 0.35) eyes = 'front';
      else if (facing < -0.35) eyes = 'none';
      else { eyes = 'side'; this.eyeF = st > 0 ? -1 : 1; }
      if (this.every('friction', 0.25)) {
        this.spawn('dust', this.abs([0, 5]), [uniform(-8, 8) * this.s, -20 * this.s], 0.35, { r: 0.6 });
      }
      return [pts, eyes, 40, [['pole_wrap', -42 - this.poleVis, th * 5, 46]]];   // sliding: grows at the top
    }

    pose_pencil() {              // text I-beam: scribbling with a giant pencil
      const t = this.t, f = this.f;
      const u = rot(norm([-0.25 * f, -1]), sin(t * 16) * 0.06);
      const hip = [-16 * f, 6 + sin(t * 2) * 0.3];
      const [neck, sh, head] = body(hip, 0.05, f);
      return [mk(hip, neck, sh, head, armIk(sh, mul(u, 8), f), armIk(sh, mul(u, 13), f),
        chain(hip, 0.2, THIGH, 0.1, SHIN, f), chain(hip, -0.2, THIGH, -0.1, SHIN, f)), 'side', 18, [['pencil', u]]];
    }

    pose_point() {               // link hand: hopping, pointing, very excited
      const t = this.t, f = this.f;
      const hop = fabs(sin(t * 7));
      const hip = [-14 * f, 14 - hop * 3];
      const [neck, sh, head] = body(hip, 0.15, f);
      const af = armIk(sh, [-2.5 * f, 2.5], f);
      const wave = PI - 0.4 + 0.3 * sin(t * 14);
      const props = [['finger', af[1], [-0.6 * f, 0.6]]];
      if (sin(t * 3) > -0.3) props.push(['text', add(head, [f, -11 - hop]), '!', 11]);
      return [mk(hip, neck, sh, head, af, chain(sh, wave, UPPER, wave + 0.2, FORE, f),
        chain(hip, 0.25 + 0.3 * hop, THIGH, 0.1 - 0.5 * hop, SHIN, f),
        chain(hip, -0.2 + 0.2 * hop, THIGH, -0.1 - 0.5 * hop, SHIN, f)), 'side', 20, props];
    }

    pose_nope() {                // not-allowed: arms crossed, head shaking
      const t = this.t;
      const hip = [15, 22], sh = [15, 10.5], neck = [15, 8];
      const head = [15 + 1.6 * sin(t * 11), 2.5];
      const stomp = max(0, sin(t * 5)) * 2.5;
      return [mk(hip, neck, sh, head, rel(sh, [-6, 4.5], [4.5, 0.5]), rel(sh, [6, 4.5], [-4.5, 0.5]),
        rel(hip, [3.5, 9], [6, 17.5]), rel(hip, [-3.5, 9 - stomp], [-6, 17.5 - stomp])), 'angry', 16, [['nosign']]];
    }

    stretch(ang) {               // resize: pushing both ways
      const k = 1 + 0.07 * sin(this.t * 4);
      const hip = [0, 11.5], sh = [0, 0], neck = [0, -2.5], head = [0, -8];
      let pts = mk(hip, neck, sh, head, [[9 * k, 0.6], [18 * k, 0]], [[-9 * k, 0.6], [-18 * k, 0]],
        [[4.5, 20], [9 * k, 28]], [[-4.5, 20], [-9 * k, 28]]);
      if (ang) { const r = {}; for (const n in pts) r[n] = rot(pts[n], ang); pts = r; }
      const u = rot([1, 0], ang);
      return [pts, 'squint', 14, [['arrow', add(pts.h1, mul(u, 1.5)), u], ['arrow', add(pts.h2, mul(u, -1.5)), mul(u, -1)]]];
    }

    pose_stretch_we() { return this.stretch(0); }
    pose_stretch_nwse() { return this.stretch(PI / 4); }
    pose_stretch_nesw() { return this.stretch(-PI / 4); }

    pose_stretch_ns() {
      const k = 1 + 0.06 * sin(this.t * 4);
      const hip = [0, 6], sh = [0, -5.5], neck = [0, -8], head = [0, -13.5];
      const pts = mk(hip, neck, sh, head, [[9.5, -10], [6.5, -20.5 * k]], [[-9.5, -10], [-6.5, -20.5 * k]],
        [[2.5, 15], [1.5, 24 * k]], [[-2.5, 15], [-1.5, 24 * k]]);
      return [pts, 'squint', 14, [['arrow', [0, -24 * k], [0, -1]], ['arrow', [0, 26 * k], [0, 1]]]];
    }

    pose_flex() {                // move: flexing, ready to haul anything anywhere
      const pump = 0.5 + 0.5 * sin(this.t * 5);
      const hip = [0, 8], sh = [0, -3.5], neck = [0, -6], head = [0, -11.5];
      const pts = mk(hip, neck, sh, head, [[9, -3.5], [9.5, -11.5 - 1.2 * pump]], [[-9, -3.5], [-9.5, -11.5 - 1.2 * pump]],
        [[6.5, 14.5], [8.5, 23]], [[-6.5, 14.5], [-8.5, 23]]);
      return [pts, 'front', 14, [['arrow', [0, -20], [0, -1]], ['arrow', [0, 26], [0, 1]], ['arrow', [-15, 7], [-1, 0]], ['arrow', [15, 7], [1, 0]]]];
    }

    pose_huh() {                 // help: scratching head
      const t = this.t, f = this.f;
      const hip = [-12 * f, 14];
      const [neck, sh, head] = body(hip, -0.05, f);
      const scr = sin(t * 16) * 0.8;
      const props = [['text', add(head, [0.5 * f, -12 + sin(t * 3) * 1.2]), '?', 11]];
      return [mk(hip, neck, sh, head, armIk(sh, [0, 0], f), armIk(sh, add(head, [-f, -5.5 + scr]), f, -1),
        chain(hip, 0.18, THIGH, 0.1, SHIN, f), chain(hip, -0.18, THIGH, -0.1, SHIN, f)), 'side', 16, props];
    }

    pose_aim() {                 // crosshair: kneeling with a spyglass
      const t = this.t, f = this.f;
      const hip = [-22 * f, 22];
      const [neck, sh, head] = body(hip, 0.35, f);
      const eye = add(head, [2 * f, -0.5]);
      const v = rot(norm([-eye[0], -eye[1]]), sin(t * 1.3) * 0.03);
      return [mk(hip, neck, sh, head, armIk(sh, add(eye, mul(v, 8)), f), armIk(sh, add(eye, mul(v, 4)), f),
        legIk(hip, [hip[0] + 7 * f, 31], f), [[hip[0] - 0.5 * f, 31], [hip[0] - 9.5 * f, 31]]),
      'side', 14, [['cross'], ['scope', add(eye, v), add(eye, mul(v, 10))]]];
    }

    pose_hamster() {             // busy: running in a hamster wheel
      const t = this.t, f = this.f;
      const p = t * 13;
      const hip = [0, 6.5 - fabs(sin(p)) * 1.2];
      const [neck, sh, head] = body(hip, 0.25, f);
      const sw = sin(p);
      if (this.every('wsweat', 1.4)) this.sweat(head, -f);
      return [mk(hip, neck, sh, head, chain(sh, 0.9 * sw, UPPER, 0.9 * sw + 1.4, FORE, f), chain(sh, -0.9 * sw, UPPER, -0.9 * sw + 1.4, FORE, f),
        this.runLeg(hip, p, f), this.runLeg(hip, p + PI, f)), 'strain', 30, [['wheel', -f * t * 4.5]]];
    }

    pose_jacks() {               // app-starting: warming up with jumping jacks
      const t = this.t;
      const c = (1 - cos(t * 7)) / 2;
      const hip = [14, 22 - 2.5 * c];
      const sh = [14, hip[1] - 11.5], neck = [14, hip[1] - 14], head = [14, hip[1] - 19.5];
      const a = 0.25 + 2.65 * c, b = 0.06 + 0.36 * c;
      const arm = (d) => rel(sh, [d * sin(a) * 9, cos(a) * 9], [d * sin(a) * 18, cos(a) * 18]);
      const leg = (d) => rel(hip, [d * sin(b) * 9, cos(b) * 9], [d * sin(b) * 18, cos(b) * 18]);
      return [mk(hip, neck, sh, head, arm(1), arm(-1), leg(1), leg(-1)), 'front', 30, []];
    }

    // ------------------------------------------------------------ drawing
    render(ctx) {
      if (!this.visible || this.pts === null) return;
      const s = this.s;
      const hx = this.x, hy = this.y;
      const [sx, sy] = this.shift;
      const P = (p) => [hx + (p[0] + sx) * s, hy + (p[1] + sy) * s];
      const W = max(2, 2.3 * s * this.kscale);
      const OW = W + max(2, 1.5 * s);
      ctx.lineJoin = 'round';

      const seg = (a, b, w, col, cap = 'round') => {
        ctx.lineCap = cap;
        ctx.lineWidth = w;
        ctx.strokeStyle = col;
        ctx.beginPath();
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
        ctx.stroke();
      };
      const line = (a, b, w, col) => seg(P(a), P(b), w, col);
      const stroke = (a, b, w = W) => { line(a, b, w + (OW - W), DARK); line(a, b, w, ORANGE); };
      const oval = (cx, cy, rx, ry, fill, outline, width = 1) => {
        ctx.beginPath();
        ctx.ellipse(cx, cy, fabs(rx), fabs(ry), 0, 0, TAU);
        if (fill) { ctx.fillStyle = fill; ctx.fill(); }
        if (outline) { ctx.lineWidth = width; ctx.strokeStyle = outline; ctx.stroke(); }
      };
      const circle = (c, r, fill, outline, width = 1) => { const q = P(c); oval(q[0], q[1], r * s, r * s, fill, outline, width); };
      const poly = (pts, fill, outline, width = 1) => {
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
        ctx.closePath();
        if (fill) { ctx.fillStyle = fill; ctx.fill(); }
        if (outline) { ctx.lineWidth = width; ctx.strokeStyle = outline; ctx.stroke(); }
      };
      const smoothLine = (pts, w, col) => {       // tk's smooth=True: quadratic spline through the midpoints
        ctx.lineCap = 'round';
        ctx.lineWidth = w;
        ctx.strokeStyle = col;
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        if (pts.length < 3) ctx.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
        for (let i = 1; i < pts.length - 1; i++) {
          const m = i === pts.length - 2 ? pts[i + 1] : [(pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2];
          ctx.quadraticCurveTo(pts[i][0], pts[i][1], m[0], m[1]);
        }
        ctx.stroke();
      };
      const arrow = (p, u) => {
        u = norm(u);
        const n = [-u[1], u[0]];
        poly([P(add(p, mul(u, 5))), P(add(p, mul(n, 3.5))), P(add(p, mul(n, -3.5)))], ORANGE, DARK, max(1, s));
      };

      const drawPole = (top, off, bot) => {
        const pw = W * 1.4;
        line([0, top], [0, bot], pw + 2.5, DARK);
        line([0, top], [0, bot], pw, POLE);
        line([-0.35, top + 1], [-0.35, bot - 1], max(1, pw * 0.25), POLE_HI);
        for (let y = top + 3 + pmod(off, 8); y < bot - 2; y += 8) line([-0.9, y], [0.9, y], max(1, 0.6 * s), POLE_MARK);
        line([-4, top], [4, top], W, DARK);                     // ceiling bracket
        line([-5, bot + 0.5], [5, bot + 0.5], W * 1.2, DARK);   // floor plate
      };

      const prop = (pr) => {
        const kind = pr[0];
        if (kind === 'wheel') {
          for (const d of [-1, 1]) stroke([0, 0], [d * 13, 33], W * 0.8);
          circle([0, 0], 24, null, DARK, OW);
          circle([0, 0], 24, null, WHEEL, W * 0.8);
          for (let i = 0; i < 8; i++) {
            const a = pr[1] + (i * PI) / 4;
            line([0, 0], [cos(a) * 23, sin(a) * 23], max(1, 0.8 * s), DARK);
          }
          circle([0, 0], 2, WHEEL, DARK);
        } else if (kind === 'pole') {
          drawPole(pr[1], pr[2], pr[3]);
        } else if (kind === 'pencil') {
          const u = pr[1];
          const n = [-u[1], u[0]];
          const tip = [0, 0], wood = mul(u, 4.5), top = mul(u, 26), rub = mul(u, 22.5);
          line(wood, top, W * 2 + 2, DARK);
          line(wood, rub, W * 2, PENCIL);
          line(rub, top, W * 2, PINK);
          poly([P(tip), P(add(wood, mul(n, 2.2))), P(add(wood, mul(n, -2.2)))], WOOD, DARK, max(1, s * 0.8));
          const g = mul(u, 1.8);
          poly([P(tip), P(add(g, mul(n, 0.9))), P(add(g, mul(n, -0.9)))], DARK, DARK);
        } else if (kind === 'nosign') {
          circle([0, 0], 7, null, DARK, 2.2 * s + 2);
          line([-4.9, -4.9], [4.9, 4.9], 2.2 * s + 2, DARK);
          circle([0, 0], 7, null, RED, 2.2 * s);
          line([-4.9, -4.9], [4.9, 4.9], 2.2 * s, RED);
        } else if (kind === 'cross') {
          circle([0, 0], 5, null, RED, max(1.5, s));
          for (let a = 0; a < 4; a++) {
            const u = rot([1, 0], (a * PI) / 2);
            line(mul(u, 3), mul(u, 8), max(1.5, s), RED);
          }
        } else if (kind === 'scope') {
          line(pr[1], pr[2], W * 1.9 + 2, DARK);
          line(pr[1], pr[2], W * 1.9, BRASS);
          circle(pr[2], 1.3, SWEAT, DARK);
        } else if (kind === 'arrow') {
          arrow(pr[1], pr[2]);
        } else if (kind === 'text') {
          const q = P(pr[1]);
          outlinedText(ctx, q[0], q[1], pr[2], pr[3] * s, pr[2] === '!' ? YELLOW : ORANGE);
        } else if (kind === 'finger') {
          stroke(pr[1], pr[2], W * 0.75);
        } else if (kind === 'strain') {
          const head = pr[1], d = pr[2];
          for (const i of [-1, 0, 1]) {
            const a = add(head, [d * 7, i * 3.5]);
            line(a, add(a, [d * 3.5, i * 1.2]), max(1.5, s), SPEED);
          }
        } else if (kind === 'speed') {
          const hip = pr[1], f = pr[2], sp = pr[3];
          [-12, -5, 2].forEach((yy, i) => {
            const a = [hip[0] - f * (8 + i * 2), hip[1] + yy];
            const b = [a[0] - f * (5 + 9 * sp), a[1]];
            line(a, b, max(1.5, s) + 2, DARK);
            line(a, b, max(1.5, s), SPEED);
          });
        } else if (kind === 'stars') {
          const head = pr[1], t = pr[2], n = pr[3];
          for (let i = 0; i < n; i++) {
            const a = t * 5 + (i * TAU) / n;
            const c = P(add(head, [cos(a) * 8, -6.5 + sin(a) * 2.4]));
            const pts = [];
            for (let j = 0; j < 10; j++) {
              const r = (j % 2 === 0 ? 2.4 : 1.0) * s;
              const b = -PI / 2 + (j * PI) / 5 + t * 3;
              pts.push([c[0] + cos(b) * r, c[1] + sin(b) * r]);
            }
            poly(pts, YELLOW, DARK, max(1, 0.6 * s));
          }
        } else if (kind === 'water') {
          const c = pr[1], t = pr[2];
          const hw = 36, ys = -5.5, n = 24;
          const top = [], bot = [];
          for (let i = 0; i <= n; i++) {
            const xx = c - hw + (2 * hw * i) / n;
            const wx = this.x + (xx + sx) * s;              // waves stay put in screen space
            top.push([xx, ys + sin(wx / (7 * s) + t * 4)]);
            const u = (xx - c) / hw;
            bot.push([xx, ys + 24 * sqrt(max(0, 1 - u * u))]);
          }
          poly(top.concat(bot.reverse()).map(P), WATER, DARK, max(1, 0.8 * s));
          smoothLine(top.map(P), max(1.5, s), FOAM);
        } else if (kind === 'swoosh') {                     // trail of the roundhouse foot
          const hip = pr[1], a0 = pr[2], a1 = pr[3], f = pr[4];
          const pts = [];
          for (let i = 0; i <= 12; i++) {
            const a = a0 + ((a1 - a0) * i) / 12;
            pts.push(P(add(hip, [sin(a) * 19 * f, cos(a) * 19])));
          }
          smoothLine(pts, max(2, 1.6 * s) + 2, DARK);
          smoothLine(pts, max(2, 1.6 * s), SPEED);
        } else if (kind === 'bolts') {                     // tiny lightning bolts crackling off his head
          const head = pr[1], rnd = seeded(floor(pr[2] * 18));   // re-rolls ~18 times a second: flicker
          for (const i of [-1, 0, 1]) {
            if (rnd() < 0.25) continue;
            const a = -PI / 2 + i * 1.05 + (rnd() - 0.5) * 0.6;
            const u = [cos(a), sin(a)], n = [-u[1], u[0]];
            const base = add(head, mul(u, HEAD_R + 0.4));
            const k = 0.85 + rnd() * 0.3;
            poly(BOLT_SHAPE.map(([across, along]) => P(add(base, add(mul(u, along * 5.5 * k), mul(n, (across - 0.55) * 3.2 * k))))),
              YELLOW, DARK, max(1, 0.5 * s));
          }
        } else if (kind === 'spark') {
          const c = pr[1], t = pr[2];
          for (let i = 0; i < 4; i++) {
            const u = rot([1, 0], t * 9 + (i * PI) / 2);
            line(add(c, mul(u, 3.5)), add(c, mul(u, 6)), max(1.5, s) + 2, DARK);
            line(add(c, mul(u, 3.5)), add(c, mul(u, 6)), max(1.5, s), YELLOW);
          }
        }
      };

      // afterimages of where he just was, oldest first
      const segsAll = [['hip', 'neck'], ['sh', 'e2'], ['e2', 'h2'], ['hip', 'k2'], ['k2', 'f2'], ['hip', 'k1'], ['k1', 'f1'], ['sh', 'e1'], ['e1', 'h1']];
      for (const g of this.ghosts) {
        const u = clamp((this.t - g.t) / GHOST_LIFE, 0, 1);
        const GP = (q) => [g.x + (q[0] + g.shift[0]) * s, g.y + (q[1] + g.shift[1]) * s];
        ctx.globalAlpha = 0.55 * (1 - u);
        for (const [a, b] of segsAll) seg(GP(g.pts[a]), GP(g.pts[b]), W * (1 - 0.35 * u), ORANGE);
        const hq = GP(g.pts.head);
        oval(hq[0], hq[1], HEAD_R * s * (1 - 0.15 * u), HEAD_R * s * (1 - 0.15 * u), ORANGE, null);
      }
      ctx.globalAlpha = 1;

      // lightning strikes hitting the ground behind him
      for (const q of this.particles) {
        if (q.k !== 'strike') continue;
        const fading = q.age >= STRIKE_LIVE;
        if (!fading && floor(q.age * 30) % 3 === 2) continue;           // strobe
        const [main, forks] = strikeShape(q.seed, q.h);
        const u = fading ? min(1, (q.age - STRIKE_LIVE) / STRIKE_FADE) : 0;
        const w = max(3.2, 2.1 * s) * (1 - 0.4 * u);
        const path = (pts, width, col) => {
          ctx.lineCap = 'round';
          ctx.lineJoin = 'miter';
          ctx.lineWidth = width;
          ctx.strokeStyle = col;
          ctx.beginPath();
          pts.forEach(([px, py], i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, q.x + px * s, q.y + py * s));
          ctx.stroke();
        };
        ctx.globalAlpha = fading ? 0.75 * (1 - u) : 1;                    // afterimage: a golden glow fading away
        for (const [pts, kw] of [[main, 1]].concat(forks.map((fk) => [fk, 0.55]))) {
          path(pts, w * kw + 2.5, fading ? '#e0a400' : DARK);
          path(pts, w * kw, YELLOW);
        }
        if (!fading) path(main, max(1, w * 0.35), '#fff');
        ctx.globalAlpha = 1;
        ctx.lineJoin = 'round';
        if (q.age < 0.14) {                // flash where it hits the ground
          for (const a of [-2.8, -2.2, -1.57, -0.94, -0.35]) {
            const d = [cos(a), sin(a)];
            const a1 = [q.x + d[0] * 2.5 * s, q.y + d[1] * 2.5 * s], a2 = [q.x + d[0] * 8 * s, q.y + d[1] * 8 * s];
            seg(a1, a2, w * 0.7 + 2, DARK);
            seg(a1, a2, w * 0.7, YELLOW);
          }
        }
      }

      for (const pr of this.props) if (BACK_PROPS.has(pr[0])) prop(pr);

      // figure: all outlines first, then all fills, so each layer reads as one silhouette
      const p = this.pts;
      const core = [['hip', 'neck']];
      const limbs = [['sh', 'e2'], ['e2', 'h2'], ['hip', 'k2'], ['k2', 'f2'], ['hip', 'k1'], ['k1', 'f1'], ['sh', 'e1'], ['e1', 'h1']];
      const hc = P(p.head);
      const r = HEAD_R * s * this.kscale, o = (OW - W) / 2;
      const figure = (segs, head) => {
        for (const [a, b] of segs) line(a, b, OW, DARK);
        if (head) oval(hc[0], hc[1], r + o, r + o, DARK, null);
        for (const [a, b] of segs) line(a, b, W, ORANGE);
        if (head) {
          oval(hc[0], hc[1], r, r, ORANGE, null);
          this.drawEyes(ctx, hc);
        }
      };
      const pairs = (list) => list.map(([a, b]) => [p[a], p[b]]);

      const wrap = this.props.find((pr) => pr[0] === 'pole_wrap');
      const mid = this.props.filter((pr) => MID_PROPS.has(pr[0]));
      if (mid.length) {                // back arm, then the prop over its hand, then the rest of him
        const backArm = [['sh', 'e2'], ['e2', 'h2']];
        figure(pairs(backArm), false);
        for (const pr of mid) prop(pr);
        figure(pairs(core.concat(limbs.slice(2))), true);
      } else if (wrap && this.slideZ) {  // split every bone where it passes the pole
        const z = this.slideZ;
        const back = [], front = [];
        for (const [a, b] of core.concat(limbs)) {
          const pa = p[a], pb = p[b], za = z[a], zb = z[b];
          if ((za < 0) === (zb < 0)) {
            (za < 0 ? back : front).push([pa, pb]);
          } else {
            const k = za / (za - zb);
            const m = [pa[0] + (pb[0] - pa[0]) * k, pa[1] + (pb[1] - pa[1]) * k];
            (za < 0 ? back : front).push([pa, m]);
            (zb < 0 ? back : front).push([m, pb]);
          }
        }
        const headFront = z.head >= 0;
        figure(back, !headFront);
        drawPole(wrap[1], wrap[2], wrap[3]);
        figure(front, headFront);
      } else {
        figure(pairs(core.concat(limbs)), true);
      }
      if (this.state === 'mime') {     // clenched fists gripping the invisible rope
        for (const hand of ['h1', 'h2']) {
          const q = P(p[hand]);
          oval(q[0], q[1], 1.6 * s, 1.6 * s, ORANGE, DARK, max(1, 0.7 * s));
        }
      }

      for (const pr of this.props) {
        if (!BACK_PROPS.has(pr[0]) && !MID_PROPS.has(pr[0]) && pr[0] !== 'pole_wrap') prop(pr);
      }

      for (const q of this.particles) {
        const u = q.age / q.life;
        let x = q.x;
        const y = q.y;
        if (q.k === 'dust') {
          const rr = s * (1.2 + 2.8 * u) * q.r;
          oval(x, y, rr, rr, DUST, DARK);
        } else if (q.k === 'sweat' || q.k === 'drop') {
          oval(x, y, 1.3 * s, 1.8 * s, q.k === 'sweat' ? SWEAT : FOAM, DARK);
        } else if (q.k === 'text') {
          let size = q.size * s;
          if (q.pop) size *= 1.4 - 0.4 * min(1, u / 0.15);
          if (q.grow) { size *= 0.6 + 0.9 * u; x += sin(q.age * 5) * 2 * s; }
          outlinedText(ctx, x, y, q.text, size, q.text === '!' ? YELLOW : ORANGE);
        } else if (q.k === 'burst') {
          const big = q.r;
          const r1 = (5 + 18 * u) * s * big;
          const r2 = r1 + (10 * (1 - u) + 2) * s * big;
          for (let i = 0; i < 10; i++) {
            const a = (i / 10) * TAU + 0.3;
            const ca = cos(a), sa = sin(a);
            const a1 = [x + ca * r1, y + sa * r1], a2 = [x + ca * r2, y + sa * r2];
            seg(a1, a2, W + 2, DARK);
            seg(a1, a2, W, YELLOW);
          }
        }
      }
    }

    drawEyes(ctx, hc) {
      const s = this.s;
      let f = this.f, e = this.eyes;
      if ((e === 'side' || e === 'front') && this.t % 3.3 < 0.1) e = e === 'side' ? 'closed' : 'closed2';
      if (this.state === 'drag') f = -this.dragDir;
      else if (this.state === 'slide') f = this.eyeF;
      const er = max(1, 0.85 * s);
      const [x, y] = hc;
      const dot = (cx, cy, rr = er) => { ctx.beginPath(); ctx.arc(cx, cy, rr, 0, TAU); ctx.fillStyle = DARK; ctx.fill(); };
      const ln = (...c) => {
        ctx.lineCap = 'butt';
        ctx.lineWidth = max(1, 0.7 * s);
        ctx.strokeStyle = DARK;
        ctx.beginPath();
        ctx.moveTo(c[0], c[1]);
        for (let i = 2; i < c.length; i += 2) ctx.lineTo(c[i], c[i + 1]);
        ctx.stroke();
      };
      if (e === 'side') {
        dot(x + 1.9 * f * s, y - 0.6 * s);
      } else if (e === 'wide') {
        dot(x + 1.9 * f * s, y - 0.8 * s, er * 1.4);
      } else if (e === 'front' || e === 'angry') {
        for (const d of [-1, 1]) {
          dot(x + d * 1.7 * s, y - 0.3 * s);
          if (e === 'angry') ln(x + d * 0.6 * s, y - 1.6 * s, x + d * 3.0 * s, y - 2.8 * s);
        }
      } else if (e === 'closed') {
        ln(x + 0.6 * f * s, y - 0.4 * s, x + 3.0 * f * s, y - 0.4 * s);
      } else if (e === 'closed2') {
        for (const d of [-1, 1]) ln(x + d * 0.8 * s, y - 0.3 * s, x + d * 2.8 * s, y - 0.3 * s);
      } else if (e === 'strain') {
        ln(x + 0.9 * f * s, y - 1.7 * s, x + 2.9 * f * s, y - 0.5 * s, x + 0.9 * f * s, y + 0.6 * s);
      } else if (e === 'scream') {
        const k = this.kscale;
        for (const d of [-1, 1]) dot(x + d * 1.8 * s * k, y - 1.3 * s * k, er * 1.3 * k);
        ctx.beginPath();
        ctx.ellipse(x, y + 1.9 * s * k, 1.3 * s * k, 1.3 * s * k, 0, 0, TAU);
        ctx.fillStyle = DARK;
        ctx.fill();
      } else if (e === 'dizzy') {
        const k = 0.9 * s;
        for (const d of [-1, 1]) {
          const cx = x + d * 1.8 * s, cy = y - 0.4 * s;
          ln(cx - k, cy - k, cx + k, cy + k);
          ln(cx - k, cy + k, cx + k, cy - k);
        }
      } else if (e === 'squint') {
        for (const d of [-1, 1]) ln(x + d * 0.7 * s, y - 1.5 * s, x + d * 2.6 * s, y - 0.4 * s, x + d * 0.7 * s, y + 0.7 * s);
      }
    }
  }

  function outlinedText(ctx, x, y, txt, px, fill) {
    px = max(6, floor(px));
    const o = max(1, round(px / 11));
    ctx.font = `900 ${px}px "Arial Black", "Arial Bold", Gadget, sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = DARK;
    for (const [dx, dy] of [[-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [1, 1], [-1, 1], [1, -1]]) {
      ctx.fillText(txt, x + dx * o, y + dy * o);
    }
    ctx.fillStyle = fill;
    ctx.fillText(txt, x, y);
  }

  // ---------------------------------------------------------------- browser plumbing
  const CSS_SHAPE = {
    pointer: 'hand', text: 'ibeam', 'vertical-text': 'ibeam', wait: 'wait', progress: 'appstarting',
    'not-allowed': 'no', 'no-drop': 'no',
    'ew-resize': 'we', 'e-resize': 'we', 'w-resize': 'we', 'col-resize': 'we',
    'ns-resize': 'ns', 'n-resize': 'ns', 's-resize': 'ns', 'row-resize': 'ns',
    'nwse-resize': 'nwse', 'nw-resize': 'nwse', 'se-resize': 'nwse',
    'nesw-resize': 'nesw', 'ne-resize': 'nesw', 'sw-resize': 'nesw',
    move: 'sizeall', 'all-scroll': 'sizeall', grab: 'sizeall', grabbing: 'sizeall',
    help: 'help', crosshair: 'cross', cell: 'cross',
  };
  const TEXT_INPUT = 'textarea, input:not([type]), input[type=text], input[type=search], input[type=email], ' +
    'input[type=url], input[type=tel], input[type=password], input[type=number]';
  const HIDE_CLASS = 'stickman-on';
  const keepCursor = opt.keepCursor === 'true';
  const scale = parseFloat(opt.scale) || 1.25;

  let stick, cv, ctx, raf = 0, running = false, styleEl = null;
  let dpr = 1, vw = 0, vh = 0;
  let last = 0, shapeT = -1e9, shapeEl = null, shapeVal = 'arrow', cursorReadT = -1e9, cursorVal = 'auto';
  let busy = false;
  const inp = { x: null, y: null, lmb: false, rmb: false, wheel: 0, zoom: 0, inside: false, outT: 0, nativeDrag: false, grab: null };
  // a press always lasts at least one frame, so a click quicker than a frame still registers
  const btn = { lmb: { fresh: false, release: false }, rmb: { fresh: false, release: false } };
  function press(b) { inp[b] = true; btn[b].fresh = true; btn[b].release = false; }
  function release(b) { if (btn[b].fresh) btn[b].release = true; else inp[b] = false; }

  // the cursor the page asks for at the pointer (read with our cursor:none override switched off)
  function cssCursor(el) {
    const root = document.documentElement;
    const on = root.classList.contains(HIDE_CLASS);
    if (on) root.classList.remove(HIDE_CLASS);
    const c = getComputedStyle(el).cursor || 'auto';
    if (on) root.classList.add(HIDE_CLASS);
    const parts = c.split(',');
    return parts[parts.length - 1].trim();       // "url(x.png), pointer" -> "pointer"
  }

  function overText(x, y) {
    let node = null, off = 0;
    if (document.caretPositionFromPoint) {
      const cp = document.caretPositionFromPoint(x, y);
      if (cp) { node = cp.offsetNode; off = cp.offset; }
    } else if (document.caretRangeFromPoint) {
      const cr = document.caretRangeFromPoint(x, y);
      if (cr) { node = cr.startContainer; off = cr.startOffset; }
    }
    if (!node || node.nodeType !== 3 || !node.data.trim()) return false;
    const range = document.createRange();
    for (const [a, b] of [[off - 1, off], [off, off + 1]]) {
      if (a < 0 || b > node.data.length) continue;
      range.setStart(node, a);
      range.setEnd(node, b);
      for (const r of range.getClientRects()) {
        if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return true;
      }
    }
    return false;
  }

  function shapeAt(now) {
    if (busy) return 'wait';
    if (now - shapeT < 90) return shapeVal;
    shapeT = now;
    const el = document.elementFromPoint(inp.x, inp.y);
    if (!el) return (shapeVal = 'arrow');
    if (el !== shapeEl || now - cursorReadT > 400) {
      shapeEl = el;
      cursorReadT = now;
      cursorVal = cssCursor(el);
    }
    if (cursorVal in CSS_SHAPE) return (shapeVal = CSS_SHAPE[cursorVal]);
    if (cursorVal === 'auto' && (el.isContentEditable || el.matches(TEXT_INPUT) || overText(inp.x, inp.y))) {
      return (shapeVal = 'ibeam');
    }
    return (shapeVal = 'arrow');
  }

  function resize() {
    dpr = window.devicePixelRatio || 1;
    const w = window.innerWidth, h = window.innerHeight;
    if (cv.width !== round(w * dpr) || cv.height !== round(h * dpr)) {
      cv.width = round(w * dpr);
      cv.height = round(h * dpr);
      cv.style.width = w + 'px';
      cv.style.height = h + 'px';
    }
    vw = document.documentElement.clientWidth || w;   // excludes the scrollbar
    vh = document.documentElement.clientHeight || h;
  }

  function frame(now) {
    raf = requestAnimationFrame(frame);
    const dt = clamp((now - last) / 1000, 1 / 240, 0.1);
    last = now;
    if (inp.x === null) return;
    resize();
    const visible = inp.inside || now - inp.outT < 2600;
    const wheel = inp.wheel, zoom = inp.zoom;
    inp.wheel = inp.zoom = 0;
    stick.update(dt, inp.x, inp.y, {
      lmb: inp.lmb, rmb: inp.rmb, shape: inp.inside ? shapeAt(now) : 'arrow', wheel, zoom, visible,
      walls: { left: 0, top: 0, right: vw - 1, bottom: vh - 1 },
    });
    if (inp.grab) { stick.setGrab(inp.grab); inp.grab = null; }
    for (const b of ['lmb', 'rmb']) {
      btn[b].fresh = false;
      if (btn[b].release) { btn[b].release = false; inp[b] = false; }
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    stick.render(ctx);
    if (visible && !keepCursor && !stick.hideDot && inp.inside) {     // the real hotspot
      ctx.beginPath();
      ctx.arc(inp.x, inp.y, 2.2, 0, TAU);
      ctx.fillStyle = '#000';
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = '#fff';
      ctx.stroke();
    }
  }

  // ------------------------------------------------------------ input
  const isMouse = (e) => !e.pointerType || e.pointerType === 'mouse';
  function move(e) {
    if (!isMouse(e)) return;
    inp.x = e.clientX;
    inp.y = e.clientY;
    inp.inside = true;
  }
  function down(e) {
    if (!isMouse(e)) return;
    move(e);
    if (e.button === 0) press('lmb');
    if (e.button === 2) press('rmb');
  }
  function up(e) {
    if (!isMouse(e)) return;
    if (e.button === 0) release('lmb');
    if (e.button === 2) release('rmb');
  }
  function cancel() {             // a native drag cancels the pointer stream; the drag events take over
    setTimeout(() => { if (!inp.nativeDrag) { release('lmb'); release('rmb'); } }, 60);
  }
  function dragStart(e) {
    inp.nativeDrag = true;
    inp.lmb = true;
    let box = [-20, -12, 20, 12];  // dragged text / anything without a box
    const el = e.target && e.target.getBoundingClientRect ? e.target : null;
    if (el && inp.x !== null) {
      const r = el.getBoundingClientRect();
      if (r.width <= 96 && r.height <= 96) {
        box = [r.left - inp.x, r.top - inp.y, r.right - inp.x, r.bottom - inp.y];
      } else {
        const w = 28, h = 22;
        box = [-w, -h, w, h];
      }
    }
    inp.grab = box;
  }
  function dragMove(e) {
    if (e.clientX || e.clientY) { inp.x = e.clientX; inp.y = e.clientY; inp.inside = true; }
  }
  function dragEnd() {
    inp.nativeDrag = false;
    release('lmb');
  }
  function wheel(e) {
    const px = e.deltaMode === 1 ? e.deltaY * 40 : e.deltaMode === 2 ? e.deltaY * 800 : e.deltaY;
    const units = -px * 1.2;      // ~one notch (100px) = 120, like Windows; positive = up
    if (e.ctrlKey) inp.zoom += units;
    else inp.wheel += units;
  }
  function out(e) {               // left the window: he runs into whichever edge it was
    if (e.relatedTarget || inp.x === null || inp.nativeDrag) return;
    const d = { left: inp.x, right: vw - 1 - inp.x, top: inp.y, bottom: vh - 1 - inp.y };
    const edge = Object.keys(d).reduce((a, b) => (d[a] <= d[b] ? a : b));
    if (edge === 'left') inp.x = 0;
    else if (edge === 'right') inp.x = vw - 1;
    else if (edge === 'top') inp.y = 0;
    else inp.y = vh - 1;
    inp.inside = false;
    inp.outT = performance.now();
  }
  function blur() { release('lmb'); release('rmb'); }
  function menu() { setTimeout(() => release('rmb'), 150); }

  const LISTEN = [
    ['pointermove', move], ['pointerdown', down], ['pointerup', up], ['pointercancel', cancel],
    ['dragstart', dragStart], ['dragover', dragMove], ['drag', dragMove], ['dragend', dragEnd], ['drop', dragEnd],
    ['wheel', wheel], ['mouseout', out], ['blur', blur], ['contextmenu', menu],
  ];

  function start() {
    if (running) return;
    running = true;
    if (!stick) stick = new Stick(scale);
    if (!cv) {
      cv = document.createElement('canvas');
      cv.setAttribute('aria-hidden', 'true');
      cv.style.cssText = 'position:fixed;left:0;top:0;pointer-events:none;z-index:2147483647;contain:strict;';
      ctx = cv.getContext('2d');
    }
    document.documentElement.appendChild(cv);
    if (!keepCursor) {
      styleEl = document.createElement('style');
      styleEl.textContent = `html.${HIDE_CLASS}, html.${HIDE_CLASS} * { cursor: none !important; }`;
      document.head.appendChild(styleEl);
      document.documentElement.classList.add(HIDE_CLASS);
    }
    for (const [ev, fn] of LISTEN) window.addEventListener(ev, fn, { capture: true, passive: true });
    resize();
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }

  function stop() {
    if (!running) return;
    running = false;
    cancelAnimationFrame(raf);
    for (const [ev, fn] of LISTEN) window.removeEventListener(ev, fn, { capture: true });
    document.documentElement.classList.remove(HIDE_CLASS);
    if (styleEl) styleEl.remove();
    if (cv) cv.remove();
  }

  window.StickMan = {
    start, stop,
    busy(on) { busy = on !== false; },
    get stick() { return stick; },
  };

  const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches && opt.reducedMotion !== 'ignore';
  if (finePointer && !reduced) {
    if (document.head && document.body) start();
    else document.addEventListener('DOMContentLoaded', start, { once: true });
  }
})();
