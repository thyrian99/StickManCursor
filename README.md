# StickManCursor

An orange stick figure that *is* your mouse cursor on Windows. Pure Python stdlib (tkinter + ctypes).

![Every pose, live (gallery.bat)](docs/gallery.png)

| Run | |
|---|---|
| `run.bat` | start the live cursor (no console) |
| `gallery.bat` | window showing every pose animated |
| `frames.bat` | step through the fire-pole spin frame by frame |
| `restore_cursors.bat` | put normal pointers back if the app was force-killed |

Hotkeys: **Ctrl+Alt+Q** quit · **Ctrl+Alt+P** toggle the precision dot ↔ normal Windows pointer.
Options: `--scale 1.6` (bigger guy), `--keep-pointer` (don't swap the system pointer for the dot).

## What he does

| You | He |
|---|---|
| move | runs that way, carrying the pointer like a torch (speed lines + dust when fast) |
| move *very* fast | speedster sprint: leans in, arms pumping, lightning crackling off his head; twice as fast and he leaves fading afterimages and lightning strikes behind, each strike glowing on for a second |
| fling up/down | hangs on by one arm, legs flailing |
| press & hold | winds up, fist cocked, shakes when fully charged |
| release | leaps and slams it down: BAM! / WHAM! / POW! |
| double-click | jab + quick front kick: JAB! KICK! |
| triple-click | jab + kick + spinning roundhouse with a swoosh: HI-YAH! |
| drag | faces the load, leans back, heaves; sweat + grunts. Let go → wipes brow |
| drag a desktop icon | squats, hoists the icon overhead, waddles it along; drop → dusts off hands |
| hit left/right/top screen edge | BONK! face-first into it, then woozy: stars circling, X eyes, wobbly knees |
| bottom screen edge | jumps in the water: front crawl when moving, treads water when still |
| right-click | chambers a kick; release → THWACK! |
| scroll up | climbs the pole hand-over-hand; the pole grows a little longer at the bottom each notch (no dot) |
| scroll down | spins down the pole like a firefighter, swinging round it; pole grows a little taller at the top each notch (no dot) |
| Ctrl+scroll up (zoom in) | mime-style: hauls in an invisible rope, hand over hand, one pull per notch (no dot) |
| Ctrl+scroll down (zoom out) | panics and sprints straight at you, growing with each notch: AAAH! (no dot) |
| idle | taps foot → sits → naps (zzz); startles awake when you move (no dot) |
| text I-beam | scribbles with a giant pencil (no dot) |
| link hand | hops and points, "!" |
| busy | runs in a hamster wheel (no dot) |
| app starting | jumping jacks |
| not allowed | arms crossed, head shaking, 🚫 |
| resize ↔ ↕ ⤡ ⤢ | stretches along the axis |
| move | flexes, 4-way arrows |
| help | scratches head, "?" |
| crosshair | kneels with a spyglass |

## How it works
A small click-through, always-on-top, colour-keyed window follows the pointer at 60 fps. Cursor shape comes from
`GetCursorInfo` (matched against the stock system cursor handles), buttons from `GetAsyncKeyState`, wheel from a
low-level mouse hook. Desktop icon position comes from Explorer's desktop list view
(`LVM_HITTEST`/`LVM_GETITEMRECT`), so he holds the real drag image. Only true screen edges count (an edge shared with
another monitor doesn't). The real pointer is swapped for a 5 px dot (`SetSystemCursor`) so clicks stay precise; it is
restored on exit via `SPI_SETCURSORS` (and logging off always resets it).

Limits: apps that draw their own custom cursors show the default pose; fullscreen games that hide the cursor hide him too.

## On your website

`web/stickman.js` is the same little guy for web pages: one file, no dependencies. Copy it next to your pages and add one line before `</body>`:

```html
<script src="stickman.js" defer></script>
```

- The edges of the browser window are his screen edges: he bonks into the top, left and right, and swims along the bottom.
- Poses follow the CSS `cursor` of whatever is under the pointer (links, text, `wait`, `not-allowed`, resize handles, `help`, `crosshair`, `move`), plus clicks, drags, scrolling and Ctrl+scroll.
- He stays out of the way on touch screens and when the visitor has asked for reduced motion.
- Options on the script tag: `data-scale="1.6"` (bigger), `data-keep-cursor="true"` (keep the normal pointer too), `data-reduced-motion="ignore"`.
- From script: `StickMan.stop()`, `StickMan.start()`, `StickMan.busy(true)` (hamster wheel while you load something).

Open `web/index.html` for a demo page with something to hover for every pose.

## License

MIT, see [LICENSE](LICENSE).
