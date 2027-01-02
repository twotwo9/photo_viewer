import io
import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser

from PIL import Image, ImageTk

import image_edit as ie
from theme import THEMES
from dialogs import messagebox, askstring, centered_geometry
from app_icon import icon_for

COLORS = ["#ff0000", "#ff8800", "#ffdd00", "#00c800", "#0080ff", "#ffffff", "#000000"]
TOOLS = [("crop", "자르기"), ("pen", "펜"), ("rect", "사각형"), ("oval", "타원"),
         ("arrow", "화살표"), ("text", "글자"), ("mosaic", "모자이크")]
MAX_UNDO_PIXELS = 160_000_000
MAX_UNDO_STEPS = 30
MAX_VIEW_SCALE = 4.0


def copy_image_to_clipboard(im, hwnd):
    """이미지를 클립보드(비트맵)로 복사. 윈도우에서만 동작"""
    if not sys.platform.startswith("win"):
        return False
    import ctypes
    from ctypes import wintypes
    buf = io.BytesIO()
    ie.to_rgb(im).save(buf, "BMP")
    data = buf.getvalue()[14:]
    k32 = ctypes.WinDLL("kernel32")
    u32 = ctypes.WinDLL("user32")
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k32.GlobalFree.argtypes = [ctypes.c_void_p]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    u32.SetClipboardData.restype = ctypes.c_void_p
    h = k32.GlobalAlloc(0x0002, len(data))
    if not h:
        return False
    p = k32.GlobalLock(h)
    if not p:
        k32.GlobalFree(h)
        return False
    ctypes.memmove(p, data, len(data))
    k32.GlobalUnlock(h)
    if not u32.OpenClipboard(hwnd):
        k32.GlobalFree(h)
        return False
    try:
        u32.EmptyClipboard()
        if not u32.SetClipboardData(8, h):
            k32.GlobalFree(h)
            return False
    finally:
        u32.CloseClipboard()
    return True


class EditorWindow:
    def __init__(self, owner, im, default_path, caption):
        self.o = owner
        self.t = THEMES[owner.settings["theme"]]
        self.im = ie.to_rgb(im)
        self.saved_im = self.im
        self.orig = self.im
        self.undo, self.redo = [], []
        self.default_path = default_path
        self.saved_path = None
        self.caption = caption
        self.color = "#ff0000"
        self.sel = None
        self.start = None
        self.pts = []
        self.scale = 1.0
        self.off = (0, 0)
        self.photo = None
        self.redraw_job = None
        self.last_disp = None

        t = self.t
        win = self.win = tk.Toplevel(owner.root)
        win.withdraw()
        icon_for(win)
        win.configure(bg=t["bg"])
        win.minsize(860, 560)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(centered_geometry(min(1240, sw - 80), min(820, sh - 120)))

        self.tool = tk.StringVar(master=win, value="pen")
        w0, h0 = self.im.size
        self.width_var = tk.StringVar(master=win, value=str(max(2, round(max(w0, h0) / 250))))
        self.text_var = tk.StringVar(master=win, value=str(max(16, round(h0 / 22))))
        self.block_var = tk.StringVar(master=win, value=str(max(8, round(max(w0, h0) / 80))))

        bar1 = ttk.Frame(win)
        bar1.pack(side="top", fill="x", padx=8, pady=(8, 2))
        for key, label in TOOLS:
            ttk.Radiobutton(bar1, text=label, value=key, variable=self.tool, style="Toolbutton",
                            takefocus=False, command=self.on_tool).pack(side="left", padx=1)
        ttk.Separator(bar1, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(bar1, text="색").pack(side="left")
        for c in COLORS:
            tk.Button(bar1, bg=c, activebackground=c, width=2, relief="solid", borderwidth=1,
                      takefocus=False, command=lambda cc=c: self.set_color(cc)).pack(side="left", padx=1)
        ttk.Button(bar1, text="색 선택", takefocus=False, command=self.pick_color).pack(side="left", padx=(4, 0))
        self.color_box = tk.Label(bar1, width=3, bg=self.color, relief="solid", borderwidth=1)
        self.color_box.pack(side="left", padx=6)

        bar2 = ttk.Frame(win)
        bar2.pack(side="top", fill="x", padx=8, pady=(2, 6))
        self.btn_undo = ttk.Button(bar2, text="실행 취소", takefocus=False, command=self.do_undo)
        self.btn_undo.pack(side="left", padx=1)
        self.btn_redo = ttk.Button(bar2, text="다시 실행", takefocus=False, command=self.do_redo)
        self.btn_redo.pack(side="left", padx=1)
        ttk.Separator(bar2, orient="vertical").pack(side="left", fill="y", padx=8)
        for text, fn in (("\u27f2 왼쪽 회전", lambda: self.apply(ie.rotate(self.im, False))),
                         ("\u27f3 오른쪽 회전", lambda: self.apply(ie.rotate(self.im, True))),
                         ("좌우 뒤집기", lambda: self.apply(ie.flip_h(self.im))),
                         ("상하 뒤집기", lambda: self.apply(ie.flip_v(self.im)))):
            ttk.Button(bar2, text=text, takefocus=False, command=fn).pack(side="left", padx=1)
        ttk.Separator(bar2, orient="vertical").pack(side="left", fill="y", padx=8)
        for text, b, c in (("밝게", 1.1, 1.0), ("어둡게", 0.9, 1.0), ("대비 +", 1.0, 1.15), ("대비 -", 1.0, 0.87)):
            ttk.Button(bar2, text=text, takefocus=False,
                       command=lambda bb=b, cc=c: self.apply(ie.adjust(self.im, bb, cc))).pack(side="left", padx=1)

        bar3 = ttk.Frame(win)
        bar3.pack(side="top", fill="x", padx=8, pady=(0, 6))
        for text, var, lo, hi in (("굵기", self.width_var, 1, 200), ("글자 크기", self.text_var, 8, 600),
                                  ("모자이크 크기", self.block_var, 3, 300)):
            ttk.Label(bar3, text=text).pack(side="left", padx=(0, 2))
            ttk.Spinbox(bar3, from_=lo, to=hi, width=4, textvariable=var).pack(side="left", padx=(0, 10))
        ttk.Separator(bar3, orient="vertical").pack(side="left", fill="y", padx=4)
        self.btn_crop = ttk.Button(bar3, text="자르기 적용 (Enter)", takefocus=False,
                                   command=self.apply_crop, state="disabled")
        self.btn_crop.pack(side="left", padx=1)
        ttk.Button(bar3, text="원래대로", takefocus=False, command=self.reset_all).pack(side="left", padx=1)

        bottom = ttk.Frame(win)
        bottom.pack(side="bottom", fill="x", padx=8, pady=(4, 8))
        ttk.Button(bottom, text="닫기", takefocus=False, command=self.close).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="클립보드로 복사 (Ctrl+C)", takefocus=False,
                   command=self.copy_clip).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="다른 이름으로 저장", takefocus=False,
                   command=lambda: self.save(True)).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="저장 (Ctrl+S)", takefocus=False,
                   command=lambda: self.save(False)).pack(side="right", padx=(6, 0))
        self.info = ttk.Label(bottom, text="", anchor="w")
        self.info.pack(side="left", fill="x", expand=True)

        self.cv = tk.Canvas(win, bg="#2b2b2b" if t["bg"] < "#808080" else "#c8c8c8",
                            highlightthickness=0, cursor="crosshair")
        self.cv.pack(side="top", fill="both", expand=True, padx=8)
        self.cv.bind("<Configure>", lambda e: self.schedule_redraw())
        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_motion)
        self.cv.bind("<ButtonRelease-1>", self.on_release)

        win.bind("<Control-z>", lambda e: self.do_undo())
        win.bind("<Control-y>", lambda e: self.do_redo())
        win.bind("<Control-s>", lambda e: self.save(False))
        win.bind("<Control-S>", lambda e: self.save(True))
        win.bind("<Control-c>", self.on_ctrl_c)
        win.bind("<Return>", lambda e: self.apply_crop() if self.sel else None)
        win.bind("<Escape>", self.on_escape)
        win.protocol("WM_DELETE_WINDOW", self.close)

        self.update_buttons()
        owner.show_window_smooth(win)
        try:
            win.attributes("-topmost", True)
            win.after(400, lambda: win.attributes("-topmost", False))
        except tk.TclError:
            pass
        win.after(60, self.redraw)
        self.set_title()

    # ----- 상태 -----
    @property
    def dirty(self):
        return self.im is not self.saved_im

    def alive(self):
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def set_title(self):
        mark = " *" if self.dirty else ""
        self.win.title(f"캡처 편집 - {self.caption}{mark}")

    def update_buttons(self):
        self.btn_undo.config(state="normal" if self.undo else "disabled")
        self.btn_redo.config(state="normal" if self.redo else "disabled")
        self.btn_crop.config(state="normal" if self.sel else "disabled")
        w, h = self.im.size
        where = f"  |  저장됨: {self.saved_path}" if self.saved_path and not self.dirty else ""
        self.info.config(text=f"{w} x {h} px  |  화면 {round(self.scale * 100)}%{where}")
        self.set_title()

    def num(self, var, default, lo, hi):
        try:
            return max(lo, min(hi, int(float(var.get()))))
        except Exception:
            return default

    # ----- 편집 기록 -----
    def apply(self, new_im):
        if new_im is None:
            return
        self.undo.append(self.im)
        self.redo.clear()
        total = new_im.size[0] * new_im.size[1]
        i = len(self.undo) - 1
        used = total
        keep = 0
        while i >= 0 and keep < MAX_UNDO_STEPS:
            used += self.undo[i].size[0] * self.undo[i].size[1]
            if used > MAX_UNDO_PIXELS and keep > 0:
                break
            keep += 1
            i -= 1
        if keep < len(self.undo):
            self.undo = self.undo[len(self.undo) - keep:]
        self.im = new_im
        self.sel = None
        self.redraw()

    def do_undo(self):
        if self.undo:
            self.redo.append(self.im)
            self.im = self.undo.pop()
            self.sel = None
            self.redraw()

    def do_redo(self):
        if self.redo:
            self.undo.append(self.im)
            self.im = self.redo.pop()
            self.sel = None
            self.redraw()

    def reset_all(self):
        if self.im is self.orig:
            return
        if messagebox.askyesno("원래대로", "처음 캡처한 상태로 되돌릴까요?\n(실행 취소로 다시 돌아올 수 있습니다.)",
                               parent=self.win):
            self.apply(self.orig)

    # ----- 도구 -----
    def on_tool(self):
        self.sel = None
        self.cv.delete("ov")
        self.cv.delete("sel")
        self.update_buttons()
        self.cv.config(cursor="xterm" if self.tool.get() == "text" else "crosshair")

    def set_color(self, c):
        self.color = c
        self.color_box.config(bg=c)

    def pick_color(self):
        res = colorchooser.askcolor(color=self.color, parent=self.win)
        if res and res[1]:
            self.set_color(res[1])

    def rgb(self):
        c = self.color.lstrip("#")
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))

    # ----- 화면 -----
    def schedule_redraw(self):
        if self.redraw_job is None:
            self.redraw_job = self.win.after(40, self.redraw)

    def redraw(self):
        self.redraw_job = None
        if not self.alive():
            return
        cw, ch = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        iw, ih = self.im.size
        s = max(0.02, min((cw - 16) / iw, (ch - 16) / ih, MAX_VIEW_SCALE))
        dw, dh = max(1, int(iw * s)), max(1, int(ih * s))
        self.scale = s
        self.off = ((cw - dw) // 2, (ch - dh) // 2)
        if s >= 1:
            method = Image.NEAREST
        elif iw * ih > 8_000_000:
            method = Image.BILINEAR
        else:
            method = Image.LANCZOS
        disp = self.im.resize((dw, dh), method)
        self.photo = ImageTk.PhotoImage(disp)
        self.cv.delete("all")
        self.cv.create_image(self.off[0], self.off[1], anchor="nw", image=self.photo, tags="img")
        if self.sel:
            self.draw_sel()
        self.update_buttons()

    def to_img(self, e):
        s = self.scale
        x = (e.x - self.off[0]) / s
        y = (e.y - self.off[1]) / s
        w, h = self.im.size
        return (max(0.0, min(float(w), x)), max(0.0, min(float(h), y)))

    def to_view(self, p):
        return (self.off[0] + p[0] * self.scale, self.off[1] + p[1] * self.scale)

    def draw_sel(self):
        self.cv.delete("sel")
        x0, y0, x1, y1 = self.sel
        a, b = self.to_view((x0, y0)), self.to_view((x1, y1))
        self.cv.create_rectangle(a[0], a[1], b[0], b[1], outline="#ffffff", width=2, tags="sel")
        self.cv.create_rectangle(a[0], a[1], b[0], b[1], outline="#000000", dash=(5, 5), width=1, tags="sel")

    # ----- 마우스 -----
    def on_press(self, e):
        tool = self.tool.get()
        p = self.to_img(e)
        self.start = p
        self.pts = [p]
        self.cv.delete("ov")
        if tool == "crop":
            self.sel = None
            self.cv.delete("sel")
            self.btn_crop.config(state="disabled")
        elif tool == "text":
            self.start = None
            txt = askstring("글자 넣기", "이미지에 넣을 글자를 입력하세요.", parent=self.win)
            if txt:
                size = self.num(self.text_var, 24, 8, 600)
                self.apply(ie.draw_text(self.im, p, txt, self.rgb(), size))

    def on_motion(self, e):
        if self.start is None:
            return
        tool = self.tool.get()
        p = self.to_img(e)
        sv, cv_ = self.to_view(self.start), self.to_view(p)
        wpx = max(1, round(self.num(self.width_var, 4, 1, 200) * self.scale))
        if tool == "pen":
            last = self.to_view(self.pts[-1])
            self.cv.create_line(last[0], last[1], cv_[0], cv_[1], fill=self.color, width=wpx,
                                capstyle="round", tags="ov")
            self.pts.append(p)
            return
        self.cv.delete("ov")
        if tool in ("crop", "mosaic"):
            self.cv.create_rectangle(sv[0], sv[1], cv_[0], cv_[1], outline="#ffffff", width=2, tags="ov")
            self.cv.create_rectangle(sv[0], sv[1], cv_[0], cv_[1], outline="#000000", dash=(5, 5), tags="ov")
        elif tool == "rect":
            self.cv.create_rectangle(sv[0], sv[1], cv_[0], cv_[1], outline=self.color, width=wpx, tags="ov")
        elif tool == "oval":
            self.cv.create_oval(sv[0], sv[1], cv_[0], cv_[1], outline=self.color, width=wpx, tags="ov")
        elif tool == "arrow":
            self.cv.create_line(sv[0], sv[1], cv_[0], cv_[1], fill=self.color, width=wpx,
                                arrow="last", arrowshape=(wpx * 3 + 8, wpx * 3 + 8, wpx * 1.5 + 4), tags="ov")

    def on_release(self, e):
        if self.start is None:
            return
        tool = self.tool.get()
        p0, p1 = self.start, self.to_img(e)
        self.start = None
        self.cv.delete("ov")
        moved = abs(p1[0] - p0[0]) + abs(p1[1] - p0[1])
        width = self.num(self.width_var, 4, 1, 200)
        if tool == "pen":
            pts = self.pts + [p1] if p1 != self.pts[-1] else self.pts
            self.apply(ie.draw_pen(self.im, pts, self.rgb(), width))
        elif tool == "crop":
            if moved > 6 / self.scale:
                self.sel = (min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1]))
                self.draw_sel()
                self.btn_crop.config(state="normal")
        elif moved > 3 / self.scale:
            if tool == "rect":
                self.apply(ie.draw_rect(self.im, (*p0, *p1), self.rgb(), width))
            elif tool == "oval":
                self.apply(ie.draw_ellipse(self.im, (*p0, *p1), self.rgb(), width))
            elif tool == "arrow":
                self.apply(ie.draw_arrow(self.im, p0, p1, self.rgb(), width))
            elif tool == "mosaic":
                self.apply(ie.pixelate(self.im, (*p0, *p1), self.num(self.block_var, 12, 3, 300)))

    def apply_crop(self):
        if not self.sel:
            return
        out = ie.crop(self.im, self.sel)
        if out is None:
            self.status_note("선택 영역이 너무 작습니다.")
            return
        self.apply(out)

    def on_escape(self, _=None):
        if self.sel:
            self.sel = None
            self.cv.delete("sel")
            self.update_buttons()
        else:
            self.close()

    def status_note(self, text):
        self.info.config(text=text)

    # ----- 저장 / 복사 / 닫기 -----
    def save(self, ask):
        path = self.saved_path
        if ask or not path:
            path = self.saved_path or self.default_path
            if ask:
                p = filedialog.asksaveasfilename(
                    parent=self.win, title="캡처 저장", initialdir=os.path.dirname(path),
                    initialfile=os.path.basename(path), defaultextension=".png",
                    filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg;*.jpeg"),
                               ("WEBP", "*.webp"), ("BMP", "*.bmp")])
                if not p:
                    return False
                path = ie.normalize_ext(p)
            elif os.path.exists(path):
                root, ext = os.path.splitext(path)
                path = ie.unique_path(os.path.dirname(path), os.path.basename(root), ext)
        try:
            ie.save_image(self.im, path)
        except Exception as e:
            messagebox.showerror("저장 실패", f"저장하지 못했습니다.\n{e}\n\n'다른 이름으로 저장'으로 다른 위치를 골라 보세요.",
                                 parent=self.win)
            return False
        self.saved_path = path
        self.saved_im = self.im
        self.update_buttons()
        self.o.on_capture_saved(path)
        return True

    def copy_clip(self):
        ok = False
        try:
            ok = copy_image_to_clipboard(self.im, int(self.win.winfo_id()))
        except Exception:
            ok = False
        if ok:
            self.status_note("클립보드에 복사했습니다. 다른 프로그램에서 붙여넣기(Ctrl+V) 하세요.")
        else:
            messagebox.showinfo("클립보드로 복사", "클립보드로 복사하지 못했습니다.\n저장한 뒤 파일을 사용해 주세요.",
                                parent=self.win)

    def on_ctrl_c(self, e):
        if getattr(e.widget, "winfo_class", lambda: "")() in ("Canvas", "Toplevel"):
            self.copy_clip()

    def confirm_discard(self):
        if not self.dirty:
            return True
        return messagebox.askyesno("캡처 편집", "저장하지 않은 편집 내용이 있습니다.\n저장하지 않고 닫을까요?",
                                   icon="warning", default="no", parent=self.win)

    def close(self):
        if not self.confirm_discard():
            return
        self.destroy()

    def destroy(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        try:
            self.o.editors.remove(self)
        except ValueError:
            pass
        try:
            self.o.root.focus_set()
        except tk.TclError:
            pass
