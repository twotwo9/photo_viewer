import sys
import time
import tkinter as tk

from theme import THEMES


class FullscreenMixin:
    def toggle_fullscreen(self):
        if self.fullscreen:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self):
        if self.fullscreen or (self.img is None and not self.video_mode):
            return
        self.collect_ui_state()
        self.ui_ready = False
        self.fullscreen = True
        self.set_alpha(0.0)
        try:
            self.top_line.pack_forget()
            self.pw.forget(self.pane_left)
            self.pw.forget(self.pane_mid)
            self.bottom_bar.pack_propagate(False)
            self.bottom_bar.configure(height=1)
            self.set_fullscreen_window(True)
        except tk.TclError:
            pass
        self.root.focus_set()
        self.fs_last_pos = None
        self.fs_last_move = time.monotonic()
        self.fs_poll()
        self.root.after(150, self.render)
        self.root.after(200, lambda: self.apply_title_colors(True))
        self.root.after(280, lambda: self.set_alpha(1.0))

    def exit_fullscreen(self):
        if not self.fullscreen:
            return
        self.fullscreen = False
        if self.fs_job:
            self.root.after_cancel(self.fs_job)
            self.fs_job = None
        self.set_alpha(0.0)
        steps = (
            lambda: self.set_fullscreen_window(False),
            lambda: self.bottom_bar.pack_propagate(True),
            lambda: self.bottom_bar.configure(height=0),
            lambda: self.top_line.pack(side="top", fill="x", before=self.pw),
            lambda: self.pw.insert(0, self.pane_left, weight=0),
            lambda: self.pw.insert(1, self.pane_mid, weight=0),
            lambda: self.video_ctrl.winfo_manager() == ""
            and self.video_ctrl.pack(fill="x"),
            lambda: self.canvas.focus_set(),
        )
        for step in steps:
            try:
                step()
            except Exception:
                pass
        self.root.after(200, self.finish_exit_fullscreen)
        self.root.after(700, lambda: self.set_alpha(1.0))
        self.root.after(1500, lambda: self.set_alpha(1.0))

    def finish_exit_fullscreen(self):
        self.init_sashes()
        self.render()
        self.apply_title_colors(True)
        self.root.after(250, lambda: (self.apply_title_colors(True), self.set_alpha(1.0)))

    def set_alpha(self, v):
        try:
            cover = getattr(self, "cover", None)
            if cover is None:
                cover = tk.Frame(self.root, bd=0, highlightthickness=0)
                self.cover = cover
            scr = getattr(self, "screen_cover", None)
            if v < 1.0:
                bg = THEMES[self.settings["theme"]]["bg"]
                cover.configure(bg=bg)
                cover.place(x=0, y=0, relwidth=1, relheight=1)
                cover.lift()
                if scr is None:
                    scr = tk.Toplevel(self.root)
                    scr.overrideredirect(True)
                    scr.configure(bg=bg)
                    r = self.root
                    scr.geometry(f"{r.winfo_vrootwidth()}x{r.winfo_vrootheight()}"
                                 f"{r.winfo_vrootx():+d}{r.winfo_vrooty():+d}")
                    try:
                        scr.attributes("-topmost", True)
                    except tk.TclError:
                        pass
                    self.screen_cover = scr
                    scr.update()
            else:
                cover.place_forget()
                if scr is not None:
                    self.screen_cover = None
                    scr.destroy()
        except tk.TclError:
            pass

    def dwm_animation(self, disable):
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            wid = self.root.winfo_id()
            hwnd = ctypes.windll.user32.GetParent(wid) or wid
            v = ctypes.c_int(1 if disable else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def set_fullscreen_window(self, on):
        if not on:
            self.dwm_animation(True)
            self.root.after(1200, lambda: self.dwm_animation(False))
        if on:
            self.fs_was_max = self.is_maximized()
        self.root.attributes("-fullscreen", on)
        if not on and getattr(self, "fs_was_max", False):
            self.apply_maximized()

    def fs_poll(self):
        self.fs_job = None
        if not self.fullscreen:
            return
        try:
            pos = self.root.winfo_pointerxy()
            now = time.monotonic()
            if pos != self.fs_last_pos:
                self.fs_last_pos = pos
                self.fs_last_move = now
                self.fs_show_ctrl(True)
            elif now - self.fs_last_move > 2.5:
                self.fs_show_ctrl(False)
        except tk.TclError:
            pass
        self.fs_job = self.root.after(200, self.fs_poll)

    def fs_show_ctrl(self, show):
        if not self.video_mode:
            return
        shown = self.video_ctrl.winfo_manager() != ""
        if show and not shown:
            self.video_ctrl.pack(fill="x")
        elif not show and shown and not self.seeking:
            self.video_ctrl.pack_forget()
