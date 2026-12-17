"""Little toys: a paper plane she throws at your cursor (its own click-through window)."""
import math
import random
import time
import tkinter as tk

from PIL import Image, ImageDraw

import layered

user32 = layered.user32


def plane_image(size=54):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size / 54
    pts = lambda p: [(x * s, y * s) for x, y in p]
    d.polygon(pts([(4, 27), (50, 14), (22, 30)]), fill=(255, 255, 255, 255), outline=(150, 130, 120, 255))
    d.polygon(pts([(22, 30), (50, 14), (26, 40)]), fill=(232, 226, 240, 255), outline=(150, 130, 120, 255))
    d.line(pts([(22, 30), (50, 14)]), fill=(193, 95, 60, 255), width=max(1, int(s)))
    return im


class PaperPlane:
    """Flies from (x0, y0) to wherever the cursor is, in an arc, then floats down."""

    def __init__(self, root, x0, y0, target, on_done=None):
        self.root, self.target, self.on_done = root, target, on_done
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.geometry("1x1+-100+-100")
        self.hwnd = layered.make_layered(self.win)
        style = user32.GetWindowLongPtrW(self.hwnd, -20)
        user32.SetWindowLongPtrW(self.hwnd, -20, style | 0x20 | 0x8)        # click-through, topmost
        self.img = plane_image()
        self.x0, self.y0 = x0, y0
        self.t0 = time.time()
        self.dur = 1.3
        self.lift = random.uniform(120, 220)
        self.step()

    def pos(self, p):
        tx, ty = self.target()
        x = self.x0 + (tx - self.x0) * p
        y = self.y0 + (ty - self.y0) * p - math.sin(math.pi * p) * self.lift
        return x, y

    def step(self):
        try:
            p = (time.time() - self.t0) / self.dur
            if p < 1:
                x, y = self.pos(p)
                x2, y2 = self.pos(min(1, p + 0.03))
                ang = math.degrees(math.atan2(-(y2 - y), x2 - x))
            else:                         # glide down after hitting the cursor
                q = p - 1
                if q > 0.9:
                    return self.done()
                x, y = self.pos(1)
                x += q * 60
                y += q * 90
                ang = -40
            im = self.img.rotate(ang, resample=Image.BICUBIC, expand=True)
            if p > 1.5:
                im.putalpha(im.getchannel("A").point(lambda a: int(a * max(0, (1.9 - p) / 0.4))))
            layered.blit(self.hwnd, im, x - im.width / 2, y - im.height / 2)
            self.root.after(16, self.step)
        except tk.TclError:
            pass

    def done(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if self.on_done:
            self.on_done()
