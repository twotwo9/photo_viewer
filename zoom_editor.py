import math
import csv
import queue
import time
from collections import deque
from tkinter import ttk, filedialog
from preview_pipeline import PreviewWorker
from PIL import Image, ImageTk
from adjust_editor import AdjustEditor
from photo_adjust import adjust_photo


class ZoomEditor(AdjustEditor):
    def __init__(self, *args, **kwargs):
        self.preview_worker = PreviewWorker()
        self.preview_poll_job = None
        self.preview_settle_job = None
        self.preview_request_key = None
        self.last_adjust_input = 0.
        self.performance_rows = deque(maxlen=500)
        self.view_zoom = 1.
        self.pan = (0., 0.)
        self.scrub = None
        self.pan_start = None
        self.last_size = None
        self.zoom_job = None
        self.pending_zoom = None
        self.pan_job = None
        self.pending_pan = None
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
        self.info.configure(wraplength=0, width=0)
        self.preview_poll_job = self.win.after(15, self.poll_render)
        self.redraw()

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
        self.flush_zoom()
        self.flush_pan()
        self.cv.focus_set()
        self.pan_start = (event.x, event.y, self.pan)
        return 'break'

    def pan_move(self, event):
        if self.pan_start:
            x, y, (px, py) = self.pan_start
            self.pending_pan = (px+event.x-x, py+event.y-y)
            if self.pan_job is None:
                self.pan_job = self.win.after(16, self.flush_pan)
        return 'break'

    def pan_release(self, event):
        if self.pan_start:
            self.pan_move(event)
            self.flush_pan()
        self.pan_start = None
        return 'break'

    def flush_pan(self):
        if self.pan_job is not None:
            self.win.after_cancel(self.pan_job)
            self.pan_job = None
        if self.pending_pan is not None and self.alive():
            self.pan, self.pending_pan = self.pending_pan, None
            self.redraw()

    def redraw(self):
        self.redraw_job = None
        if not self.alive() or getattr(self, "suspended", False): return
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
        values = self.values()
        coarse = self.pending() and time.perf_counter()-self.last_adjust_input < .18
        key = (id(self.im), tuple(sorted(values.items())), cw, ch, scale, x, y, coarse)
        if key == self.preview_request_key:
            self.cv.delete('sel')
            if self.sel: self.draw_sel()
            return
        reason = getattr(self, '_preview_reason', 'view_or_source')
        self._preview_reason = 'view_or_source'
        self.preview_request_key = key
        self.preview_worker.submit((self.im, values, (cw, ch), (scale, x, y), coarse,
            {'input_at': self.last_adjust_input if reason in ('adjustment', 'settled_adjustment') and self.last_adjust_input > 0 else None,
             'trigger': reason, 'view_zoom': self.view_zoom}))
        self.update_buttons()

    def build_adjustments(self, body):
        super().build_adjustments(body)
        ttk.Button(body, text='성능 측정 저장', command=self.export_performance).pack(fill='x', pady=(0, 4))

    def schedule_adjust(self):
        if not self.preview_ready or self.suspend_adjust or getattr(self, 'closed', False): return
        self.last_adjust_input = time.perf_counter()
        self._preview_reason = 'adjustment'
        self.preview_worker.invalidate()
        self.preview_request_key = None
        if self.preview_settle_job is not None:
            self.win.after_cancel(self.preview_settle_job)
        self.preview_settle_job = self.win.after(220, self.settle_render)
        super().schedule_adjust()

    def settle_render(self):
        self.preview_settle_job = None
        if not self.closed:
            self._preview_reason = 'settled_adjustment'
            self.redraw()

    def clear_adjust(self):
        self.preview_worker.invalidate()
        self.preview_request_key = None
        return super().clear_adjust()

    def poll_render(self):
        self.preview_poll_job = None
        if self.closed: return
        try:
            while True:
                token, display, metrics, submitted, error = self.preview_worker.results.get_nowait()
                if token != self.preview_worker.generation:
                    self.preview_worker.mark_not_displayed(token, 'discarded_stale')
                    continue
                if getattr(self, 'suspended', False):
                    self.preview_worker.mark_not_displayed(token, 'hidden_editor')
                    self.preview_request_key = None
                    continue
                if error:
                    self.preview_request_key = None
                    self.status_note('보정 미리보기 오류: ' + error)
                    continue
                started = time.perf_counter()
                photo = ImageTk.PhotoImage(display)
                if getattr(self, '_view_item', None) is None:
                    self._view_item = self.cv.create_image(0, 0, anchor='nw', image=photo)
                else:
                    self.cv.itemconfigure(self._view_item, image=photo)
                self.photo = photo
                self.cv.delete('sel')
                if self.sel: self.draw_sel()
                self.update_buttons()
                finished = time.perf_counter()
                metrics['tk_update_ms'] = (finished-started)*1000
                metrics['request_to_tk_ms'] = (finished-submitted)*1000
                self.performance_rows.append(metrics)
                self.preview_worker.mark_displayed(token, metrics['tk_update_ms'], metrics['request_to_tk_ms'], finished)
                note = ' | 보정 미리보기' if self.pending() else ''
                self.info.config(text=f'{self.im.width} x {self.im.height} px | 확대율 {self.scale*100:.1f}%{note}')
        except queue.Empty:
            pass
        finally:
            if not self.closed: self.preview_poll_job = self.win.after(15, self.poll_render)

    def export_performance(self):
        rows = self.preview_worker.snapshot_metrics()
        if not rows:
            self.status_note('미리보기가 표시된 뒤 다시 시도해 주세요.')
            return
        path = filedialog.asksaveasfilename(parent=self.win, title='성능 측정 저장',
            initialfile='photo_viewer_preview_performance.csv', defaultextension='.csv',
            filetypes=[('CSV', '*.csv')])
        if not path: return
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as file:
                writer = csv.DictWriter(file, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            self.status_note('최신 요청·취소·대기·표시 기록(최대 500건)을 저장했습니다.')
        except Exception as error:
            self.status_note('성능 측정 저장 실패: ' + str(error))

    def preview_adjust(self):
        self.adjust_job = None
        if self.closed:
            return
        self.adjust_preview = None
        self.last_preview_values = self.values()
        self.redraw()

    def destroy(self):
        self.preview_worker.close()
        for name in ('preview_poll_job', 'preview_settle_job'):
            job = getattr(self, name, None)
            if job is not None:
                self.win.after_cancel(job)
                setattr(self, name, None)
        if self.pan_job is not None:
            self.win.after_cancel(self.pan_job)
            self.pan_job = None
        self.pending_pan = None
        if self.zoom_job is not None:
            self.win.after_cancel(self.zoom_job)
            self.zoom_job = None
        self.pending_zoom = None
        super().destroy()
