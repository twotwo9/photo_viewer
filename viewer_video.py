import os
import sys
import time

try:
    import vlc
    HAS_VLC = True
except Exception:
    vlc = None
    HAS_VLC = False

from media_video import fmt_ms
from hints import hint


class VideoMixin:
    def show_video_ui(self):
        if not self.video_mode:
            self.preview.pack_forget()
            self.video_frame.pack(fill="both", expand=True, before=self.bottom_bar)
            self.video_mode = True
            if sys.platform.startswith("win") and self.click_job is None:
                self.rdown = False
                self.click_job = self.root.after(40, self.poll_right_click)

    def show_image_ui(self):
        if self.video_mode:
            if self.click_job:
                self.root.after_cancel(self.click_job)
                self.click_job = None
            self.stop_video()
            self.video_frame.pack_forget()
            self.preview.pack(fill="both", expand=True, before=self.bottom_bar)
            self.video_mode = False

    def stop_video(self):
        if self.video_job:
            self.root.after_cancel(self.video_job)
            self.video_job = None
        if self.vlc_player:
            try:
                self.vlc_player.stop()
            except Exception:
                pass

    def play_video(self, path):
        self.img = None
        self.base_img = None
        self.cur = path
        if not HAS_VLC:
            self.status.config(text=hint("play_vlc"))
            return
        self.show_video_ui()
        self.root.update_idletasks()
        try:
            if self.vlc_instance is None:
                self.vlc_instance = vlc.Instance()
                self.vlc_player = self.vlc_instance.media_player_new()
            pl = self.vlc_player
            pl.stop()
            pl.set_media(self.vlc_instance.media_new(path))
            handle = self.video_screen.winfo_id()
            if sys.platform.startswith("win"):
                pl.set_hwnd(handle)
            elif sys.platform == "darwin":
                pl.set_nsobject(handle)
            else:
                pl.set_xwindow(handle)
            try:
                pl.video_set_mouse_input(False)
                pl.video_set_key_input(False)
            except Exception:
                pass
            pl.play()
            self.root.after(300, lambda: pl.audio_set_volume(int(self.video_vol.get())))
        except Exception as e:
            self.status.config(text=f"동영상 재생 실패: {e}")
            return
        self.btn_play.config(text="\u23f8")
        self.video_scale.set(0)
        self.status.config(text=f"동영상  {os.path.basename(path)}")
        self.show_meta(path)
        if self.video_job:
            self.root.after_cancel(self.video_job)
        self.video_job = self.root.after(250, self.video_tick)

    def video_tick(self):
        self.video_job = None
        if not self.video_mode or not self.vlc_player:
            return
        pl = self.vlc_player
        try:
            length, t = pl.get_length(), pl.get_time()
            if length > 0 and t >= 0:
                if not self.seeking:
                    self.video_scale.set(t * 1000 / length)
                self.video_time.config(text=f"{fmt_ms(t)} / {fmt_ms(length)}")
            playing = pl.get_state() == vlc.State.Playing
            self.btn_play.config(text="\u23f8" if playing else "\u25b6")
        except Exception:
            pass
        self.video_job = self.root.after(250, self.video_tick)

    def update_skip_buttons(self):
        n = self.settings["skip_seconds"]
        self.btn_back.config(text=f"\u23ea {n}초")
        self.btn_fwd.config(text=f"{n}초 \u23e9")

    def on_arrow(self, sign):
        if self.video_mode:
            self.video_skip(sign)
        else:
            self.move(sign)

    def on_shift_arrow(self, sign):
        self.move(sign)

    def video_skip(self, sign):
        pl = self.vlc_player
        if not pl or not self.video_mode:
            return
        step = self.settings["skip_seconds"] * 1000
        length = pl.get_length()
        if length <= 0:
            return
        if pl.get_state() in (vlc.State.Ended, vlc.State.Stopped):
            if sign < 0:
                target = max(0, length - step)
                pl.play()
                self.root.after(250, lambda: pl.set_time(int(target)))
            return
        t = pl.get_time()
        if t < 0:
            return
        new = max(0, min(length - 500, t + sign * step))
        pl.set_time(int(new))
        self.video_scale.set(new * 1000 / length)

    def on_video_click(self, _=None):
        now = time.monotonic()
        if now - self.last_click_toggle < 0.35:
            return
        self.last_click_toggle = now
        self.video_toggle()

    def poll_right_click(self):
        if self.__dict__.get("inline_editor") is not None:
            self.click_job = self.root.after(40, self.poll_right_click)
            return
        self.click_job = None
        if not self.video_mode:
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            down = bool(u.GetAsyncKeyState(0x02) & 0x8000)
            if down and not self.rdown:
                top = u.GetAncestor(self.root.winfo_id(), 2)
                if u.GetForegroundWindow() == top:
                    x, y = self.root.winfo_pointerxy()
                    sx, sy = self.video_screen.winfo_rootx(), self.video_screen.winfo_rooty()
                    if (sx <= x < sx + self.video_screen.winfo_width()
                            and sy <= y < sy + self.video_screen.winfo_height()):
                        self.on_video_click()
            self.rdown = down
        except Exception:
            pass
        self.click_job = self.root.after(40, self.poll_right_click)

    def video_toggle(self):
        pl = self.vlc_player
        if not pl:
            return
        st = pl.get_state()
        if st == vlc.State.Playing:
            pl.set_pause(1)
        elif st in (vlc.State.Ended, vlc.State.Stopped, vlc.State.Error):
            pl.stop()
            pl.play()
        else:
            pl.play()

    def video_seek_release(self, _):
        self.seeking = False
        pl = self.vlc_player
        if not pl:
            return
        frac = max(0.0, min(1.0, self.video_scale.get() / 1000))
        if pl.get_state() in (vlc.State.Ended, vlc.State.Stopped):
            pl.play()
            self.root.after(200, lambda: pl.set_position(frac))
        else:
            pl.set_position(frac)

    def on_volume(self, value):
        v = int(float(value))
        self.settings["video_volume"] = v
        if self.vlc_player:
            try:
                self.vlc_player.audio_set_volume(v)
            except Exception:
                pass
        self.schedule_ui_save()
