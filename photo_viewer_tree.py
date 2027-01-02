import os
import re
import sys
import queue
import string
import tkinter as tk
from tkinter import ttk
import tkinter.font as tkfont

from theme import (
    EXT, RAW_EXT, VIDEO_EXT, DUMMY,
    THUMB_MIN, THUMB_MAX, KEY_ZOOM_STEP, THEMES,
)
from settings_store import load_settings, save_settings, load_checked, save_checked
from media_raw import HAS_RAWPY
from media_video import HAS_CV2, HAS_AV, is_video
from metadata import get_metadata
from viewer_theme import ThemeMixin
from viewer_fullscreen import FullscreenMixin
from viewer_video import HAS_VLC, VideoMixin
from viewer_fileop import FileOpMixin
from viewer_settings import SettingsMixin
from viewer_preview import PreviewMixin
from viewer_thumbs import ThumbsMixin
from viewer_folders import FolderMixin
from viewer_search import SearchMixin
from viewer_pins import PinMixin
from viewer_capture import CaptureMixin
from ime_fix import install as install_ime_fix
from dialogs import set_owner
from app_icon import set_app_id, apply_app_icon
from hints import hint
import crash_log

EXT_ALL = EXT + (RAW_EXT if HAS_RAWPY else ()) + (VIDEO_EXT if HAS_VLC else ())


class Viewer(ThemeMixin, FullscreenMixin, VideoMixin, FileOpMixin, SettingsMixin, PreviewMixin, ThumbsMixin, FolderMixin, SearchMixin, PinMixin, CaptureMixin):
    def __init__(self, root):
        self.root = root
        root.title("knode viewer")
        set_app_id()
        apply_app_icon(root)
        install_ime_fix(root)
        self.init_capture()

        self.settings = load_settings()
        self.restore_geometry()

        self.img = None
        self.photo = None
        self.cur = None
        self.cur_folder = None
        self.pending_file = None
        self.files = []
        self.resize_job = None
        self.settings_win = None
        self.size_job = None

        # 미리보기 확대/이동 상태
        self.zoom = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.cur_scale = 1.0
        self.last_xy = (0, 0)
        self.space_down = False
        self.space_job = None
        self.panning = False
        self.cache = None
        self.render_job = None
        self.ui_save_job = None
        self.check_imgs = None
        self.checked = load_checked()
        self.checked_job = None
        self.anchor = None
        self.fileop_q = queue.Queue()
        self.fileop_win = None
        self.fileop_label = None
        self.fileop_bar = None
        self.last_click_toggle = 0.0
        self.click_job = None
        self.rdown = False
        self.rotations = {}
        self.base_img = None
        self.thumb_src = {}
        self.ui_ready = False
        self.meta_ready = False
        self.video_mode = False
        self.fullscreen = False
        self.fs_job = None
        self.fs_last_pos = None
        self.fs_last_move = 0.0
        self.vlc_instance = None
        self.vlc_player = None
        self.video_job = None
        self.seeking = False
        self.space_held = False
        self.load_token = 0
        self.raw_job = None
        self.raw_q = queue.Queue()

        # 썸네일 관련 상태
        self.gen = 0
        self.q = queue.Queue()
        self.thumb_photos = {}
        self.items = {}
        self.sel = -1
        self.cols = 1
        self.cell_w = self.cell_h = 0
        self.relayout_job = None

        self.style = ttk.Style(root)
        self.style.theme_use("clam")

        self.top_line = tk.Frame(root, height=1, bd=0, highlightthickness=0)
        self.top_line.pack(side="top", fill="x")
        self.pw = ttk.PanedWindow(root, orient="horizontal")
        self.pw.pack(fill="both", expand=True)

        # 왼쪽: 폴더 트리
        left = ttk.Frame(self.pw)
        self.left_pw = ttk.PanedWindow(left, orient="vertical")
        self.left_pw.pack(fill="both", expand=True)
        self.tree_box = ttk.Frame(self.left_pw)
        self.tree = ttk.Treeview(self.tree_box, show="tree", selectmode="browse")
        ys = ttk.Scrollbar(self.tree_box, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(self.tree_box, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree_box.pack(fill="both", expand=True)
        self.left_pw.add(self.tree_box, weight=1)

        self.meta_frame = ttk.Frame(self.left_pw)
        ttk.Label(self.meta_frame, text="메타정보").pack(anchor="w", padx=4, pady=(6, 2))
        self.meta_text = tk.Text(
            self.meta_frame, height=4, wrap="word", borderwidth=0,
            highlightthickness=0, state="disabled", cursor="arrow",
            font=("TkDefaultFont", 9), padx=6, pady=4,
        )
        self.meta_text.pack(fill="both", expand=True)
        self.pane_left = left
        self.pw.add(left, weight=0)

        # 가운데: 썸네일 영역
        mid = ttk.Frame(self.pw)
        self.canvas = tk.Canvas(
            mid, highlightthickness=0, borderwidth=0, yscrollincrement=40
        )
        ys2 = ttk.Scrollbar(mid, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=ys2.set)
        ys2.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.pane_mid = mid
        self.pw.add(mid, weight=0)

        # 오른쪽: 미리보기 (캔버스)
        right = ttk.Frame(self.pw)
        self.preview = tk.Canvas(right, highlightthickness=0, borderwidth=0)
        self.preview.pack(fill="both", expand=True)
        self.prev_item = self.preview.create_image(0, 0, anchor="nw")
        self.bottom_bar = ttk.Frame(right)
        self.bottom_bar.pack(fill="x")
        self.check_label = ttk.Label(self.bottom_bar, text=f"체크 {len(self.checked)}장")
        self.check_label.pack(side="left", padx=(6, 2), pady=2)
        self.sel_btn_frame = ttk.Frame(self.bottom_bar)
        self.sel_btn_frame.pack(side="left")
        self.build_sel_buttons()
        self.btn_settings = ttk.Button(
            self.bottom_bar, text="\u2699 설정", command=self.open_settings,
            takefocus=False,
        )
        self.btn_settings.pack(side="right", padx=(4, 2), pady=2)
        self.status = ttk.Label(self.bottom_bar, text="폴더를 선택하세요", anchor="e")
        self.status.pack(side="left", fill="x", expand=True, padx=6)

        # 동영상 재생 화면 (동영상 선택 시 미리보기 대신 표시)
        self.video_frame = ttk.Frame(right)
        self.video_screen = tk.Frame(self.video_frame, bg="black")
        self.video_screen.pack(fill="both", expand=True)
        self.video_screen.bind("<Button-3>", self.on_video_click)
        if sys.platform == "darwin":
            self.video_screen.bind("<Button-2>", self.on_video_click)
        ctrl = ttk.Frame(self.video_frame)
        ctrl.pack(fill="x")
        self.video_ctrl = ctrl
        skip = self.settings["skip_seconds"]
        self.btn_back = ttk.Button(ctrl, text=f"\u23ea {skip}초", width=7, takefocus=False,
                                   command=lambda: self.video_skip(-1))
        self.btn_back.pack(side="left", padx=(4, 0), pady=4)
        self.btn_play = ttk.Button(ctrl, text="\u23f8", width=4, takefocus=False,
                                   command=self.video_toggle)
        self.btn_play.pack(side="left", padx=4, pady=4)
        self.btn_fwd = ttk.Button(ctrl, text=f"{skip}초 \u23e9", width=7, takefocus=False,
                                  command=lambda: self.video_skip(1))
        self.btn_fwd.pack(side="left", padx=(0, 4), pady=4)
        self.video_scale = ttk.Scale(ctrl, from_=0, to=1000, orient="horizontal")
        self.video_scale.pack(side="left", fill="x", expand=True, padx=6)
        self.video_scale.bind("<ButtonPress-1>", lambda e: setattr(self, "seeking", True))
        self.video_scale.bind("<ButtonRelease-1>", self.video_seek_release)
        self.video_time = ttk.Label(ctrl, text="0:00 / 0:00", width=14, anchor="e")
        self.video_time.pack(side="left", padx=4)
        ttk.Label(ctrl, text="\U0001f50a").pack(side="left", padx=(8, 0))
        self.video_vol = ttk.Scale(ctrl, from_=0, to=100, orient="horizontal",
                                   length=90, command=self.on_volume)
        self.video_vol.set(self.settings["video_volume"])
        self.video_vol.pack(side="left", padx=(2, 6))
        self.pw.add(right, weight=1)

        self.tree.bind("<<TreeviewOpen>>", self.on_open)
        self.tree.bind("<<TreeviewSelect>>", self.on_folder_select)

        self.preview.bind("<Configure>", self.on_resize)
        self.preview.bind("<ButtonPress-1>", self.on_zoom_press)
        self.preview.bind("<B1-Motion>", self.on_zoom_drag)
        self.preview.bind("<ButtonRelease-1>", self.on_pan_release)
        self.preview.bind("<Double-Button-1>", self.on_double_click)
        for b in (2, 3):
            self.preview.bind(f"<ButtonPress-{b}>", self.on_pan_press)
            self.preview.bind(f"<B{b}-Motion>", self.on_pan_drag)
            self.preview.bind(f"<ButtonRelease-{b}>", self.on_pan_release)

        # 키보드 확대/축소
        for key in ("<minus>", "<KP_Subtract>"):
            root.bind(key, lambda e: self.zoom_by(1 / KEY_ZOOM_STEP))
        for key in ("<equal>", "<plus>", "<KP_Add>"):
            root.bind(key, lambda e: self.zoom_by(KEY_ZOOM_STEP))
        root.bind("<Key-0>", lambda e: self.reset_view())
        root.bind("<Control-s>", lambda e: self.begin_rotsave())
        root.bind("<Map>", lambda e: e.widget is root and root.after(80, self.apply_title_colors))
        root.bind("<F11>", lambda e: self.toggle_fullscreen())
        root.bind("<F9>", lambda e: self.capture_and_edit())
        root.bind("<Return>", lambda e: self.toggle_fullscreen())
        root.bind("<KP_Enter>", lambda e: self.toggle_fullscreen())
        root.bind("<Key-f>", lambda e: self.toggle_fullscreen())
        root.bind("<Key-F>", lambda e: self.toggle_fullscreen())
        root.bind("<Escape>", lambda e: self.exit_fullscreen())
        for key, fn in (("<Left>", lambda: self.on_arrow(-1)),
                        ("<Right>", lambda: self.on_arrow(1)),
                        ("<Up>", lambda: self.move(-1)),
                        ("<Down>", lambda: self.move(1))):
            root.bind(key, lambda e, f=fn: f() if self.fullscreen else None)
        for key, step in (("<Key-r>", 90), ("<Key-R>", -90),
                          ("<bracketright>", 90), ("<bracketleft>", -90)):
            root.bind(key, lambda e, st=step: self.rotate_view(st))
        root.bind("<KeyPress-space>", self.on_space_down)
        root.bind("<KeyRelease-space>", self.on_space_up)

        self.canvas.bind("<Configure>", self.on_canvas_resize)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Enter>", self.bind_wheel)
        self.canvas.bind("<Leave>", self.unbind_wheel)
        for key, fn in (
            ("<Left>", lambda e: self.on_arrow(-1)),
            ("<Right>", lambda e: self.on_arrow(1)),
            ("<Up>", lambda e: self.move(-self.cols)),
            ("<Down>", lambda e: self.move(self.cols)),
            ("<Home>", lambda e: self.select(0)),
            ("<End>", lambda e: self.select(len(self.files) - 1)),
        ):
            self.canvas.bind(key, lambda e, f=fn: (f(e), "break")[1])
        self.canvas.bind("<Button-3>", self.on_canvas_rclick)
        if sys.platform == "darwin":
            self.canvas.bind("<Button-2>", self.on_canvas_rclick)
        self.canvas.bind("<Key-c>", lambda e: (self.toggle_check(self.sel), "break")[1])
        self.canvas.bind("<Control-a>", lambda e: (self.check_all(), "break")[1])
        self.canvas.bind("<Control-d>", lambda e: (self.uncheck_all(), "break")[1])

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        for key, sign in (("<Shift-Left>", -1), ("<Shift-Right>", 1)):
            self.canvas.bind(key, lambda e, sg=sign: (self.on_shift_arrow(sg), "break")[1])
            root.bind(key, lambda e, sg=sign: self.on_shift_arrow(sg))
        root.bind("<Configure>", self.on_root_configure, add="+")
        self.pw.bind("<ButtonRelease-1>", self.schedule_ui_save, add="+")
        self.left_pw.bind("<ButtonRelease-1>", self.schedule_ui_save, add="+")

        self.apply_theme(self.settings["theme"])
        self.apply_meta_visibility()
        self.load_roots()
        self.root.after(30, self.poll_thumbs)
        self.root.after(250, self.apply_title_colors)
        self.root.after(150, self.init_sashes)
        self.root.after(300, self.restore_last)
        set_owner(self)
        self.init_folder_tools()

    # ---------- 위치 기억 ----------
    def restore_geometry(self):
        self.normal_geometry = self.settings.get("geometry", "")
        geo = self.normal_geometry
        m = re.match(r"^(\d+)x(\d+)(.*)$", geo or "")
        nums = re.findall(r"-?\d+", m[3]) if m else []
        if not m:
            self.root.geometry("1400x780")
        else:
            w, h = int(m[1]), int(m[2])
            if len(nums) == 2:
                x, y = int(nums[0]), int(nums[1])
                vw = self.root.winfo_vrootwidth() or self.root.winfo_screenwidth()
                vh = self.root.winfo_vrootheight() or self.root.winfo_screenheight()
                if -w + 100 <= x <= vw - 100 and -50 <= y <= vh - 100:
                    self.root.geometry(f"{w}x{h}+{x}+{y}")
                else:
                    self.root.geometry(f"{w}x{h}")
            else:
                self.root.geometry(f"{w}x{h}")
        if self.settings.get("maximized"):
            self.root.after(10, self.apply_maximized)

    def apply_maximized(self):
        try:
            self.root.state("zoomed")
        except tk.TclError:
            try:
                self.root.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def is_maximized(self):
        try:
            if self.root.state() == "zoomed":
                return True
        except tk.TclError:
            pass
        try:
            return bool(self.root.attributes("-zoomed"))
        except tk.TclError:
            return False

    def init_sashes(self, tries=0):
        width = self.pw.winfo_width()
        if width < 600:
            if tries < 40:
                self.root.after(100, lambda: self.init_sashes(tries + 1))
            else:
                self.ui_ready = True
            return
        p0, p1 = 240, 720
        sash = self.settings.get("sash")
        if sash:
            p0, p1 = sash[0], sash[1]
            if len(sash) == 3 and sash[2] > 0:
                ratio = width / sash[2]
                p0, p1 = int(p0 * ratio), int(p1 * ratio)
        p0 = max(120, min(p0, width - 500))
        p1 = max(p0 + 150, min(p1, width - 200))
        ok = False
        try:
            for _ in range(2):
                self.pw.sashpos(0, p0)
                self.pw.sashpos(1, p1)
            ok = (abs(int(self.pw.sashpos(0)) - p0) <= 3
                  and abs(int(self.pw.sashpos(1)) - p1) <= 3)
        except Exception:
            ok = False
        if not ok and tries < 40:
            self.root.after(100, lambda: self.init_sashes(tries + 1))
            return
        self.ui_ready = True

    def restore_last(self):
        folder = self.settings.get("last_folder")
        if not folder or not os.path.isdir(folder):
            return
        node = self.reveal(folder)
        if node:
            self.pending_file = self.settings.get("last_file") or None
            self.tree.selection_set(node)
            self.tree.focus(node)
            self.tree.see(node)

    def reveal(self, path):
        norm = os.path.normcase(os.path.abspath(path))
        best = None
        for node in self.tree.get_children(""):
            rp = self.path_of(node)
            if not rp:
                continue
            nrp = os.path.normcase(os.path.abspath(rp))
            prefix = nrp.rstrip("\\/") + os.sep
            if norm == nrp or (norm + os.sep).startswith(prefix):
                if best is None or len(rp) > len(best[1]):
                    best = (node, rp)
        if not best:
            return None
        node, rp = best
        try:
            rel = os.path.relpath(path, rp)
        except ValueError:
            return None
        parts = [] if rel == "." else rel.split(os.sep)
        for part in parts:
            self.ensure_loaded(node)
            self.tree.item(node, open=True)
            found = None
            for ch in self.tree.get_children(node):
                if os.path.normcase(self.tree.item(ch, "text")) == os.path.normcase(part):
                    found = ch
                    break
            if not found:
                return None
            node = found
        return node

    def on_root_configure(self, e):
        if e.widget is self.root:
            if not self.is_maximized() and self.root.state() == "normal":
                self.normal_geometry = self.root.geometry()
            self.schedule_ui_save()

    def schedule_ui_save(self, *_):
        if not self.ui_ready:
            return
        if self.ui_save_job:
            self.root.after_cancel(self.ui_save_job)
        self.ui_save_job = self.root.after(800, self.save_ui_state)

    def collect_ui_state(self):
        st = self.settings
        if self.fullscreen:
            st["last_folder"] = self.cur_folder or st.get("last_folder", "")
            st["last_file"] = self.cur or st.get("last_file", "")
            return
        try:
            maximized = self.is_maximized()
            if not maximized and self.root.state() == "normal":
                self.normal_geometry = self.root.geometry()
            st["maximized"] = maximized
            if self.normal_geometry:
                st["geometry"] = self.normal_geometry
        except Exception:
            pass
        st["last_folder"] = self.cur_folder or st.get("last_folder", "")
        st["last_file"] = self.cur or st.get("last_file", "")
        try:
            if self.ui_ready:
                st["sash"] = [int(self.pw.sashpos(0)), int(self.pw.sashpos(1)),
                              int(self.pw.winfo_width())]
        except Exception:
            pass
        try:
            if (self.meta_ready and st["show_meta"]
                    and str(self.meta_frame) in self.left_pw.panes()):
                total = self.left_pw.winfo_height()
                if total > 200:
                    mh = total - int(self.left_pw.sashpos(0))
                    st["meta_height"] = max(80, min(total - 80, mh))
        except Exception:
            pass

    def save_ui_state(self):
        self.ui_save_job = None
        self.collect_ui_state()
        save_settings(self.settings)

    def on_close(self):
        if not self.capture_confirm_exit():
            return
        if self.fullscreen:
            self.exit_fullscreen()
        self.collect_ui_state()
        try:
            self.pin_autosave_now()
        except Exception:
            pass
        save_settings(self.settings)
        save_checked(self.checked)
        self.stop_video()
        self.gen += 1
        self.root.destroy()

    # ---------- 테마 ----------
    def effective_meta_color(self, key):
        t = THEMES[self.settings["theme"]]
        default = t["fg"] if key == "meta_color" else t["accent"]
        return self.settings.get(key) or default

    def apply_meta_style(self):
        st = self.settings
        try:
            fam = st["meta_family"] or tkfont.nametofont("TkDefaultFont").actual("family")
        except Exception:
            fam = "TkDefaultFont"
        weight = "bold" if st["meta_bold"] else "normal"
        t = THEMES[st["theme"]]
        self.meta_text.configure(
            font=(fam, st["meta_size"], weight),
            fg=self.effective_meta_color("meta_color"), bg=t["field"],
        )
        self.meta_text.tag_configure(
            "key", foreground=self.effective_meta_color("meta_key_color"))

    def apply_meta_visibility(self):
        shown = str(self.meta_frame) in self.left_pw.panes()
        if self.settings["show_meta"]:
            if not shown:
                self.meta_ready = False
                self.left_pw.add(self.meta_frame, weight=0)
                self.root.after(50, self.set_meta_height)
            self.show_meta(self.cur)
        elif shown:
            self.collect_ui_state()
            self.left_pw.forget(self.meta_frame)

    def set_meta_height(self, tries=0):
        try:
            if str(self.meta_frame) not in self.left_pw.panes():
                return
            self.root.update_idletasks()
            total = self.left_pw.winfo_height()
            if total < 200:
                if tries < 30:
                    self.root.after(100, lambda: self.set_meta_height(tries + 1))
                else:
                    self.meta_ready = True
                return
            mh = max(80, min(total - 80, self.settings["meta_height"]))
            self.left_pw.sashpos(0, total - mh)
            self.meta_ready = True
        except Exception:
            self.meta_ready = True

    def show_meta(self, path):
        if not self.settings.get("show_meta"):
            return
        t = self.meta_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if path:
            for key, val in get_metadata(path):
                t.insert("end", key + ": ", "key")
                t.insert("end", val + "\n")
        else:
            t.insert("end", "사진을 선택하세요")
        t.configure(state="disabled")

    def set_thumb_size(self, size):
        size = max(THUMB_MIN, min(THUMB_MAX, size))
        if size == self.settings["thumb_size"]:
            return
        self.settings["thumb_size"] = size
        save_settings(self.settings)
        self.reload_thumbs()

    # ---------- 폴더 트리 ----------
    def load_roots(self):
        roots = []
        home = os.path.expanduser("~")
        roots.append(("내 폴더 (" + home + ")", home))
        if os.name == "nt":
            for c in string.ascii_uppercase:
                p = c + ":\\"
                if os.path.exists(p):
                    roots.append((p, p))
        else:
            roots.append(("/", "/"))
        for text, path in roots:
            node = self.tree.insert("", "end", text=text, tags=(path,))
            self.tree.insert(node, "end", text=DUMMY)

    def path_of(self, node):
        tags = self.tree.item(node, "tags")
        return tags[0] if tags else None

    def ensure_loaded(self, node):
        children = self.tree.get_children(node)
        if len(children) == 1 and self.tree.item(children[0], "text") == DUMMY:
            self.tree.delete(children[0])
            self.fill_children(node)

    def on_open(self, _):
        self.ensure_loaded(self.tree.focus())

    def fill_children(self, node):
        path = self.path_of(node)
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception:
            return
        for name in names:
            full = os.path.join(path, name)
            if name.startswith(".") or not os.path.isdir(full):
                continue
            child = self.tree.insert(node, "end", text=name, tags=(full,))
            try:
                if any(os.path.isdir(os.path.join(full, x)) for x in os.listdir(full)):
                    self.tree.insert(child, "end", text=DUMMY)
            except Exception:
                pass

    def on_folder_select(self, _):
        sel = self.tree.selection()
        if not sel:
            return
        path = self.path_of(sel[0])
        self.files = []
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception as e:
            self.status.config(text=f"폴더 열기 실패: {e}")
            return
        if path != self.cur_folder:
            self.type_filter = "all"
            self.view_memo = {}
        self.cur_folder = path
        self.anchor = None
        self.load_token += 1
        raw_skipped = video_skipped = 0
        allf = []
        for n in names:
            low = n.lower()
            if low.endswith(EXT_ALL):
                allf.append(os.path.join(path, n))
            elif low.endswith(RAW_EXT):
                raw_skipped += 1
            elif low.endswith(VIDEO_EXT):
                video_skipped += 1
        self.folder_all = allf
        if self.type_filter != "all" and not any(self.type_kind(f) == self.type_filter for f in allf):
            self.type_filter = "all"
        self.files = [f for f in allf if self.type_match(f)]
        info = f"{path}  |  사진 {len(self.files)}장"
        if raw_skipped:
            info += "  |  " + hint("raw_skipped", n=raw_skipped)
        if video_skipped:
            info += "  |  " + hint("video_skipped", n=video_skipped)
        elif not (HAS_CV2 or HAS_AV) and any(is_video(f) for f in self.files):
            info += "  |  " + hint("video_thumb")
        self.status.config(text=info)
        self.img = None
        self.cur = None
        self.sel = -1
        self.show_image_ui()
        self.clear_preview()
        self.show_meta(None)
        self.canvas.yview_moveto(0)
        self.reload_thumbs()
        if self.files:
            idx = 0
            if self.pending_file in self.files:
                idx = self.files.index(self.pending_file)
            self.select(idx, focus=False, play=False)
        self.pending_file = None


if __name__ == "__main__":
    root = tk.Tk()
    crash_log.install(root)
    Viewer(root)
    root.mainloop()
