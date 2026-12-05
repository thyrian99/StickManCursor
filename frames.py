"""Frame-by-frame viewer for StickManCursor poses, for reviewing animation details.

    py frames.py            fire-pole slide (scroll down), 16 numbered frames per turn
    py frames.py 24         same, 24 frames per turn

Left/Right arrow keys step the big preview through the frames; click a small frame to jump to it.
"""
import math
import sys
import tkinter as tk

import stickcursor as sc


def pose_slide(spin, scale):
    """A Stick frozen in the fire-pole slide at a given spin angle."""
    st = sc.Stick(scale)
    for k in range(60):                      # settle the pose (it blends toward its target)
        st.update(1 / 60, 0, 0, wheel=-120 if k % 10 == 0 else 0)
        st.spin = st.spin_target = spin
        st.pole_extra = st.pole_vis = 0.0
    st.particles = []
    return st


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    k = sc.dpi_scale()
    small, big = 1.5 * k, 3.2 * k
    cols = 8
    rows = math.ceil(n / cols)
    cw, ch = int(80 * k), int(175 * k)
    bw = int(260 * k)
    W, H = max(cols * cw, bw * 2), int(330 * k) + rows * ch
    root = tk.Tk()
    root.title("StickManCursor frames: fire-pole slide")
    cv = tk.Canvas(root, width=W, height=H, bg="#efe9e1", highlightthickness=0)
    cv.pack()
    frames = [(i, 2 * math.pi * i / n) for i in range(n)]
    cur = [0]

    def draw():
        cv.delete("all")
        i, th = frames[cur[0]]
        cv.create_text(W / 2, 14 * k, text=f"Frame {i + 1} of {n}   ({math.degrees(th):.0f} deg round the pole)"
                       "   -   arrow keys to step, click a frame below", font=("Segoe UI", -int(13 * k)), fill="#333")
        pose_slide(th, big).render(cv, -W / 2, -172 * k)
        for j, (fi, fth) in enumerate(frames):
            x0, y0 = (j % cols) * cw, int(330 * k) + (j // cols) * ch
            if fi == i:
                cv.create_rectangle(x0 + 2, y0 + 2, x0 + cw - 2, y0 + ch - 2, outline="#ff7a1a", width=3)
            pose_slide(fth, small).render(cv, -(x0 + cw / 2), -(y0 + 75 * k))
            cv.create_text(x0 + cw / 2, y0 + ch - 12 * k, text=str(fi + 1), font=("Segoe UI", -int(12 * k), "bold"),
                           fill="#333")

    def step(d):
        cur[0] = (cur[0] + d) % n
        draw()

    def click(ev):
        j = (ev.x // cw) + cols * ((ev.y - int(330 * k)) // ch)
        if ev.y >= int(330 * k) and 0 <= j < n:
            cur[0] = j
            draw()

    root.bind("<Left>", lambda e: step(-1))
    root.bind("<Right>", lambda e: step(1))
    cv.bind("<Button-1>", click)
    draw()
    root.mainloop()


if __name__ == "__main__":
    main()
