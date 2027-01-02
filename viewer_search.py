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

PAGE_SIZE = 1500  # 설정이 없을 때의 기본값
MAX_TOTAL = 100000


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
        self.init_pins()
        info_row = ttk.Frame(self.pane_left)
        info_row.pack(side="top", fill="x", padx=6, pady=(2, 0), before=self.left_pw)
        self.search_info = ttk.Label(info_row, text="", anchor="w")
        self.search_info.pack(side="left")
        self.folder_count = ttk.Label(info_row, text="", anchor="w")
        self.folder_count.pack(side="left", fill="x", expand=True, padx=(12, 0))
        self.folder_types = ttk.Frame(self.pane_left)
        self.folder_types.pack(side="top", fill="x", padx=6, before=self.left_pw)
        self.type_filter = "all"
        self.folder_all = []
        self.view_memo = {}
        self.search_full = []
        self.search_type = "all"
        self.search_memo = {}
        self.page_memo = {}
        self.search_shown = None
        self.search_snapshot = None

        self.search_all = []
        self.search_page = 0
        self.search_pager = ttk.Frame(self.pane_left)
        for txt, fn, w in (("\u00ab", lambda: self.search_goto(0), 3),
                           ("\u2039 \uc774\uc804", lambda: self.search_goto(self.search_page - 1), 7)):
            ttk.Button(self.search_pager, text=txt, width=w, takefocus=False,
                       command=fn).pack(side="left", padx=(0, 2))
        self.search_page_label = ttk.Label(self.search_pager, text="", anchor="center")
        self.search_page_label.pack(side="left", fill="x", expand=True)
        for txt, fn, w in (("\u00bb", lambda: self.search_goto(10 ** 9), 3),
                           ("\ub2e4\uc74c \u203a", lambda: self.search_goto(self.search_page + 1), 7)):
            ttk.Button(self.search_pager, text=txt, width=w, takefocus=False,
                       command=fn).pack(side="right", padx=(2, 0))
        self.root.bind("<Alt-Left>", self.return_to_search_key)
        self.canvas.bind("<Alt-Left>", lambda e: (self.return_to_search_key(e), "break")[1], add="+")
        self.root.bind("<Control-Next>", lambda e: self.search_goto_key(1))
        self.root.bind("<Control-Prior>", lambda e: self.search_goto_key(-1))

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

    TYPE_LABELS = (("photo", "사진"), ("raw", "RAW"), ("video", "동영상"))

    @staticmethod
    def type_kind(path):
        if is_video(path):
            return "video"
        return "raw" if is_raw(path) else "photo"

    def type_match(self, path):
        return self.type_filter == "all" or self.type_kind(path) == self.type_filter

    def clear_types(self):
        for w in self.folder_types.winfo_children():
            w.destroy()

    def save_view_memo(self):
        """지금 보던 보기(전체 또는 종류별)의 마지막 파일과 스크롤 위치를 기억"""
        try:
            top = self.canvas.yview()[0]
        except Exception:
            top = 0.0
        self.view_memo[self.type_filter] = (self.cur, top)

    def set_type_filter(self, kind):
        if self.search_mode:
            self.set_search_type(kind)
            return
        if not self.cur_folder:
            return
        self.save_view_memo()
        self.type_filter = "all" if self.type_filter == kind else kind
        self.refilter()

    def refilter(self):
        """현재 폴더에서 파일 종류별로 보기 (같은 버튼을 다시 누르면 전체)"""
        if self.search_mode or not self.cur_folder:
            return
        keep = self.cur
        memo = self.view_memo.get(self.type_filter)
        self.files = [f for f in self.folder_all if self.type_match(f)]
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
        if memo:
            self.canvas.yview_moveto(memo[1])
        if self.files:
            idx = 0
            for cand in ((memo[0] if memo else None), keep):
                if cand in self.files:
                    idx = self.files.index(cand)
                    break
            self.select(idx, focus=False, play=False)
        names = dict(self.TYPE_LABELS)
        what = "전체" if self.type_filter == "all" else names[self.type_filter]
        self.status.config(text=f"{self.cur_folder}  |  {what} {len(self.files):,}개")
        self.canvas.focus_set()

    # ----- 검색 결과의 종류별 보기 / 보던 위치 기억 / 폴더 갔다가 돌아오기 -----
    def apply_search_type(self):
        if self.search_type == "all":
            self.search_all = self.search_full
        else:
            self.search_all = [p for p in self.search_full
                               if self.type_kind(p) == self.search_type]

    def save_page_memo(self):
        """지금 보는 쪽의 마지막 사진과 스크롤 위치를 (종류, 쪽)별로 기억"""
        if not self.search_mode or self.search_shown is None:
            return
        try:
            top = self.canvas.yview()[0]
        except Exception:
            top = 0.0
        self.page_memo[self.search_shown] = (
            self.cur, top, self.__dict__.get("search_used_size", self.page_size()))

    def save_search_view(self):
        self.save_page_memo()
        try:
            top = self.canvas.yview()[0]
        except Exception:
            top = 0.0
        self.search_memo[self.search_type] = (
            self.search_page, self.cur, top, self.__dict__.get("search_used_size", self.page_size()))

    def restore_search_view(self, fallback_file=None):
        """현재 search_type 보기에서 마지막에 보던 쪽·사진·스크롤 위치로 표시"""
        memo = self.search_memo.get(self.search_type)
        size = self.page_size()
        page, target, top = 0, fallback_file, None
        if memo:
            page, target, top, msize = memo
            if msize != size:
                top = None
        if target is not None:
            try:
                idx = self.search_all.index(target)
                new_page = idx // size
                if new_page != page:
                    top = None
                page = new_page
            except ValueError:
                target = None
        self.show_search_page(page, select_file=target, top=top)

    def set_search_type(self, kind):
        if not self.search_mode:
            return
        keep = self.cur
        self.save_search_view()
        self.search_type = "all" if self.search_type == kind else kind
        self.apply_search_type()
        self.restore_search_view(fallback_file=keep)
        self.canvas.focus_set()

    def make_search_snapshot(self):
        """검색 결과를 떠나 폴더로 가기 전에, 보던 상태를 통째로 저장"""
        if not self.search_mode or not self.search_full:
            return
        self.save_search_view()
        self.search_snapshot = {
            "query": self.search_query, "full": self.search_full,
            "type": self.search_type, "memo": dict(self.search_memo),
            "pages": dict(self.page_memo),
            "total": self.search_total, "dt": self.search_dt,
        }
        self.pin_autosave_now()

    def return_to_search(self):
        snap = self.search_snapshot
        if not snap or self.search_mode:
            return
        self.search_snapshot = None
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.search_job = None
        self.search_token += 1
        self.search_stop.set()
        self.search_full = snap["full"]
        self.search_query = snap["query"]
        self.search_total = snap["total"]
        self.search_dt = snap["dt"]
        self.search_type = snap["type"]
        self.search_memo = snap["memo"]
        self.page_memo = snap.get("pages", {})
        self.search_shown = None
        self.apply_search_type()
        self.set_search_text(self.search_query)
        self.restore_search_view()
        self.canvas.focus_set()

    def return_to_search_key(self, e=None):
        if self.search_snapshot and not self.search_mode:
            self.return_to_search()
            return "break"
        return None

    def build_type_buttons(self, items, active, command):
        counts = {"photo": 0, "raw": 0, "video": 0}
        for f in items:
            counts[self.type_kind(f)] += 1
        present = [(k, n) for k, n in self.TYPE_LABELS if counts[k]]
        if len(present) >= 2 or active != "all":
            for k, n in present:
                on = active == k
                ttk.Button(self.folder_types, text=("\u2713 " if on else "") + f"{n} {counts[k]:,}",
                           takefocus=False, command=lambda kk=k: command(kk)
                           ).pack(side="left", padx=(0, 4), pady=(2, 0))
        elif present:
            k, n = present[0]
            ttk.Label(self.folder_types, text=f"{n} {counts[k]:,}").pack(side="left")

    def update_count_label(self):
        self.clear_types()
        if self.search_mode:
            self.folder_count.config(text="")
            self.build_type_buttons(self.search_full, self.search_type, self.set_search_type)
            return
        if not self.cur_folder:
            self.folder_count.config(text="")
        else:
            allf = self.folder_all
            text = f"전체 {len(allf):,}개"
            if self.type_filter != "all":
                text += f"  |  {len(self.files):,}개 표시"
            self.folder_count.config(text=text)
            self.build_type_buttons(allf, self.type_filter, self.set_type_filter)
        if self.search_snapshot:
            ttk.Button(self.folder_types, text="\u21a9 \uac80\uc0c9 \uacb0\uacfc\ub85c \ub3cc\uc544\uac00\uae30",
                       takefocus=False, command=self.return_to_search
                       ).pack(side="right", padx=(4, 0), pady=(2, 0))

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
            self.pin_detach()
            self.search_snapshot = None
            self.leave_search(restore=True)
            self.update_count_label()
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
        res = run_query(items, cq, stop, collect_max=MAX_TOTAL)
        if res is not None:
            self.search_q.put(("res", token, q, res[0], res[1], time.time() - t0))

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
                    self.show_search_results(q, total, paths, dt)
        except queue.Empty:
            pass
        if not self.search_building and time.time() - self.search_last_build > 600:
            self.search_reindex()
        self.root.after(100, self.search_poll)

    def show_search_results(self, q, total, paths, dt):
        pin = self.pending_pin
        if pin and pin.get("query") == q:
            if not paths and self.search_building and self.pin_retry < 40:
                self.pin_retry += 1
                self.status.config(text="색인을 만드는 중입니다. 잠시 후 고정한 검색을 다시 엽니다...")
                self.root.after(1500, self.run_pin_search)
                return
            self.pending_pin = None
        else:
            pin = None
            self.pin_detach()
        self.search_full = paths
        self.search_all = paths
        self.search_type = "all"
        self.search_memo = {}
        self.page_memo = {}
        self.search_shown = None
        self.search_snapshot = None
        self.search_query = q
        self.search_total = total
        self.search_dt = dt
        if pin:
            self.apply_pin(pin)
        else:
            self.show_search_page(0)

    def page_size(self):
        try:
            return max(100, min(2000, int(self.settings.get("search_page_size", PAGE_SIZE))))
        except Exception:
            return PAGE_SIZE

    def search_pages(self):
        n = self.page_size()
        return max(1, (len(self.search_all) + n - 1) // n)

    def search_repage(self):
        """설정에서 쪽당 개수를 바꾸면 지금 보던 위치가 포함된 쪽으로 다시 나눔"""
        if not self.search_mode or not self.search_all:
            return
        old = self.__dict__.get("search_used_size", self.page_size())
        self.page_memo = {}
        first = self.search_page * old
        self.show_search_page(first // self.page_size())

    def search_goto(self, page):
        if not self.search_mode:
            return
        page = max(0, min(page, self.search_pages() - 1))
        if page != self.search_page:
            self.show_search_page(page)

    def search_goto_key(self, step):
        if not self.search_mode:
            return None
        self.search_goto(self.search_page + step)
        return "break"

    def hide_search_pager(self):
        try:
            self.search_pager.pack_forget()
        except tk.TclError:
            pass

    def show_search_page(self, page, select_file=None, top=None):
        self.save_page_memo()
        if not self.search_mode:
            self.search_mode = True
            self.search_prev_file = self.cur
        pages = self.search_pages()
        page = max(0, min(page, pages - 1))
        self.search_page = page
        size = self.page_size()
        self.search_used_size = size
        self.search_shown = (self.search_type, page)
        if select_file is None and top is None:
            pm = self.page_memo.get(self.search_shown)
            if pm and pm[2] == size:
                select_file, top = pm[0], pm[1]
        a, b = page * size, (page + 1) * size
        paths = [p for p in self.search_all[a:b] if os.path.exists(p)]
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
        if top is not None:
            self.canvas.yview_moveto(top)
        if select_file is not None and select_file in self.files:
            self.select(self.files.index(select_file), focus=False, play=False)
        total = len(self.search_all)
        more = "+" if len(self.search_full) >= MAX_TOTAL else ""
        if self.search_type != "all":
            names = dict(self.TYPE_LABELS)
            total_txt = f"{names[self.search_type]} {total:,}{more}개 (전체 {len(self.search_full):,}개 중)"
        else:
            total_txt = f"결과 {total:,}{more}개"
        if pages > 1:
            first, last = a + 1, min(b, len(self.search_all))
            self.search_page_label.config(text=f"{page + 1} / {pages} 쪽")
            self.search_info.config(
                text=f"{total_txt}  |  {first:,}~{last:,}번  |  {self.search_dt * 1000:.0f}ms")
            self.search_pager.pack(side="top", fill="x", padx=6, pady=(2, 0), before=self.left_pw)
            where = f"{page + 1}/{pages}쪽  |  Ctrl+PageUp/PageDown 으로 쪽 이동  |  "
        else:
            self.hide_search_pager()
            self.search_info.config(text=f"{total_txt}  |  {self.search_dt * 1000:.0f}ms")
            where = ""
        self.status.config(
            text=f"검색: {self.search_query}  |  {total:,}{more}개  |  {where}더블클릭 또는 오른쪽 클릭으로 폴더 열기 (Alt+← 로 검색 결과로 돌아옴)")

    # ----- 검색 끝내기 / 폴더로 이동 -----
    def clear_search(self):
        self.set_search_text("")
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.search_job = None
        self.search_token += 1
        self.search_stop.set()
        self.pin_detach()
        self.search_snapshot = None
        self.leave_search(restore=True)
        self.update_count_label()
        self.canvas.focus_set()

    def leave_search(self, restore=False):
        was = self.search_mode
        self.search_mode = False
        self.hide_search_pager()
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
            self.make_search_snapshot()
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
        self.make_search_snapshot()
        self.search_token += 1
        self.search_stop.set()
        self.search_mode = False
        self.hide_search_pager()
        self.set_search_text("")
        self.search_info.config(text=getattr(self, "search_note", ""))
        node = self.reveal(folder)
        if not node:
            self.status.config(text=f"폴더를 트리에서 찾을 수 없습니다: {folder}")
            self.update_count_label()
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
            self.search_all = [p for p in self.search_all if p not in moved]
            self.search_full = [p for p in self.search_full if p not in moved]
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
