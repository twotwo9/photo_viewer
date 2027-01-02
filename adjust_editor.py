import os
import tkinter as tk
from tkinter import ttk, filedialog
from PIL import Image
from inline_editor import InlineEditor
from photo_adjust import DEFAULTS, adjust_photo
import image_edit as ie
from dialogs import messagebox
from photo_editor import copy_image_to_clipboard, MAX_UNDO_STEPS, MAX_UNDO_PIXELS


class AdjustEditor(InlineEditor):
    def __init__(self, *args, **kwargs):
        self.saved_adjust_values = dict(DEFAULTS)
        self.adjust_history_values = dict(DEFAULTS)
        self.adjust_gesture_active = False
        self.adjust_history_job = None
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
        ttk.Label(body, text='사진 보정 (실시간 반영)').pack(anchor='w', pady=(8, 4))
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
        ttk.Button(body, text='사진 보정 초기화', command=self.reset_adjust).pack(fill='x', pady=(6, 0))
        ttk.Label(body, text='슬라이더 값이 화면과 저장 결과에 반영됩니다.\n초기화하면 사진 보정만 해제하며,\n자르기·그리기·복구 작업은 유지합니다.', wraplength=220).pack(anchor='w', pady=4)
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
        self.finish_adjust_gesture()
        self.adjust_vars[key].set(DEFAULTS.get(key, 0))
        self.schedule_adjust()

    def values(self):
        return {k: v.get() for k, v in self.adjust_vars.items()}

    def pending(self):
        return any(abs(v) > .0001 for v in self.values().values())

    @property
    def dirty(self):
        return super().dirty or any(abs(value-self.saved_adjust_values.get(key, 0)) > .0001
                                    for key, value in self.values().items())

    def schedule_adjust(self):
        if not self.preview_ready or self.suspend_adjust or getattr(self, 'closed', False):
            return
        self.record_adjust_change()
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

    def current_edit_state(self):
        return self.im, dict(self.values())

    def trim_edit_history(self):
        if len(self.undo) > MAX_UNDO_STEPS:
            self.undo = self.undo[-MAX_UNDO_STEPS:]
        seen = {id(self.im)}
        pixels = self.im.width*self.im.height
        keep = 0
        for image, values in reversed(self.undo):
            if id(image) not in seen:
                pixels += image.width*image.height
                seen.add(id(image))
            if pixels > MAX_UNDO_PIXELS and keep > 0: break
            keep += 1
        if keep and keep < len(self.undo): self.undo = self.undo[-keep:]

    def remember_edit(self, state=None):
        self.undo.append(state if state is not None else self.current_edit_state())
        self.redo.clear()
        self.trim_edit_history()

    def finish_adjust_gesture(self):
        if self.adjust_history_job is not None:
            self.win.after_cancel(self.adjust_history_job)
            self.adjust_history_job = None
        self.adjust_gesture_active = False

    def record_adjust_change(self):
        values = self.values()
        if values == self.adjust_history_values: return
        if not self.adjust_gesture_active:
            self.remember_edit((self.im, dict(self.adjust_history_values)))
            self.adjust_gesture_active = True
        self.adjust_history_values = dict(values)
        if self.adjust_history_job is not None: self.win.after_cancel(self.adjust_history_job)
        self.adjust_history_job = self.win.after(300, self.finish_adjust_gesture)

    def set_adjust_values(self, values):
        self.suspend_adjust = True
        try:
            for key, var in self.adjust_vars.items(): var.set(values.get(key, 0))
        finally:
            self.suspend_adjust = False
        self.adjust_history_values = dict(self.values())
        self.adjust_preview = None
        self.preview_base = None
        self.last_preview_values = None

    def clear_adjust(self):
        self.finish_adjust_gesture()
        if self.adjust_job is not None:
            self.win.after_cancel(self.adjust_job)
            self.adjust_job = None
        self.set_adjust_values(DEFAULTS)
        for label in self.adjust_labels.values(): label.config(text='0')

    def reset_adjust(self):
        if getattr(self.o, 'raw_edit_busy', False): return
        self.finish_adjust_gesture()
        if self.pending(): self.remember_edit()
        self.clear_adjust()
        self.redraw()

    def apply(self, image):
        if image is None: return
        self.finish_adjust_gesture()
        self.record_adjust_change()
        self.finish_adjust_gesture()
        self.remember_edit()
        self.im = image
        self.sel = None
        self.preview_base = None
        self.adjust_history_values = dict(self.values())
        self.redraw()

    def on_press(self, event):
        self.finish_adjust_gesture()
        return super().on_press(event)

    def restore_edit_state(self, state):
        self.im, values = state
        self.set_adjust_values(values)
        self.sel = None
        self.redraw()

    def do_undo(self):
        self.finish_adjust_gesture()
        if not self.undo: return
        self.redo.append(self.current_edit_state())
        self.restore_edit_state(self.undo.pop())

    def do_redo(self):
        self.finish_adjust_gesture()
        if not self.redo: return
        self.undo.append(self.current_edit_state())
        state = self.redo.pop()
        self.restore_edit_state(state)
        self.trim_edit_history()

    def reset_all(self):
        if self.im is self.orig and not self.pending(): return
        if not messagebox.askyesno('원래대로', '처음 캡처한 상태로 되돌릴까요?\n(실행 취소로 다시 돌아올 수 있습니다.)', parent=self.win): return
        self.finish_adjust_gesture()
        self.remember_edit()
        self.im = self.orig
        self.clear_adjust()
        self.sel = None
        self.redraw()

    def rendered_full_image(self):
        return adjust_photo(self.im, self.values()) if self.pending() else self.im

    def save(self, ask):
        path = self.saved_path
        if ask or not path:
            path = self.saved_path or self.default_path
            if ask:
                chosen = filedialog.asksaveasfilename(parent=self.win, title='캡처 저장',
                    initialdir=os.path.dirname(path), initialfile=os.path.basename(path),
                    defaultextension='.png', filetypes=[('PNG','*.png'),('JPEG','*.jpg;*.jpeg'),
                                                      ('WEBP','*.webp'),('BMP','*.bmp')])
                if not chosen: return False
                path = ie.normalize_ext(chosen)
            elif os.path.exists(path):
                root, extension = os.path.splitext(path)
                path = ie.unique_path(os.path.dirname(path),os.path.basename(root),extension)
        try:
            result = self.rendered_full_image()
            ie.save_image(result,path)
        except Exception as error:
            messagebox.showerror('저장 실패', f"저장하지 못했습니다.\n{error}\n\n'다른 이름으로 저장'으로 다른 위치를 골라 보세요.", parent=self.win)
            return False
        self.finish_adjust_gesture()
        self.saved_path = path
        self.saved_im = self.im
        self.saved_adjust_values = dict(self.values())
        self.update_buttons()
        self.o.on_capture_saved(path)
        return True

    def copy_clip(self):
        try:
            ok = copy_image_to_clipboard(self.rendered_full_image(),int(self.win.winfo_id()))
        except Exception:
            ok = False
        if ok:
            self.status_note('클립보드에 복사했습니다. 다른 프로그램에서 붙여넣기(Ctrl+V) 하세요.')
        else:
            messagebox.showinfo('클립보드로 복사', '클립보드로 복사하지 못했습니다.\n저장한 뒤 파일을 사용해 주세요.', parent=self.win)

    def replace_source(self, *args, **kwargs):
        super().replace_source(*args, **kwargs)
        self.saved_adjust_values = dict(DEFAULTS)
        self.adjust_history_values = dict(self.values())
        self.update_buttons()

    def destroy(self):
        self.finish_adjust_gesture()
        if self.preview_watch_job is not None:
            self.win.after_cancel(self.preview_watch_job)
            self.preview_watch_job = None
        if self.adjust_job:
            self.win.after_cancel(self.adjust_job)
        return super().destroy()
