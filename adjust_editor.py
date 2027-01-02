import tkinter as tk
from tkinter import ttk
from PIL import Image
from inline_editor import InlineEditor
from photo_adjust import DEFAULTS, adjust_photo


class AdjustEditor(InlineEditor):
    def __init__(self, *args, **kwargs):
        self.adjust_job = None
        self.suspend_adjust = False
        self.adjust_vars = {}
        self.adjust_labels = {}
        self.adjust_preview = None
        self.in_adjust = False
        self.preview_base = None
        self.preview_ready = False
        self.preview_watch_job = None
        self.last_preview_values = None
        super().__init__(*args, **kwargs)
        self.preview_ready = True
        self.preview_watch_job = self.win.after(0, self.watch_preview)

    def build_adjustments(self, body):
        ttk.Label(body, text='사진 보정 (실시간 미리보기)').pack(anchor='w', pady=(8, 4))
        bw = tk.DoubleVar(master=self.win, value=0)
        self.adjust_vars['bw'] = bw
        ttk.Checkbutton(body, text='흑백', variable=bw).pack(anchor='w')
        bw.trace_add('write', lambda *_args: self.schedule_adjust())
        specs = [('temperature', '온도', -100, 100), ('exposure', '노출 (EV)', -4, 4),
                 ('contrast', '대비', -100, 100), ('highlights', '밝은 영역', -100, 100),
                 ('shadows', '어두운 영역', -100, 100), ('vibrance', '활기', -100, 100),
                 ('sharpness', '선명 효과', 0, 100), ('noise', '노이즈 감소', 0, 100)]
        group = body
        for key, label, lo, hi in specs:
            body = group
            var = tk.DoubleVar(master=self.win, value=0)
            self.adjust_vars[key] = var
            row = ttk.Frame(body); row.pack(fill='x', pady=(4, 0))
            ttk.Label(row, text=label).pack(side='left')
            value = ttk.Label(row, text='0', width=7, anchor='e'); value.pack(side='right')
            self.adjust_labels[key] = value
            def change(*_args, v=var, lab=value, k=key):
                lab.config(text=f'{v.get():.2f}' if k == 'exposure' else f'{v.get():.0f}')
                self.schedule_adjust()
            var.trace_add('write', change)
            slider_row = ttk.Frame(body)
            slider_row.pack(fill='x', pady=(0, 3))
            ttk.Button(slider_row, text='초기화', width=0, style='PaletteCompact.TButton', takefocus=False,
                       command=lambda k=key: self.reset_one_adjust(k)).pack(side='right', padx=(3, 0))
            step = 0.05 if key == 'exposure' else 1
            ttk.Button(slider_row, text='−', width=2, style='PaletteStep.TButton', takefocus=False,
                       command=lambda k=key, n=step, low=lo, high=hi:
                           self.step_adjust(k, -n, low, high)).pack(side='left')
            ttk.Button(slider_row, text='+', width=2, style='PaletteStep.TButton', takefocus=False,
                       command=lambda k=key, n=step, low=lo, high=hi:
                           self.step_adjust(k, n, low, high)).pack(side='right', padx=(2, 0))
            ttk.Scale(slider_row, from_=lo, to=hi, variable=var,
                      command=lambda _value: self.schedule_adjust()).pack(side='left', fill='x', expand=True)
        body = group
        ttk.Button(body, text='보정 적용', command=self.commit_adjust).pack(fill='x', pady=(6, 0))
        ttk.Label(body, text='슬라이더를 움직이면 미리보기가 바뀝니다.\n보정 적용은 전체 크기 확정입니다.\n저장·복사 때는 자동 적용됩니다.', wraplength=220).pack(anchor='w', pady=4)
        ttk.Separator(body).pack(fill='x', pady=8)

    def step_adjust(self, key, amount, low, high):
        var = self.adjust_vars.get(key)
        if var is None:
            return
        value = round(max(low, min(high, var.get() + amount)), 2)
        var.set(value)
        self.schedule_adjust()

    def reset_one_adjust(self, key):
        if key not in self.adjust_vars:
            return
        self.adjust_vars[key].set(DEFAULTS.get(key, 0))
        self.schedule_adjust()

    def values(self):
        return {k: v.get() for k, v in self.adjust_vars.items()}

    def pending(self):
        return any(abs(v) > .0001 for v in self.values().values())

    @property
    def dirty(self):
        return self.pending() or super().dirty

    def schedule_adjust(self):
        if not self.preview_ready or self.suspend_adjust or getattr(self, 'closed', False):
            return
        if self.adjust_job is None:
            self.adjust_job = self.win.after(33, self.preview_adjust)

    def preview_adjust(self):
        self.adjust_job = None
        if self.closed: return
        if self.preview_base is None:
            self.preview_base = self.im.copy()
            self.preview_base.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        values = self.values()
        self.adjust_preview = adjust_photo(self.preview_base, values) if self.pending() else None
        self.last_preview_values = values
        self.redraw()

    def watch_preview(self):
        self.preview_watch_job = None
        if self.closed:
            return
        try:
            if self.values() != self.last_preview_values and self.adjust_job is None:
                self.preview_adjust()
        except Exception as error:
            self.status_note(f'보정 미리보기 오류: {error}')
        finally:
            if not self.closed:
                self.preview_watch_job = self.win.after(50, self.watch_preview)

    def redraw(self):
        if self.adjust_preview is None:
            return super().redraw()
        original = self.im
        self.im = self.adjust_preview
        try:
            super().redraw()
        finally:
            self.im = original
        self.info.config(text=f'{original.width} x {original.height} px | 보정 미리보기 (축소 표시)')

    def clear_adjust(self):
        if self.adjust_job:
            self.win.after_cancel(self.adjust_job)
            self.adjust_job = None
        self.suspend_adjust = True
        try:
            for var in self.adjust_vars.values(): var.set(0)
        finally:
            self.suspend_adjust = False
        for label in self.adjust_labels.values(): label.config(text="0")
        self.adjust_preview = None
        self.preview_base = None

    def commit_adjust(self):
        if not self.pending(): return
        result = adjust_photo(self.im, self.values())
        self.clear_adjust()
        self.in_adjust = True
        try: super().apply(result)
        finally: self.in_adjust = False

    def reset_adjust(self):
        self.clear_adjust()
        self.redraw()

    def apply(self, image):
        if self.pending() and not self.in_adjust:
            self.status_note('먼저 보정 적용 또는 슬라이더 초기화를 누른 뒤 다른 도구를 사용하세요.')
            return
        self.preview_base = None
        return super().apply(image)

    def on_press(self, event):
        if self.pending():
            self.status_note('먼저 보정 적용을 누른 뒤 자르기·그리기 도구를 사용하세요.')
            return
        return super().on_press(event)

    def do_undo(self):
        if self.pending(): return self.reset_adjust()
        self.preview_base = None
        return super().do_undo()

    def do_redo(self):
        if self.pending(): return
        self.preview_base = None
        return super().do_redo()

    def reset_all(self):
        if self.pending(): self.reset_adjust()
        return super().reset_all()

    def save(self, ask):
        self.commit_adjust()
        return super().save(ask)

    def copy_clip(self):
        self.commit_adjust()
        return super().copy_clip()

    def destroy(self):
        if self.preview_watch_job is not None:
            self.win.after_cancel(self.preview_watch_job)
            self.preview_watch_job = None
        if self.adjust_job:
            self.win.after_cancel(self.adjust_job)
        return super().destroy()
