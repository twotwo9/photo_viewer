import queue
import threading
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image
from dialogs import messagebox
from retouch_editor import RetouchEditor
from media_raw import rawpy, _thumb_to_image

MODES = ("RAW 기반 보정", "내장 표시 이미지 편집")


def fit_curve(rgb, reference):
    sample = Image.fromarray((rgb[::8, ::8] / 257).astype("uint8"))
    sample.thumbnail((512, 512))
    target = reference.copy().convert("RGB")
    target.thumbnail((512, 512))
    a = np.asarray(sample, dtype=np.float32) / 255
    b = np.asarray(target, dtype=np.float32) / 255
    weights = np.array([.2126, .7152, .0722])
    q = np.linspace(.02, .98, 49)
    x = np.r_[0., np.quantile(a @ weights, q), 1.]
    y = np.r_[0., np.quantile(b @ weights, q), 1.]
    x, indices = np.unique(x, return_index=True)
    return x, y[indices]


def tone_image(rgb, curve):
    out = np.empty(rgb.shape, dtype=np.uint8)
    for start in range(0, rgb.shape[0], 128):
        a = rgb[start:start+128].astype(np.float32) / 65535
        if curve is not None:
            lum = a @ np.array([.2126, .7152, .0722], dtype=np.float32)
            desired = np.interp(lum, *curve)
            a *= (desired / np.maximum(lum, 1.e-6))[..., None]
        out[start:start+128] = (np.clip(a, 0, 1)*255 + .5).astype(np.uint8)
    return Image.fromarray(out)


def load_mode_image(path, mode=MODES[0], exposure=0., temperature=0., curve=None, match=True):
    with rawpy.imread(path) as raw:
        if mode == MODES[1]:
            image = _thumb_to_image(raw.extract_thumb(), raw)
            note = "내장 표시 이미지 편집: RAW 센서 데이터는 사용하지 않습니다."
        else:
            params = dict(use_camera_wb=True, half_size=False, output_bps=16,
                          no_auto_bright=True, exp_shift=2.**float(exposure))
            if temperature:
                wb = np.asarray(raw.camera_whitebalance, dtype=float)
                if len(wb) != 4 or np.any(wb[:3] <= 0):
                    raise ValueError("카메라 화이트밸런스를 읽을 수 없어 온도 보정을 적용하지 못했습니다.")
                wb[0] *= 2.**(float(temperature)/100.)
                wb[2] *= 2.**(-float(temperature)/100.)
                if wb[3] <= 0: wb[3] = wb[1]
                params.update(use_camera_wb=False, user_wb=wb.tolist())
            rgb = raw.postprocess(**params)
            if match and curve is None:
                try:
                    reference = _thumb_to_image(raw.extract_thumb(), raw)
                    curve = fit_curve(rgb, reference)
                except Exception:
                    curve = None
            image = tone_image(rgb, curve if match else None)
            note = ("RAW 원본 전체 크기 / 16비트 현상 → 8비트 편집·저장. "
                    + ("내장 이미지 밝기·명암 근사 적용 (색감 일치 보장 안 됨)." if curve is not None and match
                       else "내장 이미지 자동 맞춤 미적용."))
    image.info["knode_raw_context"] = dict(path=path, mode=mode, exposure=float(exposure),
        temperature=float(temperature), curve=curve, match=bool(match), note=note)
    return image


class RawModeEditor(RetouchEditor):
    def __init__(self, owner, image, default_path, caption):
        self.raw_context = image.info.get("knode_raw_context")
        self.raw_loading = False
        super().__init__(owner, image, default_path, caption)
        panel = ttk.Frame(self.palette, padding=8)
        panel.pack(fill="x", before=self.palette_scroll)
        self.mode_panel = panel
        ttk.Label(panel, text="편집 방식").pack(anchor="w")
        self.mode_var = tk.StringVar(master=self.win)
        self.mode_box = ttk.Combobox(panel, textvariable=self.mode_var, values=MODES, state="readonly", width=24)
        self.mode_box.pack(fill="x", pady=(2, 4))
        self.mode_box.bind("<<ComboboxSelected>>", self.change_mode)
        self.raw_controls = ttk.Frame(panel)
        self.raw_exposure = tk.DoubleVar(master=self.win, value=0)
        self.raw_temperature = tk.DoubleVar(master=self.win, value=0)
        self.raw_match = tk.BooleanVar(master=self.win, value=True)
        for label, var, low, high, step in [("RAW 노출 EV", self.raw_exposure, -2, 3, .1),
                                            ("RAW 온도 (상대)", self.raw_temperature, -100, 100, 1)]:
            row = ttk.Frame(self.raw_controls); row.pack(fill="x")
            ttk.Label(row, text=label).pack(side="left")
            ttk.Spinbox(row, textvariable=var, from_=low, to=high, increment=step, width=7).pack(side="right")
        ttk.Checkbutton(self.raw_controls, text="내장 이미지 밝기·명암 자동 맞춤", variable=self.raw_match).pack(anchor="w")
        self.raw_apply = ttk.Button(self.raw_controls, text="RAW 설정으로 다시 현상", command=self.redevelop)
        self.raw_apply.pack(fill="x")
        self.mode_note = ttk.Label(panel, wraplength=220)
        def isolate(widget):
            tags = tuple(t for t in widget.bindtags() if t != str(self.win))
            widget.bindtags((self.wheel_tag, self.key_tag) + tags)
            for child in widget.winfo_children(): isolate(child)
        isolate(panel)
        self.sync_mode()

    def sync_mode(self):
        context = self.raw_context
        if not context:
            self.mode_panel.pack_forget()
            return
        self.mode_panel.pack(fill="x", before=self.palette_scroll)
        self.mode_var.set(context["mode"])
        self.raw_exposure.set(context["exposure"])
        self.raw_temperature.set(context["temperature"])
        self.raw_match.set(context["match"])
        self.mode_note.config(text=context["note"] + f"\n{self.im.width} × {self.im.height}px")
        self.raw_controls.pack_forget()
        if context["mode"] == MODES[0]:
            self.raw_controls.pack(fill="x")

    def replace_source(self, image, default_path, caption):
        super().replace_source(image, default_path, caption)
        self.raw_context = image.info.get("knode_raw_context")
        if hasattr(self, "mode_panel"): self.sync_mode()

    def change_mode(self, _event=None):
        self.reload_raw(self.mode_var.get(), 0., 0., True)

    def redevelop(self):
        try:
            ev, temp = self.raw_exposure.get(), self.raw_temperature.get()
            if not np.isfinite(ev) or not np.isfinite(temp) or not -2 <= ev <= 3 or not -100 <= temp <= 100:
                raise ValueError()
        except Exception:
            messagebox.showerror("RAW 설정", "노출은 -2~3, 온도는 -100~100 사이의 숫자를 입력하세요.", parent=self.win)
            return
        self.reload_raw(MODES[0], ev, temp, self.raw_match.get())

    def reload_raw(self, mode, ev, temp, match):
        context = self.raw_context
        if not context or self.raw_loading or self.o.raw_edit_busy:
            if context: self.mode_var.set(context["mode"])
            return
        if not self.confirm_discard():
            self.sync_mode()
            return
        self.raw_loading = self.o.raw_edit_busy = True
        self.mode_box.config(state="disabled")
        self.raw_apply.config(state="disabled")
        self.mode_note.config(text="RAW를 처리하는 중입니다. 기존 편집은 성공한 뒤 교체합니다.")
        result = queue.Queue()
        curve = context["curve"] if mode == context["mode"] else None
        def work():
            try: result.put((load_mode_image(context["path"], mode, ev, temp, curve, match), None))
            except Exception as error: result.put((None, str(error)))
        threading.Thread(target=work, daemon=True).start()
        def poll():
            try: image, error = result.get_nowait()
            except queue.Empty:
                self.win.after(80, poll)
                return
            self.raw_loading = self.o.raw_edit_busy = False
            if self.closed: return
            self.mode_box.config(state="readonly")
            self.raw_apply.config(state="normal")
            if error:
                self.sync_mode()
                messagebox.showerror("RAW 처리 실패", error + "\n기존 이미지와 모드를 유지합니다.", parent=self.win)
                return
            self.replace_source(image, self.default_path, self.caption)
            self.o.raw_edit_mode = mode
            self.update_buttons()
        self.win.after(80, poll)
