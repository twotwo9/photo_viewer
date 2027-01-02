import os
import tempfile
import time

from PIL import Image

import image_edit as ie
from dialogs import messagebox
from media_video import grab_video_frame
from viewer_video import vlc, HAS_VLC
from zoom_editor import ZoomEditor
from media_raw import is_raw, load_raw_image, HAS_RAWPY
import threading
import queue

KEEP_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


class CaptureMixin:
    # ---------- 캡처하고 바로 편집 ----------
    def init_capture(self):
        self.raw_edit_busy = False
        self.inline_editor = None
        self.editors = []
        self.capture_seen = set()

    def capture_and_edit(self):
        if self.inline_editor is not None:
            self.inline_editor.cv.focus_set()
            return
        if self.raw_edit_busy:
            return
        if self.cur and is_raw(self.cur):
            self.open_raw_edit()
            return
        if self.video_mode:
            self.capture_video_frame()
            return
        if self.img is None or not self.cur:
            self.status.config(text="캡처할 사진이나 동영상을 먼저 선택하세요.")
            return
        im, note = self.photo_capture_image()
        ext = os.path.splitext(self.cur)[1].lower()
        if ext not in KEEP_EXTS:
            ext = ".png"
        default = self.capture_default_path(ext, "")
        self.open_editor(im, default, f"{os.path.basename(self.cur)} ({note})")

    def open_raw_edit(self):
        if not HAS_RAWPY:
            messagebox.showinfo("RAW 편집", "RAW 기능을 사용할 수 없는 버전입니다.", parent=self.root)
            return
        path = self.cur
        default = self.capture_default_path(".png", "_RAW보정")
        self.raw_edit_busy = True
        result = queue.Queue()
        self.status.config(text="RAW 원본을 현상하는 중입니다...")
        def work():
            try: result.put((load_raw_image(path, True), None))
            except Exception as error: result.put((None, str(error)))
        threading.Thread(target=work, daemon=True).start()
        def poll():
            try: image, error = result.get_nowait()
            except queue.Empty:
                self.root.after(80, poll)
                return
            self.raw_edit_busy = False
            if error:
                messagebox.showerror("RAW 편집", error, parent=self.root)
            elif self.cur == path and self.inline_editor is None:
                self.open_editor(image, default, os.path.basename(path) + " (RAW 현상)")
        self.root.after(80, poll)

    def photo_capture_image(self):
        """확대해서 보는 중이면 화면에 보이는 부분, 아니면 사진 전체 (회전한 상태 그대로)"""
        img = self.img
        iw, ih = img.size
        if self.zoom > 1.02:
            w, h = self.view_size()
            s = self.fit_scale() * self.zoom
            x0 = (w - iw * s) / 2 + self.ox
            y0 = (h - ih * s) / 2 + self.oy
            bx0, by0 = max(0.0, -x0 / s), max(0.0, -y0 / s)
            bx1, by1 = min(float(iw), (w - x0) / s), min(float(ih), (h - y0) / s)
            if bx1 - bx0 >= 2 and by1 - by0 >= 2:
                return img.crop((int(bx0), int(by0), int(round(bx1)), int(round(by1)))), "보이는 부분"
        return img, "전체"

    def capture_default_path(self, ext, tag):
        folder = os.path.dirname(self.cur)
        stem = os.path.splitext(os.path.basename(self.cur))[0]
        base = f"{stem}_캡처{tag}_{time.strftime('%Y%m%d_%H%M%S')}"
        return ie.unique_path(folder, base, ext)

    # ----- 동영상 -----
    def capture_video_frame(self):
        path = self.cur
        pl = self.vlc_player
        ms = 0
        if pl is not None and HAS_VLC:
            try:
                ms = max(0, int(pl.get_time()))
                if pl.get_state() == vlc.State.Playing:
                    pl.set_pause(1)
                    self.btn_play.config(text="\u25b6")
            except Exception:
                pass
            tmp = os.path.join(tempfile.gettempdir(),
                               f"knode_snap_{os.getpid()}_{int(time.time() * 1000)}.png")
            try:
                rc = pl.video_take_snapshot(0, tmp, 0, 0)
            except Exception:
                rc = -1
            if rc == 0:
                self.root.after(80, lambda: self.snap_wait(tmp, path, ms, 0, -1))
                return
        self.finish_video_capture(None, path, ms)

    def snap_wait(self, tmp, path, ms, tries, last):
        size = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        if size > 0 and size == last:
            im = None
            try:
                with Image.open(tmp) as f:
                    im = f.convert("RGB")
            except Exception:
                im = None
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.finish_video_capture(im, path, ms)
            return
        if tries >= 30:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.finish_video_capture(None, path, ms)
            return
        self.root.after(80, lambda: self.snap_wait(tmp, path, ms, tries + 1, size))

    def finish_video_capture(self, im, path, ms):
        if im is None:
            im = grab_video_frame(path, ms)
        if im is None:
            messagebox.showinfo("캡처", "동영상 화면을 가져오지 못했습니다.\n"
                                        "동영상이 재생되고 있는지 확인한 뒤 다시 시도해 주세요.", parent=self.root)
            return
        tag = f"_{ms // 60000:02d}m{(ms // 1000) % 60:02d}s"
        if self.cur != path:
            return
        default = self.capture_default_path(".png", tag)
        self.open_editor(im, default, f"{os.path.basename(path)} ({ms // 60000:02d}:{(ms // 1000) % 60:02d})")

    # ----- 편집 창 -----
    def open_editor(self, im, default_path, caption):
        ed = ZoomEditor(self, im, default_path, caption)
        self.inline_editor = ed
        self.editors.append(ed)
        self.status.config(text="캡처했습니다. 편집한 뒤 저장하세요.")

    def on_capture_saved(self, path):
        self.status.config(text=f"캡처 저장: {path}")
        if self.inline_editor is not None:
            return
        if path in self.capture_seen:
            return
        self.capture_seen.add(path)
        try:
            same = os.path.normcase(os.path.abspath(os.path.dirname(path))) == \
                os.path.normcase(os.path.abspath(self.cur_folder or ""))
        except Exception:
            same = False
        if same and not self.video_mode and not self.__dict__.get("search_mode") and self.cur:
            self.pending_file = self.cur
            self.on_folder_select(None)
        elif same and self.video_mode:
            self.status.config(text=f"캡처 저장: {path}  (동영상을 다시 열거나 폴더를 다시 선택하면 목록에 나옵니다)")

    def capture_confirm_exit(self):
        dirty = [e for e in list(self.editors) if e.alive() and e.dirty]
        if not dirty:
            return True
        return messagebox.askyesno("종료", f"저장하지 않은 캡처 편집이 {len(dirty)}개 있습니다.\n그래도 종료할까요?",
                                   icon="warning", default="no", parent=self.root)
