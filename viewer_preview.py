import os
import math
import tkinter as tk

from PIL import Image, ImageTk

from metadata import get_shot_date
from theme import (
    ZOOM_MIN, PAN_MARGIN, MAX_SCALE, DRAG_ZOOM_SPEED, RESAMPLE,
)


class PreviewMixin:
    # ---------- 회전 ----------
    @staticmethod
    def rotated(im, ang):
        tr = getattr(Image, "Transpose", Image)
        table = {90: tr.ROTATE_270, 180: tr.ROTATE_180, 270: tr.ROTATE_90}
        return im.transpose(table[ang]) if ang in table else im

    def thumb_photo(self, i):
        im = self.thumb_src[i]
        ang = self.rotations.get(self.files[i], 0) if i < len(self.files) else 0
        return ImageTk.PhotoImage(self.rotated(im, ang))

    def rotate_view(self, step):
        if self.video_mode or self.img is None or self.base_img is None or not self.cur:
            return
        ang = (self.rotations.get(self.cur, 0) + step) % 360
        if ang:
            self.rotations[self.cur] = ang
        else:
            self.rotations.pop(self.cur, None)
        self.img = self.rotated(self.base_img, ang)
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()
        i = self.sel
        if 0 <= i < len(self.files) and self.files[i] == self.cur and i in self.thumb_src:
            photo = self.thumb_photo(i)
            self.thumb_photos[i] = photo
            item = self.items.get(i)
            if item:
                self.canvas.itemconfig(item[1], image=photo)

    # ---------- 동영상 ----------
    def view_size(self):
        return max(self.preview.winfo_width(), 50), max(self.preview.winfo_height(), 50)

    def fit_scale(self):
        w, h = self.view_size()
        iw, ih = self.img.size
        return min(w / iw, h / ih, 8.0 if self.fullscreen else 1.0)

    def clamp_offsets(self, w, h, dw, dh):
        max_x = max(0.0, (dw - w) / 2)
        max_y = max(0.0, (dh - h) / 2)
        self.ox = max(-max_x, min(max_x, self.ox))
        self.oy = max(-max_y, min(max_y, self.oy))

    def resize_region(self, box, out):
        try:
            return self.img.resize(out, RESAMPLE, box=box, reducing_gap=2.0)
        except TypeError:
            return self.img.resize(out, RESAMPLE, box=box)

    def render(self, margin=False):
        if self.img is None:
            return
        w, h = self.view_size()
        iw, ih = self.img.size
        s = self.fit_scale() * self.zoom
        self.cur_scale = s
        dw, dh = iw * s, ih * s
        self.clamp_offsets(w, h, dw, dh)

        mx, my = (w * PAN_MARGIN, h * PAN_MARGIN) if margin else (0.0, 0.0)
        x0 = (w - dw) / 2 + self.ox
        y0 = (h - dh) / 2 + self.oy
        vx0, vy0 = max(-mx, x0), max(-my, y0)
        vx1, vy1 = min(w + mx, x0 + dw), min(h + my, y0 + dh)
        if vx1 - vx0 < 1 or vy1 - vy0 < 1:
            self.clear_preview()
            return

        box = ((vx0 - x0) / s, (vy0 - y0) / s, (vx1 - x0) / s, (vy1 - y0) / s)
        out = (max(1, round(vx1 - vx0)), max(1, round(vy1 - vy0)))
        im = self.resize_region(box, out)
        self.photo = ImageTk.PhotoImage(im)
        rx, ry = round(vx0), round(vy0)
        self.preview.itemconfig(self.prev_item, image=self.photo)
        self.preview.coords(self.prev_item, rx, ry)
        self.cache = {"x": rx, "y": ry, "w": out[0], "h": out[1],
                      "ox": self.ox, "oy": self.oy}
        self.update_status()

    def schedule_render(self):
        if self.render_job is None:
            self.render_job = self.root.after_idle(self.run_scheduled)

    def run_scheduled(self):
        self.render_job = None
        self.render()

    def update_status(self):
        iw, ih = self.img.size
        hidden = self.settings.get("status_hidden", [])
        parts = []
        if "name" not in hidden:
            parts.append(os.path.basename(self.cur))
        if "res" not in hidden:
            parts.append(f"{iw}x{ih}")
        if "size" not in hidden:
            parts.append(f"{os.path.getsize(self.cur) / 1024:,.0f} KB")
        if "date" not in hidden or "time" not in hidden:
            cache = self.__dict__.setdefault("shot_date_cache", {})
            if self.cur not in cache:
                cache[self.cur] = get_shot_date(self.cur)
            shot_date, _, shot_time = cache[self.cur].partition(" ")
            shot = []
            if shot_date and "date" not in hidden:
                shot.append(f"촬영일 {shot_date}")
            if shot_time and "time" not in hidden:
                shot.append(shot_time)
            if shot:
                parts.append(" ".join(shot))
        if "zoom" not in hidden:
            parts.append(f"확대 {self.cur_scale * 100:.0f}%")
        if "rot" not in hidden and self.cur in self.rotations:
            parts.append(f"회전 {self.rotations[self.cur]}\u00b0")
        self.status.config(text="  |  ".join(parts))

    def zoom_by(self, ratio, ax=None, ay=None):
        if self.img is None:
            return
        w, h = self.view_size()
        if ax is None:
            ax = w / 2
        if ay is None:
            ay = h / 2
        fit = self.fit_scale()
        new = max(ZOOM_MIN, min(MAX_SCALE / fit, self.zoom * ratio))
        r = new / self.zoom
        self.ox = (ax - w / 2) - (ax - w / 2 - self.ox) * r
        self.oy = (ay - h / 2) - (ay - h / 2 - self.oy) * r
        self.zoom = new
        self.schedule_render()

    def reset_view(self):
        if self.img is None:
            return
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()

    def on_double_click(self, e):
        if self.space_down or self.img is None:
            return
        if abs(self.zoom - 1.0) < 0.01:
            pct = self.settings.get("double_zoom", 260)
            w, h = self.view_size()
            new = max(ZOOM_MIN, min(MAX_SCALE / self.fit_scale(), 1 + pct / 100))
            r = new / self.zoom
            self.ox = -(e.x - w / 2 - self.ox) * r
            self.oy = -(e.y - h / 2 - self.oy) * r
            self.zoom = new
            self.render()
        else:
            self.reset_view()

    def set_cursor(self, name):
        try:
            self.preview.config(cursor=name)
        except tk.TclError:
            self.preview.config(cursor="fleur" if name else "")

    def on_zoom_press(self, e):
        self.preview.focus_set()
        self.last_xy = (e.x, e.y)
        self.zoom_anchor = (e.x, e.y)
        if self.space_down:
            self.start_pan()

    def on_zoom_drag(self, e):
        if self.panning:
            self.on_pan_drag(e)
            return
        dx, dy = e.x - self.last_xy[0], e.y - self.last_xy[1]
        self.last_xy = (e.x, e.y)
        if self.space_down:
            return
        delta = dx - dy
        if delta:
            ax, ay = self.zoom_anchor
            self.zoom_by(math.exp(delta * DRAG_ZOOM_SPEED), ax, ay)

    def on_space_down(self, _):
        if self.video_mode:
            if not self.space_held:
                self.space_held = True
                self.video_toggle()
            return
        if self.space_job:
            self.root.after_cancel(self.space_job)
            self.space_job = None
        if not self.space_down:
            self.space_down = True
            self.set_cursor("hand2")

    def on_space_up(self, _):
        self.space_held = False
        if self.video_mode:
            return
        if self.space_job:
            self.root.after_cancel(self.space_job)
        self.space_job = self.root.after(30, self.clear_space)

    def clear_space(self):
        self.space_job = None
        self.space_down = False
        self.set_cursor("")

    def start_pan(self):
        self.panning = self.img is not None
        if self.panning:
            self.set_cursor("fleur")

    def on_pan_press(self, e):
        self.preview.focus_set()
        self.last_xy = (e.x, e.y)
        self.start_pan()

    def on_pan_release(self, _):
        if self.panning:
            self.panning = False
            self.set_cursor("hand2" if self.space_down else "")

    def on_pan_drag(self, e):
        if self.img is None or not self.panning:
            return
        self.ox += e.x - self.last_xy[0]
        self.oy += e.y - self.last_xy[1]
        self.last_xy = (e.x, e.y)

        w, h = self.view_size()
        iw, ih = self.img.size
        sc = self.fit_scale() * self.zoom
        dw, dh = iw * sc, ih * sc
        self.clamp_offsets(w, h, dw, dh)

        c = self.cache
        if c is not None and abs(sc - self.cur_scale) < 1e-9:
            x0 = (w - dw) / 2 + self.ox
            y0 = (h - dh) / 2 + self.oy
            vx0, vy0 = max(0.0, x0), max(0.0, y0)
            vx1, vy1 = min(float(w), x0 + dw), min(float(h), y0 + dh)
            px = c["x"] + (self.ox - c["ox"])
            py = c["y"] + (self.oy - c["oy"])
            if (px <= vx0 + 1 and px + c["w"] >= vx1 - 1
                    and py <= vy0 + 1 and py + c["h"] >= vy1 - 1):
                self.preview.coords(self.prev_item, round(px), round(py))
                return
        self.render(margin=True)

    def on_resize(self, _):
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(100, self.render)
