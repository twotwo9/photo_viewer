import os
import time
import queue
import threading
import tkinter as tk
from tkinter import ttk

from media_raw import HAS_RAWPY, is_raw
from media_video import is_video
from viewer_video import HAS_VLC
from search_index import (
    search_exts, search_roots, scan_roots, save_index, load_index,
    compile_query, run_query,
)

MAX_SHOW = 10000


class SearchMixin:
    # ---------- 파일 검색 (입력하는 즉시 검색) ----------
    def init_search(self):
        self.search_mode = False
        self.search_prev_file = None
        self.search_var = tk.StringVar()
        self.search_suppress = False
        self.search_job = None
        self.search_token = 0
        self.search_stop = threading.Event()
        self.search_index = []
        self.search_building = False
        self.search_last_build = 0.0
        self.search_exts = search_exts(HAS_RAWPY, HAS_VLC)
        self.search_q = queue.Queue()

        row = ttk.Frame(self.pane_left)
        row.pack(side="top", fill="x", padx=4, pady=(4, 0), before=self.left_pw)
        ttk.Label(row, text="검색").pack(side="left", padx=(2, 4))
        self.search_entry = ttk.Entry(row, textvariable=self.search_var)
        self.search_entry.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="\u2715", width=2, takefocus=False,
                   command=self.clear_search).pack(side="left", padx=(4, 0))
        self.folder_count = ttk.Label(self.pane_left, text="", anchor="w")
        self.folder_count.pack(side="top", fill="x", padx=6, pady=(2, 0), before=self.left_pw)
        self.search_info = ttk.Label(self.pane_left, text="", anchor="w")
        self.search_info.pack(side="top", fill="x", padx=6, before=self.left_pw)

        self.search_entry.bindtags((str(self.search_entry), "TEntry", "all"))
        self.search_entry.bind("<Escape>", lambda e: (self.clear_search(), "break")[1])
        self.search_entry.bind("<Return>", self.on_search_enter)
        self.search_entry.bind("<Down>", self.on_search_enter)
        self.search_var.trace_add("write", self.on_search_typing)
        self.root.bind("<Control-f>", self.focus_search)
        self.tree.bind("<<TreeviewSelect>>", self.search_on_tree_select, add="+")
        self.canvas.bind("<Double-Button-1>", self.on_search_double, add="+")
        self.root.after(2500, self.search_reindex)
        self.root.after(100, self.search_poll)

    def update_count_label(self):
        if self.search_mode:
            self.folder_count.config(text="")
            return
        n = len(self.files)
        if not self.cur_folder:
            self.folder_count.config(text="")
            return
        vid = sum(1 for f in self.files if is_video(f))
        raw = sum(1 for f in self.files if is_raw(f))
        pho = n - vid - raw
        parts = [f"사진 {pho:,}"]
        if raw:
            parts.append(f"RAW {raw:,}")
        if vid:
            parts.append(f"동영상 {vid:,}")
        self.folder_count.config(text=f"이 폴더 파일 {n:,}개  ({' · '.join(parts)})")

    def focus_search(self, e=None):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def set_search_text(self, text):
        self.search_suppress = True
        try:
            self.search_var.set(text)
        finally:
            self.search_suppress = False

    # ----- 색인 -----
    def search_reindex(self, force=False):
        if self.search_building:
            return
        if not force and time.time() - self.search_last_build < 60:
            return
        self.search_building = True
        threading.Thread(target=self.search_index_worker, daemon=True).start()

    def search_reindex_soon(self):
        self.root.after(3000, self.search_reindex)

    def search_index_worker(self):
        try:
            if not self.search_index:
                cached = load_index(self.search_exts)
                if cached:
                    self.search_index = cached
                    self.search_q.put(("idx", len(cached), False))
            out = []
            if not self.search_index:
                self.search_index = out
            scan_roots(search_roots(), self.search_exts, out,
                       progress=lambda n: self.search_q.put(("idx", n, False)))
            self.search_index = out
            save_index(out)
        except Exception:
            pass
        finally:
            self.search_building = False
            self.search_last_build = time.time()
            self.search_q.put(("idx", len(self.search_index), True))

    def search_note_change(self, op, done):
        if op in ("move", "delete") and done and self.search_index:
            gone = set(done)
            self.search_index = [it for it in self.search_index if it[1] not in gone]
        if op in ("move", "copy", "rotsave"):
            self.search_reindex_soon()

    # ----- 입력 → 검색 -----
    def on_search_typing(self, *_):
        if self.search_suppress:
            return
        if self.search_job:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(120, self.do_search)

    def do_search(self):
        self.search_job = None
        q = self.search_var.get().strip()
        if not q:
            self.leave_search(restore=True)
            return
        cq = compile_query(q)
        self.search_stop.set()
        self.search_stop = threading.Event()
        self.search_token += 1
        threading.Thread(target=self.search_worker,
                         args=(self.search_token, q, cq, self.search_index, self.search_stop),
                         daemon=True).start()

    def search_worker(self, token, q, cq, items, stop):
        t0 = time.time()
        res = run_query(items, cq, stop)
        if res is not None:
            self.search_q.put(("res", token, q, res[0], res[1][:MAX_SHOW + 200], time.time() - t0))

    def search_poll(self):
        try:
            while True:
                msg = self.search_q.get_nowait()
                if msg[0] == "idx":
                    _, n, done = msg
                    if done:
                        self.search_note = f"색인 {n:,}개"
                    else:
                        self.search_note = f"색인 중… {n:,}개"
                    if not self.search_mode:
                        self.search_info.config(text=self.search_note)
                elif msg[0] == "res" and msg[1] == self.search_token:
                    _, _, q, total, paths, dt = msg
                    paths = [p for p in paths if os.path.exists(p)][:MAX_SHOW]
                    self.show_search_results(q, total, paths, dt)
        except queue.Empty:
            pass
        if not self.search_building and time.time() - self.search_last_build > 600:
            self.search_reindex()
        self.root.after(100, self.search_poll)

    def show_search_results(self, q, total, paths, dt):
        if not self.search_mode:
            self.search_mode = True
            self.search_prev_file = self.cur
        self.files = paths
        self.anchor = None
        self.load_token += 1
        self.img = None
        self.cur = None
        self.sel = -1
        self.show_image_ui()
        self.clear_preview()
        self.show_meta(None)
        self.canvas.yview_moveto(0)
        self.reload_thumbs()
        shown = f" (처음 {len(paths):,}개만 표시, 검색어를 더 구체적으로)" if total > len(paths) else ""
        self.search_info.config(text=f"결과 {total:,}개{shown}  |  {dt * 1000:.0f}ms")
        self.status.config(
            text=f"검색: {q}  |  {total:,}개{shown}  |  더블클릭 또는 오른쪽 클릭으로 폴더 열기")

    # ----- 검색 끝내기 / 폴더로 이동 -----
    def clear_search(self):
        self.set_search_text("")
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.search_job = None
        self.search_token += 1
        self.search_stop.set()
        self.leave_search(restore=True)
        self.canvas.focus_set()

    def leave_search(self, restore=False):
        was = self.search_mode
        self.search_mode = False
        if not was:
            return
        self.set_search_text("")
        self.search_info.config(text=getattr(self, "search_note", ""))
        if restore:
            self.pending_file = self.search_prev_file
            if self.tree.selection():
                self.on_folder_select(None)
            else:
                self.files = []
                self.sel = -1
                self.cur = None
                self.img = None
                self.clear_preview()
                self.reload_thumbs()
                self.status.config(text="폴더를 선택하세요")

    def search_on_tree_select(self, _=None):
        if self.search_mode:
            self.search_token += 1
            self.search_stop.set()
            self.leave_search(restore=False)

    def on_search_enter(self, e=None):
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.do_search()
        if self.files:
            self.canvas.focus_set()
            self.select(0 if self.sel < 0 else self.sel)
        return "break"

    def on_search_double(self, e):
        if not self.search_mode:
            return
        i = self.index_at(e)
        if i is not None:
            self.open_in_folder(self.files[i])

    def open_in_folder(self, path):
        folder = os.path.dirname(path)
        self.search_token += 1
        self.search_stop.set()
        self.search_mode = False
        self.set_search_text("")
        self.search_info.config(text=getattr(self, "search_note", ""))
        node = self.reveal(folder)
        if not node:
            self.status.config(text=f"폴더를 트리에서 찾을 수 없습니다: {folder}")
            return
        self.pending_file = path
        if self.tree.selection() == (node,):
            self.on_folder_select(None)
        else:
            self.tree.selection_set(node)
        self.tree.focus(node)
        self.tree.see(node)

    def search_after_fileop(self, op, done):
        if op == "rotsave":
            for p in done:
                self.rotations.pop(p, None)
                self.__dict__.setdefault("thumb_cache", {}).pop(p, None)
            self.reload_thumbs()
            return
        if op in ("move", "delete") and done:
            moved = set(done)
            start = max(self.sel, 0)
            after = [f for f in self.files[start:] if f not in moved]
            remaining = [f for f in self.files if f not in moved]
            keep = after[0] if after else (remaining[-1] if remaining else None)
            self.files = remaining
            self.sel = -1
            self.cur = None
            self.img = None
            self.reload_thumbs()
            if keep:
                self.select(self.files.index(keep), focus=False, play=False)
        else:
            self.layout()
