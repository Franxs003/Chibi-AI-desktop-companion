"""Procedural chibi 'Nova' drawn on a Tk canvas (original design).

Look: long warm-orange hair, cream dress with terracotta trim,
a little spark-shaped hair clip.
"""
import math

HAIR = "#d97757"
HAIR_DARK = "#b85c3e"
SKIN = "#ffe6d5"
DRESS = "#f6efe6"
TRIM = "#c15f3c"
EYE = "#5a3222"
SHOE = "#4a3128"
BLUSH = "#f6a9a0"
CLIP = "#c15f3c"


def _oval(c, cx, cy, rx, ry, **kw):
    return c.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, **kw)


def _spark(c, cx, cy, r, color):
    for i in range(8):
        a = i * math.pi / 4
        rr = r if i % 2 == 0 else r * 0.6
        c.create_line(cx, cy, cx + rr * math.cos(a), cy + rr * math.sin(a),
                      fill=color, width=3, capstyle="round")


def draw_nova(c, x, y, state, t, facing=1, blink=False):
    """Draw Nova with feet at (x, y). state: idle/walk/sit/sleep/listening/
    thinking/talking/dragged/happy."""
    bob = math.sin(t * 3) * 2 if state not in ("sleep", "dragged") else 0
    sit = state in ("sit", "sleep")
    base = y - (18 if sit else 0)
    hy = base - 92 + bob          # head centre
    by = base - 46 + bob          # body top-ish

    # back hair
    sway = math.sin(t * 2) * 3 if state == "dragged" else 0
    c.create_polygon(x - 40, hy - 10, x + 40, hy - 10, x + 38 + sway, base - 22,
                     x - 38 + sway, base - 22, fill=HAIR, outline=HAIR_DARK,
                     smooth=True, width=2)

    # legs
    if sit:
        c.create_line(x - 12, base - 4, x - 26, base + 8, fill=SKIN, width=8, capstyle="round")
        c.create_line(x + 12, base - 4, x + 26, base + 8, fill=SKIN, width=8, capstyle="round")
        _oval(c, x - 28, base + 10, 7, 5, fill=SHOE, outline="")
        _oval(c, x + 28, base + 10, 7, 5, fill=SHOE, outline="")
    else:
        step = math.sin(t * 10) * 5 if state == "walk" else 0
        if state == "dragged":
            step = math.sin(t * 8) * 6
        for side, s in ((-1, step), (1, -step)):
            lx = x + side * 9
            c.create_line(lx, base - 20, lx + s, base - 5, fill=SKIN, width=8, capstyle="round")
            _oval(c, lx + s, base - 3, 7, 5, fill=SHOE, outline="")

    # dress
    c.create_polygon(x - 14, by, x + 14, by, x + 30, base - 14, x - 30, base - 14,
                     fill=DRESS, outline=TRIM, width=2, joinstyle="round")
    c.create_line(x - 29, base - 17, x + 29, base - 17, fill=TRIM, width=3)
    c.create_polygon(x - 6, by + 2, x + 6, by + 2, x, by + 10, fill=TRIM, outline="")

    # arms
    if state == "talking" or state == "happy":
        wave = math.sin(t * 8) * 8
        c.create_line(x + 14, by + 6, x + 30, by - 10 + wave, fill=SKIN, width=7, capstyle="round")
        c.create_line(x - 14, by + 6, x - 22, by + 24, fill=SKIN, width=7, capstyle="round")
    elif state == "thinking":
        c.create_line(x + 14, by + 6, x + 10, hy + 30, fill=SKIN, width=7, capstyle="round")
        c.create_line(x - 14, by + 6, x - 22, by + 24, fill=SKIN, width=7, capstyle="round")
    elif state == "dragged":
        c.create_line(x + 14, by + 6, x + 32, by - 16, fill=SKIN, width=7, capstyle="round")
        c.create_line(x - 14, by + 6, x - 32, by - 16, fill=SKIN, width=7, capstyle="round")
    else:
        sw = math.sin(t * 10) * 4 if state == "walk" else 0
        c.create_line(x + 14, by + 6, x + 22 + sw, by + 24, fill=SKIN, width=7, capstyle="round")
        c.create_line(x - 14, by + 6, x - 22 - sw, by + 24, fill=SKIN, width=7, capstyle="round")

    # head
    tilt = 4 if state == "listening" else 0
    hx = x + tilt
    _oval(c, hx, hy, 36, 33, fill=SKIN, outline=HAIR_DARK, width=1)
    # bangs
    c.create_polygon(hx - 38, hy + 4, hx - 30, hy - 30, hx, hy - 38, hx + 30, hy - 30,
                     hx + 38, hy + 4, hx + 24, hy - 14, hx + 12, hy - 4, hx + 2, hy - 18,
                     hx - 10, hy - 4, hx - 22, hy - 14, fill=HAIR, outline=HAIR_DARK,
                     smooth=True, width=2)
    # side locks
    c.create_polygon(hx - 38, hy - 6, hx - 30, hy - 6, hx - 32, hy + 30, hx - 40, hy + 26,
                     fill=HAIR, outline=HAIR_DARK, smooth=True)
    c.create_polygon(hx + 38, hy - 6, hx + 30, hy - 6, hx + 32, hy + 30, hx + 40, hy + 26,
                     fill=HAIR, outline=HAIR_DARK, smooth=True)
    _spark(c, hx + 24 * facing, hy - 26, 9, CLIP)

    # face
    ex = 13
    look = 2 * facing
    eye_y = hy + 6
    if state == "sleep" or blink:
        for side in (-1, 1):
            c.create_arc(hx + side * ex - 7, eye_y - 4, hx + side * ex + 7, eye_y + 6,
                         start=200, extent=140, style="arc", outline=EYE, width=2)
    elif state == "happy":
        for side in (-1, 1):
            c.create_arc(hx + side * ex - 7, eye_y - 2, hx + side * ex + 7, eye_y + 10,
                         start=20, extent=140, style="arc", outline=EYE, width=3)
    else:
        for side in (-1, 1):
            _oval(c, hx + side * ex + look, eye_y, 6, 8, fill=EYE, outline="")
            _oval(c, hx + side * ex + look - 2, eye_y - 3, 2, 2.5, fill="white", outline="")
            _oval(c, hx + side * ex + look + 2, eye_y + 3, 1.2, 1.2, fill="#f2c0a8", outline="")
    _oval(c, hx - 22, hy + 16, 6, 3, fill=BLUSH, outline="")
    _oval(c, hx + 22, hy + 16, 6, 3, fill=BLUSH, outline="")
    if state == "talking" and int(t * 8) % 2 == 0:
        _oval(c, hx, hy + 20, 4, 4, fill="#b0473a", outline="")
    elif state == "listening":
        _oval(c, hx, hy + 20, 3, 3, fill="#b0473a", outline="")
    else:
        c.create_arc(hx - 5, hy + 14, hx + 5, hy + 22, start=200, extent=140,
                     style="arc", outline=EYE, width=2)

    # props
    if state == "sleep":
        for i in range(3):
            ph = (t * 0.8 + i / 3) % 1
            c.create_text(x + 30 + ph * 20, hy - 30 - ph * 30, text="z",
                          fill="#7a8bb5", font=("Segoe UI", 9 + i * 3, "bold"))
    elif state == "thinking":
        for i in range(3):
            on = int(t * 4) % 4 > i
            _oval(c, x + 30 + i * 10, hy - 40, 3, 3, fill=TRIM if on else "#e8d9cc", outline="")
    elif state == "listening":
        r = 6 + (t * 20) % 10
        c.create_arc(hx + 34, hy - r, hx + 34 + 2 * r, hy + r, start=-45, extent=90,
                     style="arc", outline=TRIM, width=2)
    elif state == "happy":
        ph = (t * 1.5) % 1
        c.create_text(x - 30, hy - 30 - ph * 20, text="♥", fill="#e0607a",
                      font=("Segoe UI", 14))
