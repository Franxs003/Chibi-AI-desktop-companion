"""Create-a-character: pick pictures for each pose, cut out plain backgrounds, preview, save as a pack."""
import json
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

import character as ch

BG, ACCENT, INK, MUTED = "#fffaf5", "#c15f3c", "#3a2a22", "#8a7a70"
IMG_TYPES = [("Pictures", "*.png *.jpg *.jpeg *.webp")]


# ---------- picture cleanup ----------
def has_background(im):
    """True if the picture has no real transparency and its corners share one plain color."""
    if im.mode == "RGBA" and np.asarray(im.getchannel("A")).min() < 250:
        return False
    a = np.asarray(im.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    k = max(4, min(h, w) // 40)
    corners = np.concatenate([a[:k, :k].reshape(-1, 3), a[:k, -k:].reshape(-1, 3),
                              a[-k:, :k].reshape(-1, 3), a[-k:, -k:].reshape(-1, 3)])
    return float(corners.std(axis=0).max()) < 18


def cut_out(im, tolerance=60):
    """Removes a plain background (green screen, white...) connected to the edges and keeps the
    biggest figure. Soft edges, and green spill on the outline is toned down."""
    rgb = np.asarray(im.convert("RGB"), dtype=np.float32)
    h, w = rgb.shape[:2]
    k = max(4, min(h, w) // 40)
    bg = np.median(np.concatenate([rgb[:k, :k].reshape(-1, 3), rgb[:k, -k:].reshape(-1, 3),
                                   rgb[-k:, :k].reshape(-1, 3), rgb[-k:, -k:].reshape(-1, 3)]), axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    near = Image.fromarray(((dist < tolerance) * 255).astype(np.uint8)).copy()     # (a copy, so it can be filled)
    # only background that touches the border (keeps eyes/clothes of the same color)
    for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)) + tuple((x, 0) for x in range(0, w, 40)) + \
            tuple((x, h - 1) for x in range(0, w, 40)) + tuple((0, y) for y in range(0, h, 40)) + \
            tuple((w - 1, y) for y in range(0, h, 40)):
        if near.getpixel((x, y)) == 255:
            ImageDraw.floodfill(near, (x, y), 128)
    outside = np.asarray(near) == 128
    screen = float(bg.max() - bg.min()) > 90           # a colored screen (green/blue), not white/grey
    if screen:      # gaps inside hair etc. that are clearly the screen color, even if not touching the edge
        outside |= dist < tolerance * 0.75
    alpha = np.where(outside, 0.0, 255.0)
    # soft edge: pixels near the background color right next to it become partly see-through
    edge = np.clip((dist - tolerance * 0.55) / (tolerance * 0.9), 0, 1) * 255
    grow = max(3, (min(h, w) // 250) * 2 + 1)
    grown = Image.fromarray(outside.astype(np.uint8) * 255).filter(__import__("PIL.ImageFilter", fromlist=["x"]).MaxFilter(grow))
    ring = (np.asarray(grown) > 0) & ~outside
    alpha[ring] = np.minimum(alpha[ring], edge[ring])
    out = rgb.copy()
    if bg[1] > bg[0] + 40 and bg[1] > bg[2] + 40:          # green screen: remove green glow on edges
        lim = np.maximum(out[..., 0], out[..., 2])
        spill = ring | (alpha < 255)
        out[..., 1] = np.where(spill, np.minimum(out[..., 1], lim), out[..., 1])
    res = Image.fromarray(np.dstack([out, alpha]).astype(np.uint8), "RGBA")
    return keep_biggest(res)


def keep_biggest(im):
    """Drop stray bits (pieces of a neighbour picture in a sheet): keep the largest solid part."""
    a = np.asarray(im.getchannel("A")) > 40
    small = Image.fromarray(a.astype(np.uint8) * 255).resize((max(1, im.width // 4), max(1, im.height // 4)))
    lab = np.asarray(small) > 0
    seen = np.zeros_like(lab, dtype=np.int32)
    best, best_n, cur = 0, 0, 0
    H, W = lab.shape
    for y in range(H):
        for x in range(W):
            if lab[y, x] and not seen[y, x]:
                cur += 1
                stack, n = [(y, x)], 0
                seen[y, x] = cur
                while stack:
                    cy, cx = stack.pop()
                    n += 1
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < H and 0 <= nx < W and lab[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = cur
                            stack.append((ny, nx))
                if n > best_n:
                    best, best_n = cur, n
    if not best:
        return im
    keep = Image.fromarray(((seen == best) * 255).astype(np.uint8)).resize(im.size).filter(
        __import__("PIL.ImageFilter", fromlist=["x"]).MaxFilter(9))
    arr = np.asarray(im).copy()
    arr[..., 3] = np.where(np.asarray(keep) > 0, arr[..., 3], 0)
    return Image.fromarray(arr, "RGBA")


def tidy(im, cut):
    im = im.convert("RGBA")
    if cut and has_background(im):
        im = cut_out(im)
    box = im.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    return im.crop(box) if box else im


def check_pose(im):
    """Warnings worth showing: cut-off figure, tiny picture."""
    warn = []
    a = np.asarray(im.getchannel("A")) > 40
    if a.size and (a[:, 0].mean() > 0.08 or a[:, -1].mean() > 0.08):
        warn.append("looks cut off at the side")
    if im.height < 120:
        warn.append("very small")
    return warn


STANDING = {"walk", "talking", "listening", "thinking", "happy", "dragged", "wave", "snack", "dance", "music",
            "cheer", "angry", "blink_1", "blink_2"}


# ---------- the window ----------
class Maker:
    def __init__(self, app=None, root=None, on_done=None):
        self.app, self.on_done = app, on_done
        self.win = tk.Toplevel(root or app.root)
        self.win.title("Create a character")
        self.win.config(bg=BG)
        self.win.geometry("980x720")
        self.files = {}          # pose -> [paths] (several = animation frames)
        self.thumbs = {}
        self.rows = {}
        self.cut = tk.BooleanVar(value=True)
        self.build()

    def build(self):
        w = self.win
        top = tk.Frame(w, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(top, text="Name", bg=BG, fg=INK).grid(row=0, column=0, sticky="w")
        self.name = tk.Entry(top, width=24)
        self.name.grid(row=0, column=1, sticky="w", padx=6)
        tk.Label(top, text="Wake word", bg=BG, fg=INK).grid(row=0, column=2, sticky="w", padx=(16, 0))
        self.wake = tk.Entry(top, width=22)
        self.wake.grid(row=0, column=3, sticky="w", padx=6)
        tk.Label(top, text="(e.g. \"hey luna\" - pick something that's easy to say)", bg=BG, fg=MUTED).grid(row=0, column=4, sticky="w")
        tk.Label(top, text="Personality", bg=BG, fg=INK).grid(row=1, column=0, sticky="nw", pady=(6, 0))
        self.persona = tk.Text(top, width=90, height=3, font=("Segoe UI", 9), wrap="word")
        self.persona.grid(row=1, column=1, columnspan=4, sticky="w", padx=6, pady=(6, 0))
        self.persona.insert("1.0", "a cheerful little desktop companion; warm, playful and a bit cheeky")

        bar = tk.Frame(w, bg=BG)
        bar.pack(fill="x", padx=12, pady=6)
        tk.Button(bar, text="📁 Add a folder of pictures (auto-match by file name)", command=self.add_folder,
                  relief="flat", bg=ACCENT, fg="white", padx=8).pack(side="left")
        tk.Checkbutton(bar, text="Remove plain backgrounds (green screen, white...)", variable=self.cut, bg=BG,
                       command=self.refresh_all).pack(side="left", padx=12)

        body = tk.Frame(w, bg=BG)
        body.pack(fill="both", expand=True, padx=12)
        canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        self.grid = tk.Frame(canvas, bg=BG)
        self.grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.grid, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))
        for i, (pose, desc) in enumerate(ch.POSES):
            f = tk.Frame(self.grid, bg="#fbeee6" if pose == "idle" else BG, padx=6, pady=4)
            f.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=3)
            img = tk.Label(f, bg=f["bg"], width=10, height=5, text="—", fg=MUTED)
            img.grid(row=0, column=0, rowspan=3, padx=(0, 8))
            tk.Label(f, text=pose + ("  *" if pose == "idle" else ""), bg=f["bg"], fg=ACCENT,
                     font=("Segoe UI", 10, "bold")).grid(row=0, column=1, sticky="w")
            tk.Label(f, text=desc, bg=f["bg"], fg=MUTED, font=("Segoe UI", 8)).grid(row=1, column=1, sticky="w")
            info = tk.Label(f, text="not set (uses idle)" if pose != "idle" else "required", bg=f["bg"], fg=INK,
                            font=("Segoe UI", 8))
            info.grid(row=2, column=1, sticky="w")
            btns = tk.Frame(f, bg=f["bg"])
            btns.grid(row=0, column=2, rowspan=3, padx=6)
            tk.Button(btns, text="Pick...", relief="flat", command=lambda p=pose: self.pick(p)).pack(fill="x")
            tk.Button(btns, text="Clear", relief="flat", command=lambda p=pose: self.set(p, [])).pack(fill="x", pady=2)
            self.rows[pose] = (img, info)

        foot = tk.Frame(w, bg=BG)
        foot.pack(fill="x", padx=12, pady=10)
        self.status = tk.Label(foot, text="Tip: name files like idle.png, walk_1.png, walk_2.png, talking.png... "
                                          "and add the whole folder at once.", bg=BG, fg=MUTED)
        self.status.pack(side="left")
        tk.Button(foot, text="Save character", command=self.save, relief="flat", bg=ACCENT, fg="white",
                  padx=12).pack(side="right")
        tk.Button(foot, text="Preview", command=self.preview, relief="flat", padx=12).pack(side="right", padx=6)

    # ---- picking ----
    def add_folder(self):
        d = filedialog.askdirectory(parent=self.win, title="Folder with your character's pictures")
        if not d:
            return
        found = 0
        names = [p for p, _ in ch.POSES]
        for f in sorted(os.listdir(d)):
            if not f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                continue
            stem = os.path.splitext(f)[0].lower()
            stem = re.sub(r"[\s-]+", "_", stem)
            m = re.match(r"^(.+?)(?:_(\d+))?$", stem)
            base = m.group(1)
            pose = next((p for p in sorted(names, key=len, reverse=True) if base == p or base.endswith("_" + p)
                         or base.startswith(p + "_")), None)
            if base in ("blink", "blinking") and m.group(2):
                pose = f"blink_{m.group(2)}"
            if not pose:
                continue
            self.files.setdefault(pose, [])
            if os.path.join(d, f) not in self.files[pose]:
                self.files[pose].append(os.path.join(d, f))
            found += 1
        for p in self.files:
            self.refresh(p)
        if not self.name.get().strip():
            self.name.insert(0, os.path.basename(d).replace("_", " ").title())
        self.status.config(text=f"Matched {found} picture{'s' if found != 1 else ''} by name. Use Pick... for the rest.")

    def pick(self, pose):
        ps = filedialog.askopenfilenames(parent=self.win, title=f"Picture(s) for {pose} - several = animation",
                                         filetypes=IMG_TYPES)
        if ps:
            self.set(pose, list(ps))

    def set(self, pose, paths):
        self.files[pose] = paths
        self.refresh(pose)

    def processed(self, pose):
        out = []
        for p in self.files.get(pose, []):
            try:
                out.append(tidy(Image.open(p), self.cut.get()))
            except Exception as e:
                self.status.config(text=f"Couldn't open {os.path.basename(p)}: {e}")
        return out

    def refresh_all(self):
        for p in list(self.files):
            self.refresh(p)

    def refresh(self, pose):
        img, info = self.rows[pose]
        ims = self.processed(pose)
        if not ims:
            img.config(image="", text="—", width=10, height=5)
            info.config(text="not set (uses idle)" if pose != "idle" else "required")
            return
        t = ims[0].copy()
        t.thumbnail((70, 80))
        bgc = Image.new("RGBA", (74, 84), (236, 226, 218, 255))
        bgc.alpha_composite(t, ((74 - t.width) // 2, 84 - t.height))
        self.thumbs[pose] = ImageTk.PhotoImage(bgc)
        img.config(image=self.thumbs[pose], text="", width=74, height=84)
        warn = sorted({w for im in ims for w in check_pose(im)})
        txt = f"{len(ims)} frame{'s' if len(ims) > 1 else ''}" if len(ims) > 1 else os.path.basename(self.files[pose][0])
        info.config(text=txt[:40] + ("  ⚠ " + ", ".join(warn) if warn else ""), fg="#b0401e" if warn else INK)

    # ---- output ----
    def scaled(self, height=260):
        """All poses at the same drawing scale as idle (so she doesn't grow when she sits)."""
        idle = self.processed("idle")
        if not idle:
            return None
        k = height / idle[0].height
        out = {}
        for pose, _ in ch.POSES:
            ims = idle if pose == "idle" else self.processed(pose)
            if not ims:
                continue
            if pose in STANDING:      # standing poses: as tall as idle, whatever size they were drawn at
                kk = height / max(im.height for im in ims)
            else:                     # sitting, sleeping, jumping: same drawing scale as idle,
                kk = k                # unless drawn at a very different size (then match by width)
                if not 0.55 < max(im.width for im in ims) / idle[0].width < 1.8:
                    kk = idle[0].width * k / max(im.width for im in ims)
            out[pose] = [im.resize((max(1, round(im.width * kk)), max(1, round(im.height * kk))), Image.LANCZOS)
                         for im in ims]
        return out

    def preview(self):
        poses = self.scaled()
        if not poses:
            return messagebox.showinfo("Preview", "Add an idle picture first.", parent=self.win)
        items = [(p, im) for p, ims in poses.items() for im in ims[:1]]
        cols = 7
        sheet = Image.new("RGBA", (cols * 150, ((len(items) + cols - 1) // cols) * 300), (60, 70, 90, 255))
        d = ImageDraw.Draw(sheet)
        for i, (p, im) in enumerate(items):
            x, y = (i % cols) * 150, (i // cols) * 300
            t = im.copy()
            t.thumbnail((140, 265))
            sheet.alpha_composite(t, (x + (150 - t.width) // 2, y + 280 - t.height))
            d.text((x + 6, y + 4), p, fill=(255, 255, 255, 255))
        top = tk.Toplevel(self.win)
        top.title("Preview - same scale as on your desktop")
        sheet.thumbnail((1200, 800))
        top._img = ImageTk.PhotoImage(sheet)
        tk.Label(top, image=top._img, bg="#3c465a").pack()

    def save(self):
        name = self.name.get().strip()
        if not name:
            return messagebox.showinfo("Save", "Give your character a name first.", parent=self.win)
        poses = self.scaled()
        if not poses:
            return messagebox.showinfo("Save", "The idle picture is required (standing, facing you or right).",
                                       parent=self.win)
        cid = ch.slug(name)
        dest = os.path.join(ch.FOLDER, cid)
        if os.path.exists(dest) and not messagebox.askyesno("Save", f"There's already a character called {cid}. "
                                                            "Replace its pictures?", parent=self.win):
            return
        os.makedirs(dest, exist_ok=True)
        for f in os.listdir(dest):
            if f.lower().endswith(".png"):
                os.remove(os.path.join(dest, f))
        for pose, ims in poses.items():
            if len(ims) == 1:
                ims[0].save(os.path.join(dest, f"{pose}.png"))
            else:
                for i, im in enumerate(ims, 1):
                    im.save(os.path.join(dest, f"{pose}_{i}.png"))
        wake = self.wake.get().strip().lower() or f"hey {name.lower()}"
        meta_path = os.path.join(dest, "character.json")
        meta = {}
        if os.path.exists(meta_path):
            try:
                meta = json.load(open(meta_path, encoding="utf-8"))
            except ValueError:
                meta = {}
        meta.update({"name": name, "personality": self.persona.get("1.0", "end").strip() or ch.DEFAULT_PERSONALITY,
                     "wake_words": [wake, wake.replace("hey ", "")] if wake.startswith("hey ") else [wake]})
        meta.setdefault("lines", {k: [] for k in ch.LINE_KINDS})
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False)
        self.status.config(text=f"Saved to characters/{cid}!")
        if self.on_done:
            self.on_done(cid)
        if messagebox.askyesno("Saved!", f"{name} is ready! Use {name} now? (the app restarts)\n\n"
                                         f"You can add their own lines later in characters/{cid}/character.json.",
                               parent=self.win):
            self.use(cid, meta)
        self.win.destroy()

    def use(self, cid, meta):
        if not self.app:
            return
        words = meta.get("wake_words", [])
        self.app.save_cfg({"character": cid, "name": meta["name"], "wake_phrases": words, "wake_sounds_like": words})
        self.app.restart()


def open_maker(app):
    return Maker(app)
