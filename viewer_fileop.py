import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog

from theme import THEMES
from dialogs import messagebox, centered_geometry
from settings_store import save_settings, DEFAULT_SETTINGS
from media_raw import is_raw
from media_video import is_video
from fileops import HAS_TRASH, pair_files, run_fileop, run_rotsave
from hints import hint
from app_icon import icon_for


class FileOpMixin:
    def backup_name(self):
        v = str(self.settings.get("backup_dir", "")).strip()
        if not v or any(c in v for c in '\\/:*?"<>|'):
            return DEFAULT_SETTINGS["backup_dir"]
        return v

    def begin_rotsave(self):
        if self.fileop_win and self.fileop_win.winfo_exists():
            return
        rotated = [(p, a) for p, a in self.rotations.items()
                   if a % 360 and os.path.exists(p)]
        items = [(p, a) for p, a in rotated if not is_raw(p) and not is_video(p)]
        skipped = len(rotated) - len(items)
        if not items:
            messagebox.showinfo(
                "알림", "저장할 회전한 사진이 없습니다.\n(\u27f2 \u27f3 버튼이나 R 키로 먼저 회전하세요)",
                parent=self.root)
            return
        sub = self.backup_name() if self.settings.get("backup_keep", True) else ""
        self.show_image_ui()
        self.img = None
        self.base_img = None
        self.clear_preview()
        self.gen += 1
        cancel = threading.Event()
        self.show_progress("rotsave", len(items), cancel)
        threading.Thread(target=run_rotsave,
                         args=(items, sub, cancel, self.fileop_q),
                         daemon=True).start()

    def begin_fileop(self, op, only_current=False):
        if self.fileop_win and self.fileop_win.winfo_exists():
            return
        word = {"move": "이동", "copy": "복사", "delete": "삭제"}[op]
        paths = [] if only_current else sorted(self.checked)
        target = "체크한"
        if not paths and self.cur and os.path.exists(self.cur):
            paths = [self.cur]
            target = "현재"
        if not paths:
            messagebox.showinfo(
                "알림", "사진을 선택하거나 체크하세요.\n(썸네일 왼쪽 위 네모 클릭, Ctrl+클릭, 또는 C 키)",
                parent=self.root)
            return
        if op == "delete":
            note = ("휴지통으로 보냅니다." if HAS_TRASH else
                    "휴지통을 쓸 수 없어 영구 삭제됩니다. 되돌릴 수 없습니다!\n"
                    + hint("trash_file"))
            if messagebox.askyesno(
                    "삭제", f"{target} 파일 {len(paths)}개를 삭제할까요?\n\n{note}",
                    icon="warning", parent=self.root):
                self.start_fileop(op, paths, None)
            return
        dest = filedialog.askdirectory(
            title=f"{target} 사진을 {word}할 폴더 선택",
            initialdir=self.settings["move_dest"] or os.path.expanduser("~"),
            parent=self.root)
        if not dest:
            return
        dest = os.path.normpath(dest)
        if self.settings["move_pairs"]:
            paths = pair_files(paths)
        if op == "move":
            nd = os.path.normcase(os.path.abspath(dest))
            paths = [p for p in paths
                     if os.path.normcase(os.path.dirname(os.path.abspath(p))) != nd]
            if not paths:
                messagebox.showinfo("알림", "선택한 파일이 이미 그 폴더에 있습니다.", parent=self.root)
                return
        if not messagebox.askyesno(
                word, f"파일 {len(paths)}개를 다음 폴더로 {word}할까요?\n\n{dest}",
                parent=self.root):
            return
        self.settings["move_dest"] = dest
        save_settings(self.settings)
        self.start_fileop(op, paths, dest)

    def start_fileop(self, op, paths, dest):
        if op in ("move", "delete"):
            self.show_image_ui()
            self.img = None
            self.base_img = None
            self.clear_preview()
        self.gen += 1
        cancel = threading.Event()
        self.show_progress(op, len(paths), cancel)
        threading.Thread(target=run_fileop,
                         args=(op, paths, dest, cancel, self.fileop_q),
                         daemon=True).start()

    def show_progress(self, op, total, cancel):
        t = THEMES[self.settings["theme"]]
        win = tk.Toplevel(self.root)
        win.withdraw()
        icon_for(win)
        self.fileop_win = win
        win.title({"move": "이동 중", "copy": "복사 중", "delete": "삭제 중",
                   "rotsave": "회전 저장 중"}[op])
        win.geometry(centered_geometry(430, 150))
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(bg=t["bg"])
        win.protocol("WM_DELETE_WINDOW", lambda: None)
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        self.fileop_label = ttk.Label(frame, text="준비 중...", wraplength=390)
        self.fileop_label.pack(anchor="w")
        self.fileop_bar = ttk.Progressbar(frame, maximum=total, length=390)
        self.fileop_bar.pack(fill="x", pady=12)
        ttk.Button(frame, text="취소", takefocus=False,
                   command=cancel.set).pack(anchor="e")
        self.show_window_smooth(win)
        try:
            win.grab_set()
        except tk.TclError:
            pass

    def handle_fileop_event(self, ev):
        if ev[0] == "progress":
            _, i, total, name = ev
            if self.fileop_win and self.fileop_win.winfo_exists():
                self.fileop_label.config(text=f"{i + 1} / {total}   {name}")
                self.fileop_bar["value"] = i
            return
        _, op, done, errors, cancelled = ev
        if self.fileop_win and self.fileop_win.winfo_exists():
            try:
                self.fileop_win.grab_release()
            except tk.TclError:
                pass
            self.fileop_win.destroy()
        self.fileop_win = None
        word = {"move": "이동", "copy": "복사", "delete": "삭제",
                "rotsave": "회전 저장"}[op]
        if op in ("move", "delete"):
            self.checked -= set(done)
        self.update_check_label()
        self.search_note_change(op, done)
        if self.__dict__.get("search_mode"):
            self.search_after_fileop(op, done)
        elif op == "rotsave":
            for pth in done:
                self.rotations.pop(pth, None)
                self.__dict__.setdefault("thumb_cache", {}).pop(pth, None)
            self.pending_file = self.cur
            if self.cur_folder:
                self.on_folder_select(None)
        elif op in ("move", "delete") and done and self.cur_folder:
            moved = set(done)
            start = max(self.sel, 0)
            after = [f for f in self.files[start:] if f not in moved]
            remaining = [f for f in self.files if f not in moved]
            keep = after[0] if after else (remaining[-1] if remaining else None)
            self.pending_file = keep
            self.on_folder_select(None)
        else:
            self.layout()
        msg = f"{word} 완료: {len(done)}개"
        if op == "delete" and HAS_TRASH:
            msg += " (휴지통)"
        if op == "rotsave" and done:
            if self.settings.get("backup_keep", True):
                msg += f"\n원본은 각 사진 폴더 아래 '{self.backup_name()}' 폴더에 보관되었습니다."
            else:
                msg += "\n원본은 보관하지 않고 회전한 파일로 바꿨습니다."
        if cancelled:
            msg += "  (취소됨)"
        if errors:
            msg += f"\n실패: {len(errors)}개"
            for name, err in errors[:5]:
                msg += f"\n - {name}: {err}"
        if errors:
            messagebox.showinfo(word, msg, parent=self.root)
        else:
            self.status.config(text=msg.replace("\n", "  |  "))
