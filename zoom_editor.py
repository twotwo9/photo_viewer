import math
from PIL import Image, ImageTk
from adjust_editor import AdjustEditor
from photo_adjust import adjust_photo


class ZoomEditor(AdjustEditor):
    def __init__(self, *args, **kwargs):
        self.view_zoom = 1.
        self.pan = (0., 0.)
        self.scrub = None
        self.pan_start = None
        self.last_size = None
        self.zoom_job = None
        self.pending_zoom = None
        self.double_restore = None
        super().__init__(*args, **kwargs)
        self.cv.bind('<Shift-ButtonPress-1>', self.scrub_start)
        self.cv.bind('<Shift-B1-Motion>', self.scrub_move)
        self.cv.bind('<Shift-Double-Button-1>', self.double_zoom)
        self.cv.bind('<ButtonRelease-1>', self.release)
        self.cv.bind('<ButtonPress-2>', self.pan_press)
        self.cv.bind('<B2-Motion>', self.pan_move)
        self.cv.bind('<ButtonRelease-2>', self.pan_release)
        self.cv.bind('<ButtonPress-3>', self.pan_press)
        self.cv.bind('<B3-Motion>', self.pan_move)
        self.cv.bind('<ButtonRelease-3>', self.pan_release)
        for seq, ratio in [('<bracketleft>', 1/1.2), ('<minus>', 1/1.2), ('<KP_Subtract>', 1/1.2),
                           ('<bracketright>', 1.2), ('<equal>', 1.2), ('<plus>', 1.2), ('<KP_Add>', 1.2)]:
            self.win.bind_class(self.key_tag, seq, self.key_zoom(ratio))
        self.win.bind_class(self.key_tag, '<Key-0>', self.key_fit)
        self.info.configure(wraplength=0, width=1)

    def typing(self, event):
        return event.widget.winfo_class() in ('Entry', 'TEntry', 'Text', 'Spinbox', 'TSpinbox', 'TCombobox')

    def key_zoom(self, ratio):
        def handler(event):
            if self.typing(event): return
            self.zoom_at(ratio)
            return 'break'
        return handler

    def key_fit(self, event):
        if self.typing(event): return
        self.fit_view()
        return 'break'

    def fit_view(self):
        self.double_restore = None
        self.view_zoom = 1.
        self.pan = (0., 0.)
        self.redraw()

    def zoom_at(self, ratio, x=None, y=None):
        cw, ch = max(50, self.cv.winfo_width()), max(50, self.cv.winfo_height())
        if x is None: x, y = cw / 2, ch / 2
        iw, ih = self.im.size
        fit = min((cw-16)/iw, (ch-16)/ih, 4.)
        old = max(1e-8, self.scale)
        target = max(fit * .05, min(16., fit * self.view_zoom * ratio))
        px, py = (x-self.off[0])/old, (y-self.off[1])/old
        self.view_zoom = target / fit
        self.pan = (x-px*target-(cw-iw*target)/2,
                    y-py*target-(ch-ih*target)/2)
        self.redraw()

    def double_zoom(self, event):
        self.flush_zoom()
        self.scrub = None
        self.start = None
        if self.double_restore is not None:
            self.double_restore = None
            self.fit_view()
            return 'break'
        self.double_restore = (self.view_zoom, self.pan)
        try:
            percent = float(self.o.settings.get('double_zoom', 260))
        except (ValueError, TypeError):
            percent = 260.
        self.zoom_at(1. + max(10., min(1000., percent)) / 100., event.x, event.y)
        return 'break'

    def scrub_start(self, event):
        self.flush_zoom()
        self.cv.focus_set()
        self.start = None
        self.scrub = (event.x, event.y, self.scale,
                      (event.x-self.off[0])/self.scale,
                      (event.y-self.off[1])/self.scale)
        return 'break'

    def scrub_move(self, event):
        if self.scrub is None: return 'break'
        ax, ay, initial, image_x, image_y = self.scrub
        delta = max(-1200, min(1200, event.x-ax))
        self.pending_zoom = (initial * math.exp(delta * .006), ax, ay, image_x, image_y)
        if self.zoom_job is None:
            self.zoom_job = self.win.after(16, self.flush_zoom)
        return 'break'

    def flush_zoom(self):
        if self.zoom_job is not None:
            self.win.after_cancel(self.zoom_job)
            self.zoom_job = None
        pending, self.pending_zoom = self.pending_zoom, None
        if pending is None or not self.alive(): return
        target, ax, ay, image_x, image_y = pending
        cw, ch = max(50, self.cv.winfo_width()), max(50, self.cv.winfo_height())
        iw, ih = self.im.size
        fit = min((cw-16)/iw, (ch-16)/ih, 4.)
        target = max(fit*.05, min(16., target))
        self.view_zoom = target/fit
        self.pan = (ax-image_x*target-(cw-iw*target)/2,
                    ay-image_y*target-(ch-ih*target)/2)
        self.redraw()

    def on_motion(self, event):
        if self.scrub is not None: return self.scrub_move(event)
        return super().on_motion(event)

    def release(self, event):
        if self.scrub is not None:
            self.scrub_move(event)
            self.flush_zoom()
            self.scrub = None
            return 'break'
        return super().on_release(event)

    def pan_press(self, event):
        self.pan_start = (event.x, event.y, self.pan)
        return 'break'

    def pan_move(self, event):
        if self.pan_start:
            x, y, (px, py) = self.pan_start
            self.pan = (px+event.x-x, py+event.y-y)
            self.redraw()
        return 'break'

    def pan_release(self, event):
        self.pan_start = None
        return 'break'

    def redraw(self):
        self.redraw_job = None
        if not self.alive(): return
        iw, ih = self.im.size
        if self.last_size is not None and self.last_size != (iw, ih):
            self.view_zoom, self.pan = 1., (0., 0.)
        self.last_size = (iw, ih)
        cw, ch = max(50, self.cv.winfo_width()), max(50, self.cv.winfo_height())
        fit = min((cw-16)/iw, (ch-16)/ih, 4.)
        scale = max(fit*.05, min(16., fit*self.view_zoom))
        self.view_zoom = scale/fit
        dw, dh = iw*scale, ih*scale
        px = max(-max(0., (dw-cw)/2), min(max(0., (dw-cw)/2), self.pan[0]))
        py = max(-max(0., (dh-ch)/2), min(max(0., (dh-ch)/2), self.pan[1]))
        self.pan = (px, py)
        self.scale = scale
        x, y = (cw-dw)/2+px, (ch-dh)/2+py
        self.off = (x, y)
        left, top, right, bottom = max(0., x), max(0., y), min(float(cw), x+dw), min(float(ch), y+dh)
        box = ((left-x)/scale, (top-y)/scale,
               (right-x)/scale, (bottom-y)/scale)
        out = (max(1, round(right-left)), max(1, round(bottom-top)))
        if self.pending():
            # Process the visible original-image region rather than a whole-image thumbnail.
            pad = 16
            region = (max(0, math.floor(box[0])-pad), max(0, math.floor(box[1])-pad),
                      min(iw, math.ceil(box[2])+pad), min(ih, math.ceil(box[3])+pad))
            values = self.values()
            key = (id(self.im), region, tuple(sorted(values.items())))
            if getattr(self, '_region_key', None) != key:
                patch = self.im.crop(region)
                patch.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                self._region_image = adjust_photo(patch, values)
                self._region_key = key
            patch = self._region_image
            rx = patch.width / (region[2]-region[0])
            ry = patch.height / (region[3]-region[1])
            local_box = ((box[0]-region[0])*rx, (box[1]-region[1])*ry,
                         (box[2]-region[0])*rx, (box[3]-region[1])*ry)
            disp = patch.resize(out, Image.Resampling.BILINEAR, box=local_box)
        else:
            self._region_key = None
            self._region_image = None
            disp = self.im.resize(out, Image.Resampling.BILINEAR, box=box)
        self.photo = ImageTk.PhotoImage(disp)
        self.cv.delete('all')
        self.cv.create_image(left, top, anchor='nw', image=self.photo)
        if self.sel: self.draw_sel()
        self.update_buttons()
        note = ' | 현재 영역 보정 미리보기' if self.pending() else ''
        self.info.config(text=f'{iw} x {ih} px | 확대율 {scale*100:.1f}%{note}')

    def preview_adjust(self):
        self.adjust_job = None
        if self.closed:
            return
        self.adjust_preview = None
        self.last_preview_values = self.values()
        self.redraw()

    def destroy(self):
        if self.zoom_job is not None:
            self.win.after_cancel(self.zoom_job)
            self.zoom_job = None
        self.pending_zoom = None
        super().destroy()
