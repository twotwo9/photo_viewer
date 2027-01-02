import os
import hashlib
import queue
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageOps

from theme import SEL_BUTTON_TEXT, THEMES
from settings_store import save_checked, THUMB_CACHE_DIR
from media_raw import is_raw, load_raw_thumb, load_raw_image
from media_video import is_video, load_video_thumb


LAZY_MIN = 1500


class ThumbsMixin:
    # ---------- 썸네일 ----------
    @staticmethod
    def thumb_sig(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def reload_thumbs(self):
        self.gen += 1
        self.thumb_photos = {}
        self.thumb_src = {}
        size = self.settings["thumb_size"]
        cache = self.__dict__.setdefault("thumb_cache", {})
        if self.__dict__.get("thumb_cache_size") != size:
            cache.clear()
            self.thumb_cache_size = size
        keep = set(self.files)
        for p in [p for p in cache if p not in keep]:
            del cache[p]
        lazy = len(self.files) > LAZY_MIN
        self.thumb_lazy = lazy
        self.lazy_req = set()
        self.lazy_busy = False
        job = self.__dict__.get("lazy_job")
        if job:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            self.lazy_job = None
        lo, hi = self.thumb_window(3) if lazy else (0, len(self.files))
        todo = []
        for i, p in enumerate(self.files):
            if lazy and not (lo <= i < hi):
                continue
            hit = cache.get(p)
            if hit is not None and hit[0] is not None and hit[0] == self.thumb_sig(p):
                self.thumb_src[i] = hit[1]
                self.thumb_photos[i] = self.thumb_photo(i)
            else:
                cache.pop(p, None)
                todo.append((i, p))
        self.layout()
        if hasattr(self, "update_count_label"):
            self.update_count_label()
        if not self.__dict__.get("thumb_pruned"):
            self.thumb_pruned = True
            threading.Thread(target=self.thumb_disk_prune, daemon=True).start()
        if lazy:
            self.lazy_req.update(i for i, _ in todo)
            self.lazy_job = self.root.after(250, self.thumb_lazy_tick)
        if not todo:
            return
        if lazy:
            self.lazy_busy = True
        threading.Thread(
            target=self.thumb_worker_lazy if lazy else self.thumb_worker,
            args=(self.gen, todo, size),
            daemon=True,
        ).start()

    # ----- 결과가 많을 때: 화면에 보이는 부분 위주로만 썸네일을 메모리에 둠 -----
    def thumb_window(self, margin):
        self.metrics()
        c = self.canvas
        top = c.canvasy(0)
        bot = top + max(c.winfo_height(), self.cell_h)
        r0 = max(0, int(top // self.cell_h) - margin)
        r1 = int(bot // self.cell_h) + 1 + margin
        return r0 * self.cols, min(len(self.files), r1 * self.cols)

    def thumb_worker_lazy(self, gen, files, size):
        try:
            self.thumb_worker(gen, files, size)
        finally:
            self.lazy_busy = False

    def thumb_lazy_tick(self):
        self.lazy_job = None
        if not self.__dict__.get("thumb_lazy"):
            return
        try:
            n = len(self.files)
            lo, hi = self.thumb_window(3)
            klo, khi = self.thumb_window(24)
            cache = self.__dict__.setdefault("thumb_cache", {})
            for i in [i for i in self.thumb_src if i < klo or i >= khi]:
                self.thumb_src.pop(i, None)
                self.thumb_photos.pop(i, None)
                if 0 <= i < n:
                    cache.pop(self.files[i], None)
            self.lazy_req = {i for i in self.lazy_req if klo <= i < khi}
            if not self.lazy_busy:
                size = self.settings["thumb_size"]
                todo = []
                for i in range(lo, hi):
                    if i in self.thumb_photos or i in self.lazy_req:
                        continue
                    p = self.files[i]
                    hit = cache.get(p)
                    if hit is not None and hit[0] is not None and hit[0] == self.thumb_sig(p):
                        self.thumb_src[i] = hit[1]
                        photo = self.thumb_photo(i)
                        self.thumb_photos[i] = photo
                        item = self.items.get(i)
                        if item:
                            self.canvas.itemconfig(item[1], image=photo)
                    else:
                        cache.pop(p, None)
                        todo.append((i, p))
                if todo:
                    mid = (lo + hi) // 2
                    todo.sort(key=lambda t: abs(t[0] - mid))
                    self.lazy_req.update(i for i, _ in todo)
                    self.lazy_busy = True
                    threading.Thread(target=self.thumb_worker_lazy,
                                     args=(self.gen, todo, size), daemon=True).start()
        finally:
            self.lazy_job = self.root.after(250, self.thumb_lazy_tick)

    def thumb_worker(self, gen, files, size):
        for i, p in files:
            if gen != self.gen:
                return
            sig = self.thumb_sig(p)
            im = self.thumb_disk_load(p, sig, size)
            if im is None:
                try:
                    if is_raw(p):
                        im = load_raw_thumb(p, size)
                    elif is_video(p):
                        im = load_video_thumb(p, size)
                    else:
                        im = Image.open(p)
                        im.draft("RGB", (size * 2, size * 2))
                        im = ImageOps.exif_transpose(im)
                        if im.mode != "RGB":
                            im = im.convert("RGB")
                        im.thumbnail((size, size))
                except Exception:
                    im = None
                if im is not None:
                    self.thumb_disk_save(p, sig, size, im)
            self.q.put((gen, i, im, sig))

    # ----- 디스크 썸네일 저장소 (프로그램을 다시 켜도 재사용) -----
    @staticmethod
    def thumb_disk_path(path, sig, size):
        key = f"{os.path.normcase(os.path.abspath(path))}|{sig[0]}|{sig[1]}|{size}"
        return os.path.join(THUMB_CACHE_DIR, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".jpg")

    def thumb_disk_load(self, path, sig, size):
        if sig is None:
            return None
        fp = self.thumb_disk_path(path, sig, size)
        try:
            with Image.open(fp) as c:
                c.load()
                im = c.copy()
        except Exception:
            return None
        try:
            os.utime(fp, None)
        except OSError:
            pass
        return im

    def thumb_disk_save(self, path, sig, size, im):
        if sig is None:
            return
        fp = self.thumb_disk_path(path, sig, size)
        tmp = fp + ".tmp"
        try:
            os.makedirs(THUMB_CACHE_DIR, exist_ok=True)
            out = im if im.mode == "RGB" else im.convert("RGB")
            out.save(tmp, "JPEG", quality=90)
            os.replace(tmp, fp)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def thumb_disk_prune(self, limit=1000 * 1024 * 1024, keep=700 * 1024 * 1024):
        try:
            ents = []
            with os.scandir(THUMB_CACHE_DIR) as it:
                for e in it:
                    if e.is_file():
                        st = e.stat()
                        ents.append((st.st_mtime, st.st_size, e.path))
            total = sum(s for _, s, _ in ents)
            if total <= limit:
                return
            ents.sort()
            for _, s, p in ents:
                if total <= keep:
                    break
                try:
                    os.remove(p)
                    total -= s
                except OSError:
                    pass
        except OSError:
            pass

    def poll_thumbs(self):
        try:
            for _ in range(50):
                gen, i, im, sig = self.q.get_nowait()
                if gen != self.gen or im is None:
                    continue
                self.thumb_src[i] = im
                if 0 <= i < len(self.files):
                    self.thumb_cache[self.files[i]] = (sig, im)
                photo = self.thumb_photo(i)
                self.thumb_photos[i] = photo
                item = self.items.get(i)
                if item:
                    self.canvas.itemconfig(item[1], image=photo)
        except queue.Empty:
            pass
        try:
            while True:
                self.handle_fileop_event(self.fileop_q.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                token, path, img, err = self.raw_q.get_nowait()
                if token != self.load_token:
                    continue
                if err is not None:
                    self.img = None
                    self.clear_preview()
                    self.status.config(text=f"RAW 열기 실패: {err}")
                else:
                    self.finish_load(path, img)
        except queue.Empty:
            pass
        self.root.after(30, self.poll_thumbs)

    def metrics(self):
        size = self.settings["thumb_size"]
        self.cell_w = size + 16
        self.cell_h = size + 38
        width = max(self.canvas.winfo_width(), self.cell_w)
        self.cols = max(1, width // self.cell_w)

    def layout(self):
        t = THEMES[self.settings["theme"]]
        self.metrics()
        c = self.canvas
        c.delete("all")
        self.items = {}
        size = self.settings["thumb_size"]
        max_chars = max(8, size // 7)
        for i, path in enumerate(self.files):
            x = (i % self.cols) * self.cell_w
            y = (i // self.cols) * self.cell_h
            selected = i == self.sel
            rect = c.create_rectangle(
                x + 3, y + 3, x + self.cell_w - 3, y + self.cell_h - 3,
                fill=t["select_bg"] if selected else t["field"],
                outline=t["accent"] if path in self.checked else t["cell_line"],
                width=2 if path in self.checked else 1,
            )
            img_id = c.create_image(
                x + self.cell_w // 2, y + 8 + size // 2, anchor="center",
                image=self.thumb_photos.get(i, ""),
            )
            name = os.path.basename(path)
            if len(name) > max_chars:
                name = name[: max_chars - 1] + "\u2026"
            c.create_text(
                x + self.cell_w // 2, y + size + 24, text=name,
                fill=t["select_fg"] if selected else t["fg"],
                font=("TkDefaultFont", 8),
            )
            chk = c.create_image(
                x + 7, y + 7, anchor="nw",
                image=self.check_imgs[1 if path in self.checked else 0],
            ) if self.check_imgs else None
            self.items[i] = (rect, img_id, chk)
        rows = (len(self.files) + self.cols - 1) // self.cols
        c.configure(scrollregion=(0, 0, self.cols * self.cell_w, rows * self.cell_h))

    def on_canvas_resize(self, _):
        if self.relayout_job:
            self.root.after_cancel(self.relayout_job)
        self.relayout_job = self.root.after(120, self.relayout_if_needed)

    def relayout_if_needed(self):
        old = self.cols
        self.metrics()
        if self.cols != old:
            self.layout()
            if self.sel >= 0:
                self.ensure_visible(self.sel)

    def on_canvas_click(self, e):
        self.canvas.focus_set()
        x = self.canvas.canvasx(e.x)
        y = self.canvas.canvasy(e.y)
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if col >= self.cols:
            return
        i = row * self.cols + col
        if not (0 <= i < len(self.files)):
            return
        lx, ly = x - col * self.cell_w, y - row * self.cell_h
        if e.state & 0x1:
            a = self.anchor
            if a is None or not (0 <= a < len(self.files)):
                a = max(self.sel, 0)
            lo, hi = sorted((a, i))
            for k in range(lo, hi + 1):
                self.checked.add(self.files[k])
                self.set_check_visual(k)
            self.anchor = a
            self.update_check_label()
            self.select(i, focus=False, play=False)
            return
        if (lx < 32 and ly < 32) or (e.state & 0x4):
            self.anchor = i
            self.toggle_check(i)
            return
        self.anchor = i
        self.select(i, focus=False)

    def move(self, step):
        if not self.files:
            return
        i = self.sel + step if self.sel >= 0 else 0
        self.select(max(0, min(len(self.files) - 1, i)))

    def select(self, i, focus=True, play=True):
        if not self.files or not (0 <= i < len(self.files)):
            return
        t = THEMES[self.settings["theme"]]
        old = self.sel
        self.sel = i
        c = self.canvas
        for idx in (old, i):
            item = self.items.get(idx)
            if item:
                c.itemconfig(item[0], fill=t["select_bg"] if idx == i else t["field"])
        self.update_text_colors(old, i, t)
        self.ensure_visible(i)
        path = self.files[i]
        if is_video(path) and not play:
            self.load_token += 1
            self.show_image_ui()
            self.img = None
            self.base_img = None
            self.clear_preview()
            self.cur = path
            self.show_meta(path)
            self.status.config(
                text=f"동영상  {os.path.basename(path)}  |  클릭하면 재생됩니다")
        elif is_video(path) and self.video_mode and self.cur == path:
            pass
        else:
            self.load_image(path)
        self.schedule_ui_save()

    def update_text_colors(self, old, new, t):
        texts = [it for it in self.canvas.find_all()
                 if self.canvas.type(it) == "text"]
        for idx, tid in enumerate(texts):
            if idx == new:
                self.canvas.itemconfig(tid, fill=t["select_fg"])
            elif idx == old:
                self.canvas.itemconfig(tid, fill=t["fg"])

    def ensure_visible(self, i):
        rows = (len(self.files) + self.cols - 1) // self.cols
        total = rows * self.cell_h
        if total <= 0:
            return
        top = (i // self.cols) * self.cell_h
        bottom = top + self.cell_h
        view_top = self.canvas.canvasy(0)
        view_h = self.canvas.winfo_height()
        if top < view_top:
            self.canvas.yview_moveto(top / total)
        elif bottom > view_top + view_h:
            self.canvas.yview_moveto(max(0, (bottom - view_h)) / total)

    def bind_wheel(self, _):
        self.canvas.bind_all("<MouseWheel>", self.on_wheel)
        self.canvas.bind_all("<Button-4>", self.on_wheel)
        self.canvas.bind_all("<Button-5>", self.on_wheel)

    def unbind_wheel(self, _):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def on_wheel(self, e):
        if e.num == 4:
            d = -1
        elif e.num == 5:
            d = 1
        else:
            d = -1 if e.delta > 0 else 1
        self.canvas.yview_scroll(d * 3, "units")

    # ---------- 미리보기 ----------
    def clear_preview(self):
        self.photo = None
        self.cache = None
        self.preview.itemconfig(self.prev_item, image="")

    def load_image(self, path):
        self.load_token += 1
        token = self.load_token
        if self.raw_job:
            self.root.after_cancel(self.raw_job)
            self.raw_job = None
        if is_video(path):
            self.play_video(path)
            return
        self.show_image_ui()
        if is_raw(path):
            self.status.config(text=f"RAW 불러오는 중...  {os.path.basename(path)}")
            self.raw_job = self.root.after(120, lambda: self.start_raw(token, path))
            return
        try:
            self.finish_load(path, Image.open(path))
        except Exception as e:
            self.img = None
            self.clear_preview()
            self.show_meta(None)
            self.status.config(text=f"열기 실패: {e}")

    def start_raw(self, token, path):
        self.raw_job = None
        if token != self.load_token:
            return
        develop = self.settings["raw_develop"]

        def work():
            try:
                self.raw_q.put((token, path, load_raw_image(path, develop), None))
            except Exception as e:
                self.raw_q.put((token, path, None, e))

        threading.Thread(target=work, daemon=True).start()

    def finish_load(self, path, img):
        img = ImageOps.exif_transpose(img)
        base = img.convert("RGB") if img.mode not in ("RGB", "RGBA") else img
        self.base_img = base
        self.img = self.rotated(base, self.rotations.get(path, 0))
        self.cur = path
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()
        self.show_meta(path)

    # ---------- 체크 / 이동 ----------
    def build_sel_buttons(self):
        for w in self.sel_btn_frame.winfo_children():
            w.destroy()
        cmds = {
            "check_all": self.check_all,
            "uncheck": self.uncheck_all,
            "move": lambda: self.begin_fileop("move"),
            "copy": lambda: self.begin_fileop("copy"),
            "delete": lambda: self.begin_fileop("delete"),
            "rot_left": lambda: self.rotate_view(-90),
            "rot_right": lambda: self.rotate_view(90),
            "rotsave": self.begin_rotsave,
            "capture": self.capture_and_edit,
            "fullscreen": self.toggle_fullscreen,
        }
        for bid in self.settings["sel_btn_order"]:
            if bid in self.settings["sel_btn_hidden"]:
                continue
            if bid in ("rot_left", "rot_right"):
                ttk.Button(self.sel_btn_frame, text=SEL_BUTTON_TEXT[bid], width=3,
                           takefocus=False, command=cmds[bid]).pack(side="left", padx=1, pady=2)
            else:
                ttk.Button(self.sel_btn_frame, text=SEL_BUTTON_TEXT[bid], takefocus=False,
                           style="Small.TButton", command=cmds[bid]).pack(side="left", padx=1, pady=2)

    def update_check_label(self):
        self.check_label.config(text=f"체크 {len(self.checked)}장")
        if self.checked_job:
            self.root.after_cancel(self.checked_job)
        self.checked_job = self.root.after(500, self.save_checked_now)

    def save_checked_now(self):
        self.checked_job = None
        save_checked(self.checked)

    def set_check_visual(self, i):
        item = self.items.get(i)
        if not item or i >= len(self.files):
            return
        t = THEMES[self.settings["theme"]]
        on = self.files[i] in self.checked
        self.canvas.itemconfig(item[0], outline=t["accent"] if on else t["cell_line"],
                              width=2 if on else 1)
        if len(item) > 2 and item[2] is not None:
            self.canvas.itemconfig(item[2], image=self.check_imgs[1 if on else 0])

    def toggle_check(self, i):
        if not (0 <= i < len(self.files)):
            return
        path = self.files[i]
        if path in self.checked:
            self.checked.discard(path)
        else:
            self.checked.add(path)
        self.set_check_visual(i)
        self.update_check_label()

    def check_all(self):
        self.checked.update(self.files)
        for i in range(len(self.files)):
            self.set_check_visual(i)
        self.update_check_label()

    def uncheck_all(self):
        self.checked.clear()
        for i in range(len(self.files)):
            self.set_check_visual(i)
        self.update_check_label()

    def index_at(self, e):
        x = self.canvas.canvasx(e.x)
        y = self.canvas.canvasy(e.y)
        if self.cell_w <= 0 or self.cell_h <= 0:
            return None
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if col >= self.cols or col < 0 or row < 0:
            return None
        i = row * self.cols + col
        return i if 0 <= i < len(self.files) else None

    def on_canvas_rclick(self, e):
        self.canvas.focus_set()
        i = self.index_at(e)
        t = THEMES[self.settings["theme"]]
        n = len(self.checked) or (1 if self.cur and os.path.exists(self.cur) else 0)
        m = tk.Menu(self.root, tearoff=0, bd=0, bg=t["field"], fg=t["fg"],
                    activebackground=t["select_bg"], activeforeground=t["select_fg"])
        target = self.files[i] if i is not None else self.cur
        if target and not is_video(target):
            m.add_command(label="이미지 편집", command=lambda p=target: self.edit_image_file(p))
            m.add_separator()
        if i is not None:
            label = "이 사진 체크 해제" if self.files[i] in self.checked else "이 사진 체크"
            m.add_command(label=label, command=lambda: self.toggle_check(i))
            if self.__dict__.get("search_mode"):
                m.add_command(label="이 사진이 있는 폴더 열기",
                              command=lambda: self.open_in_folder(self.files[i]))
            m.add_separator()
        m.add_command(label="전체 선택", command=self.check_all)
        m.add_command(label="선택 해제", command=self.uncheck_all)
        m.add_separator()
        m.add_command(label=f"이동  ({n}장)", command=lambda: self.begin_fileop("move"))
        m.add_command(label=f"복사  ({n}장)", command=lambda: self.begin_fileop("copy"))
        m.add_command(label=f"삭제  ({n}장)", command=lambda: self.begin_fileop("delete"))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
