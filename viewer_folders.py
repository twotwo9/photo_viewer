import os
import sys
import time
import errno
import shutil
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageTk

from theme import THEMES, DUMMY
from dialogs import messagebox, simpledialog
from fileops import HAS_TRASH, send2trash, pair_files
from hints import hint

BAD_CHARS = '<>:"/\\|?*'
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


LEVEL_COLORS = ["#e6a23c", "#4aa3ff", "#67c23a", "#c678dd", "#f56c6c", "#20b2aa"]


def make_folder_icon(color, w=18, h=15):
    s = 4
    im = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    dark = tuple(int(int(color[i:i + 2], 16) * 0.72) for i in (1, 3, 5))
    r = getattr(d, "rounded_rectangle", None)
    if r:
        r((1 * s, 1 * s, 8 * s, 6 * s), radius=s, fill=dark)
        r((1 * s, 3 * s, (w - 1) * s, (h - 1) * s), radius=s, fill=color)
    else:
        d.rectangle((1 * s, 1 * s, 8 * s, 6 * s), fill=dark)
        d.rectangle((1 * s, 3 * s, (w - 1) * s, (h - 1) * s), fill=color)
    res = getattr(Image, "Resampling", Image).LANCZOS
    return im.resize((w, h), res)


def scan_subdirs(path):
    """path 바로 아래 폴더 목록 [(이름, 하위 폴더 유무)] (이름 소문자 순, '.'으로 시작하는 폴더 제외)"""
    out = []
    with os.scandir(path) as it:
        for ent in it:
            try:
                if ent.name.startswith(".") or not ent.is_dir():
                    continue
            except OSError:
                continue
            has_sub = False
            try:
                with os.scandir(ent.path) as it2:
                    for e2 in it2:
                        try:
                            if e2.is_dir():
                                has_sub = True
                                break
                        except OSError:
                            pass
            except OSError:
                pass
            out.append((ent.name, has_sub))
    out.sort(key=lambda x: x[0].lower())
    return out


def check_folder_name(name):
    """폴더 이름이 올바르면 None, 아니면 사유 문자열"""
    if not name:
        return "이름을 입력하세요."
    if any(c in BAD_CHARS or ord(c) < 32 for c in name):
        return '다음 문자는 쓸 수 없습니다:  < > : " / \\ | ? *'
    if name in (".", ".."):
        return "사용할 수 없는 이름입니다."
    if os.name == "nt":
        if name.endswith((" ", ".")):
            return "이름 끝에 공백이나 점을 쓸 수 없습니다."
        if name.split(".")[0].upper() in WIN_RESERVED:
            return "윈도우 예약 이름은 쓸 수 없습니다."
    return None


class FolderMixin:
    # ---------- 폴더 관리 창: 만들기 / 삭제 / 드래그 이동 / 실시간 반영 ----------
    def init_folder_tools(self):
        self.fw_q = queue.Queue()
        self.fw_busy = False
        self.fw_last = 0.0
        self.drag = None
        self.drag_ghost = None
        self.drag_hot = None
        self.tdrag = None
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.root.after(40, self.scroll_to_selected), add="+")
        self.init_search()
        self.style.configure("Treeview", indent=26, rowheight=24)
        self.tree.bind("<<TreeviewOpen>>", lambda e: self.root.after(20, self.style_tree_levels), add="+")
        self.tree.bind("<Shift-MouseWheel>",
                       lambda e: (self.tree.xview_scroll(-3 if e.delta > 0 else 3, "units"), "break")[1])
        self.style_tree_levels()
        self.tree.bind("<Button-3>", self.on_tree_rclick)
        if sys.platform == "darwin":
            self.tree.bind("<Button-2>", self.on_tree_rclick)
        self.tree.bind("<Delete>", lambda e: (self.delete_folder(self.tree.focus()), "break")[1])
        self.root.bind("<Delete>", self.on_delete_key)
        self.tree.bind("<F5>", lambda e: self.refresh_tree())
        self.tree.bind("<ButtonPress-1>", self.tdrag_press, add="+")
        self.tree.bind("<B1-Motion>", self.tdrag_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self.tdrag_release, add="+")
        self.canvas.bind("<ButtonPress-1>", self.drag_press, add="+")
        self.canvas.bind("<B1-Motion>", self.drag_motion)
        self.canvas.bind("<ButtonRelease-1>", self.drag_release)
        self.root.after(1500, self.fw_tick)

    def on_delete_key(self, e):
        if self.root.focus_get() is self.tree:
            return
        if self.cur:
            self.begin_fileop("delete", only_current=True)

    def scroll_to_selected(self):
        sel = self.tree.selection()
        if not sel or not self.tree.exists(sel[0]):
            return
        self.style_tree_levels()
        node = sel[0]
        dp = 0
        p = self.tree.parent(node)
        while p:
            dp += 1
            p = self.tree.parent(p)
        try:
            font = tkfont.nametofont(self.style.lookup("Treeview", "font") or "TkDefaultFont")
        except tk.TclError:
            font = tkfont.nametofont("TkDefaultFont")
        left = dp * 26
        right = (dp + 1) * 26 + 26 + font.measure(self.tree.item(node, "text")) + 24
        total = self.__dict__.get("tree_col_width") or 0
        vw = self.tree.winfo_width()
        if total <= vw or vw < 50:
            self.tree.xview_moveto(0)
            return
        first, last = self.tree.xview()
        vl, vr = first * total, last * total
        if right > vr:
            target = min(right - vw, left - 10)
        elif left < vl:
            target = left - 10
        else:
            return
        self.tree.xview_moveto(max(0, target) / total)

    def style_tree_levels(self):
        icons = self.__dict__.get("lvl_icons")
        if icons is None:
            icons = self.lvl_icons = [ImageTk.PhotoImage(make_folder_icon(c)) for c in LEVEL_COLORS]
            self.lvl_names = [str(p) for p in icons]
        try:
            font = tkfont.nametofont(self.style.lookup("Treeview", "font") or "TkDefaultFont")
        except tk.TclError:
            font = tkfont.nametofont("TkDefaultFont")
        need = 0
        stack = [(n, 0, True) for n in self.tree.get_children("")]
        while stack:
            n, dp, vis = stack.pop()
            txt = self.tree.item(n, "text")
            if txt == DUMMY:
                continue
            k = dp % len(icons)
            cur = self.tree.item(n, "image")
            if cur not in (self.lvl_names[k], (self.lvl_names[k],)):
                self.tree.item(n, image=icons[k])
            if vis:
                need = max(need, (dp + 1) * 26 + 26 + font.measure(txt) + 24)
            is_open = bool(self.tree.item(n, "open"))
            stack.extend((c, dp + 1, vis and is_open) for c in self.tree.get_children(n))
        width = max(need, self.tree.winfo_width() - 4, 100)
        if width != self.__dict__.get("tree_col_width"):
            self.tree_col_width = width
            self.tree.column("#0", width=width, minwidth=width, stretch=False)

    # ----- 오른쪽 클릭 메뉴 -----
    def on_tree_rclick(self, e):
        row = self.tree.identify_row(e.y)
        t = THEMES[self.settings["theme"]]
        m = tk.Menu(self.root, tearoff=0, bd=0, bg=t["field"], fg=t["fg"],
                    activebackground=t["select_bg"], activeforeground=t["select_fg"])
        if row:
            path = self.path_of(row)
            is_root = not self.tree.parent(row)
            m.add_command(label="새 폴더 만들기", command=lambda: self.create_folder(row))
            m.add_command(label="폴더 삭제", command=lambda: self.delete_folder(row),
                          state="disabled" if is_root else "normal")
            m.add_separator()
            m.add_command(label="탐색기에서 열기", command=lambda: self.open_in_explorer(path))
        m.add_command(label="새로고침", command=self.refresh_tree)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def open_in_explorer(self, path):
        try:
            if os.name == "nt":
                os.startfile(path)
        except Exception as ex:
            messagebox.showerror("오류", f"열 수 없습니다: {ex}", parent=self.root)

    # ----- 폴더 만들기 / 삭제 -----
    def create_folder(self, node):
        base = self.path_of(node)
        if not base or not os.path.isdir(base):
            messagebox.showerror("오류", "폴더를 찾을 수 없습니다.", parent=self.root)
            return
        name = simpledialog.askstring("새 폴더", f"만들 폴더 이름\n({base})",
                                      parent=self.root)
        if name is None:
            return
        name = name.strip()
        why = check_folder_name(name)
        if why:
            messagebox.showwarning("새 폴더", why, parent=self.root)
            return
        full = os.path.join(base, name)
        if os.path.exists(full):
            messagebox.showwarning("새 폴더", "같은 이름이 이미 있습니다.", parent=self.root)
            return
        try:
            os.mkdir(full)
        except Exception as ex:
            messagebox.showerror("새 폴더", f"만들지 못했습니다: {ex}", parent=self.root)
            return
        self.refresh_node(node)
        new = self.reveal(full)
        if new:
            self.tree.selection_set(new)
            self.tree.focus(new)
            self.tree.see(new)

    def delete_folder(self, node):
        if not node or not self.tree.exists(node):
            return
        if not self.tree.parent(node):
            messagebox.showinfo("알림", "최상위 항목은 삭제할 수 없습니다.", parent=self.root)
            return
        path = self.path_of(node)
        if not path or not os.path.isdir(path):
            self.refresh_tree()
            return
        if HAS_TRASH:
            note = "폴더와 안의 모든 파일을 휴지통으로 보냅니다."
        else:
            try:
                empty = not os.listdir(path)
            except Exception:
                empty = False
            if not empty:
                messagebox.showinfo(
                    "알림",
                    "휴지통 기능(send2trash)이 없어서 비어 있지 않은 폴더는 삭제할 수 없습니다.\n"
                    + hint("trash_folder"), parent=self.root)
                return
            note = "빈 폴더를 삭제합니다."
        if not messagebox.askyesno("폴더 삭제", f"다음 폴더를 삭제할까요?\n\n{path}\n\n{note}",
                                   icon="warning", parent=self.root):
            return
        parent = self.tree.parent(node)
        if self.cur_folder and self.inside(self.cur_folder, path):
            self.tree.selection_set(parent)
            self.root.update_idletasks()
        try:
            if HAS_TRASH:
                send2trash(os.path.abspath(path))
            else:
                os.rmdir(path)
        except Exception as ex:
            messagebox.showerror("폴더 삭제", f"삭제하지 못했습니다: {ex}", parent=self.root)
            self.refresh_node(parent)
            return
        self.search_reindex_soon()
        gone = {p for p in self.checked if self.inside(p, path)}
        if gone:
            self.checked -= gone
            self.update_check_label()
        self.refresh_node(parent)

    @staticmethod
    def inside(child, folder):
        c = os.path.normcase(os.path.abspath(child))
        f = os.path.normcase(os.path.abspath(folder))
        return c == f or c.startswith(f.rstrip("\\/") + os.sep)

    # ----- 트리 동기화 -----
    def refresh_node(self, node):
        path = self.path_of(node)
        try:
            entries = scan_subdirs(path)
        except Exception:
            return
        self.sync_node(node, entries)

    def refresh_tree(self):
        for node, path in self.fw_collect():
            self.refresh_node(node)

    def sync_node(self, node, entries):
        path = self.path_of(node)
        want = dict(entries)
        cur = {}
        for c in self.tree.get_children(node):
            txt = self.tree.item(c, "text")
            if txt != DUMMY:
                cur[txt] = c
        if not cur and not want:
            return
        if not cur:
            kids = self.tree.get_children(node)
            if len(kids) == 1 and self.tree.item(kids[0], "text") == DUMMY:
                return
        sel = set(self.tree.selection())
        for name, c in list(cur.items()):
            if name in want:
                continue
            if sel and self.subtree_has(c, sel):
                self.tree.selection_set(node)
            self.tree.delete(c)
            del cur[name]
        for name, has_sub in entries:
            c = cur.get(name)
            if c is None:
                idx = 0
                for s in self.tree.get_children(node):
                    if self.tree.item(s, "text").lower() < name.lower():
                        idx += 1
                c = self.tree.insert(node, idx, text=name, tags=(os.path.join(path, name),))
                cur[name] = c
                if has_sub:
                    self.tree.insert(c, "end", text=DUMMY)
                continue
            kids = self.tree.get_children(c)
            if has_sub and not kids:
                self.tree.insert(c, "end", text=DUMMY)
            elif not has_sub and len(kids) == 1 and self.tree.item(kids[0], "text") == DUMMY:
                self.tree.delete(kids[0])

    def subtree_has(self, node, sel):
        stack = [node]
        while stack:
            n = stack.pop()
            if n in sel:
                return True
            stack.extend(self.tree.get_children(n))
        return False

    # ----- 폴더 변경 감시 (탐색기 등 외부 변경을 2초 간격으로 반영) -----
    def fw_collect(self):
        items = []
        stack = list(self.tree.get_children(""))
        while stack and len(items) < 200:
            node = stack.pop(0)
            kids = [c for c in self.tree.get_children(node)
                    if self.tree.item(c, "text") != DUMMY]
            if not kids:
                continue
            p = self.path_of(node)
            if p:
                items.append((node, p))
            stack.extend(kids)
        return items

    def fw_scan(self, items):
        res = []
        try:
            for node, p in items:
                try:
                    res.append((node, p, scan_subdirs(p)))
                except Exception:
                    res.append((node, p, None))
        finally:
            self.fw_q.put(res)

    def fw_tick(self):
        try:
            while True:
                res = self.fw_q.get_nowait()
                self.fw_busy = False
                if (self.drag and self.drag.get("on")) or (self.tdrag and self.tdrag.get("on")):
                    continue
                for node, p, entries in res:
                    if entries is None or not self.tree.exists(node):
                        continue
                    if self.path_of(node) != p:
                        continue
                    self.sync_node(node, entries)
        except queue.Empty:
            pass
        except Exception:
            self.fw_busy = False
        try:
            self.style_tree_levels()
        except Exception:
            pass
        try:
            now = time.time()
            if not self.fw_busy and now - self.fw_last >= 2.0:
                items = self.fw_collect()
                if items:
                    self.fw_busy = True
                    self.fw_last = now
                    threading.Thread(target=self.fw_scan, args=(items,), daemon=True).start()
        except Exception:
            pass
        self.root.after(400, self.fw_tick)

    # ----- 썸네일을 폴더 트리로 드래그해서 이동 -----
    def drag_press(self, e):
        self.drag = None
        if e.state & 0x5:
            return
        i = self.index_at(e)
        if i is None:
            return
        x = self.canvas.canvasx(e.x)
        y = self.canvas.canvasy(e.y)
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if (x - col * self.cell_w) < 32 and (y - row * self.cell_h) < 32:
            return
        self.drag = {"i": i, "x": e.x_root, "y": e.y_root, "on": False}

    def drag_paths(self, i):
        p = self.files[i]
        return sorted(self.checked) if p in self.checked else [p]

    def drag_motion(self, e):
        d = self.drag
        if not d:
            return
        if not d["on"]:
            if abs(e.x_root - d["x"]) < 8 and abs(e.y_root - d["y"]) < 8:
                return
            if not (0 <= d["i"] < len(self.files)):
                self.drag = None
                return
            d["paths"] = self.drag_paths(d["i"])
            d["on"] = True
            self.make_ghost(f"사진 {len(d['paths'])}장 이동")
            self.canvas.config(cursor="hand2")
        if self.drag_ghost:
            self.drag_ghost.geometry(f"+{e.x_root + 16}+{e.y_root + 16}")
        row = None
        w = self.root.winfo_containing(e.x_root, e.y_root)
        if w is self.tree:
            ty = e.y_root - self.tree.winfo_rooty()
            row = self.tree.identify_row(ty) or None
            h = self.tree.winfo_height()
            if ty < 18:
                self.tree.yview_scroll(-1, "units")
            elif ty > h - 18:
                self.tree.yview_scroll(1, "units")
        self.set_drop_hot(row)

    def make_ghost(self, text):
        t = THEMES[self.settings["theme"]]
        self.kill_ghost()
        g = tk.Toplevel(self.root)
        g.overrideredirect(True)
        try:
            g.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(g, text=text, bg=t["select_bg"], fg=t["select_fg"], padx=8, pady=3).pack()
        self.drag_ghost = g

    def kill_ghost(self):
        if self.drag_ghost:
            try:
                self.drag_ghost.destroy()
            except tk.TclError:
                pass
            self.drag_ghost = None

    def set_drop_hot(self, row):
        if row == self.drag_hot:
            return
        t = THEMES[self.settings["theme"]]
        self.tree.tag_configure("drop", background=t["select_bg"], foreground=t["select_fg"])
        if self.drag_hot and self.tree.exists(self.drag_hot):
            tags = tuple(x for x in self.tree.item(self.drag_hot, "tags") if x != "drop")
            self.tree.item(self.drag_hot, tags=tags)
        self.drag_hot = row
        if row:
            self.tree.item(row, tags=tuple(self.tree.item(row, "tags")) + ("drop",))

    def drag_release(self, e):
        d = self.drag
        self.drag = None
        if not d or not d["on"]:
            return
        target = self.drag_hot
        self.set_drop_hot(None)
        self.kill_ghost()
        self.canvas.config(cursor="")
        if not target or not self.tree.exists(target):
            return
        dest = self.path_of(target)
        if dest:
            self.drop_files(d["paths"], dest)

    def drop_files(self, paths, dest):
        if self.fileop_win and self.fileop_win.winfo_exists():
            return
        if not os.path.isdir(dest):
            messagebox.showerror("오류", "대상 폴더를 찾을 수 없습니다.", parent=self.root)
            return
        dest = os.path.normpath(dest)
        if self.settings["move_pairs"]:
            paths = pair_files(paths)
        nd = os.path.normcase(os.path.abspath(dest))
        paths = [p for p in paths
                 if os.path.normcase(os.path.dirname(os.path.abspath(p))) != nd]
        if not paths:
            self.status.config(text="선택한 파일이 이미 그 폴더에 있습니다.")
            return
        if self.settings.get("confirm_drag_move", True):
            if not messagebox.askyesno(
                    "사진 이동", f"사진 {len(paths)}장을 다음 폴더로 옮길까요?\n\n{dest}",
                    parent=self.root):
                return
        self.start_fileop("move", paths, dest)

    # ----- 폴더를 트리 안에서 드래그해서 이동 -----
    def tdrag_press(self, e):
        self.tdrag = None
        if e.state & 0x5:
            return
        try:
            if self.tree.identify_element(e.x, e.y) == "indicator":
                return
        except tk.TclError:
            pass
        row = self.tree.identify_row(e.y)
        if not row or not self.tree.parent(row):
            return
        self.tdrag = {"node": row, "x": e.x_root, "y": e.y_root, "on": False}

    def tdrag_target_ok(self, src, row):
        sp, dp = self.path_of(src), self.path_of(row)
        if not sp or not dp or not self.tree.exists(src):
            return False
        if self.inside(dp, sp):
            return False
        if os.path.normcase(os.path.abspath(os.path.dirname(sp))) == os.path.normcase(os.path.abspath(dp)):
            return False
        return True

    def tdrag_motion(self, e):
        d = self.tdrag
        if not d:
            return
        if not d["on"]:
            if abs(e.x_root - d["x"]) < 8 and abs(e.y_root - d["y"]) < 8:
                return
            if not self.tree.exists(d["node"]):
                self.tdrag = None
                return
            d["on"] = True
            self.make_ghost(f"폴더 이동: {self.tree.item(d['node'], 'text')}")
            self.tree.config(cursor="hand2")
        if self.drag_ghost:
            self.drag_ghost.geometry(f"+{e.x_root + 16}+{e.y_root + 16}")
        row = None
        w = self.root.winfo_containing(e.x_root, e.y_root)
        if w is self.tree:
            ty = e.y_root - self.tree.winfo_rooty()
            r = self.tree.identify_row(ty) or None
            if r and self.tdrag_target_ok(d["node"], r):
                row = r
            h = self.tree.winfo_height()
            if ty < 18:
                self.tree.yview_scroll(-1, "units")
            elif ty > h - 18:
                self.tree.yview_scroll(1, "units")
        self.set_drop_hot(row)

    def tdrag_release(self, e):
        d = self.tdrag
        self.tdrag = None
        if not d or not d["on"]:
            return
        target = self.drag_hot
        self.set_drop_hot(None)
        self.kill_ghost()
        self.tree.config(cursor="")
        if target and self.tree.exists(target) and self.tree.exists(d["node"]):
            self.move_folder(d["node"], target)

    def move_folder(self, src_node, dest_node):
        src, dest = self.path_of(src_node), self.path_of(dest_node)
        if not src or not dest or not os.path.isdir(src) or not os.path.isdir(dest):
            messagebox.showerror("오류", "폴더를 찾을 수 없습니다.", parent=self.root)
            self.refresh_tree()
            return
        new = os.path.join(dest, os.path.basename(os.path.normpath(src)))
        if self.inside(dest, src):
            messagebox.showwarning("폴더 이동", "폴더를 자기 자신이나 그 하위 폴더로는 옮길 수 없습니다.",
                                   parent=self.root)
            return
        if os.path.exists(new):
            messagebox.showwarning("폴더 이동", "대상 폴더에 같은 이름이 이미 있습니다.",
                                   parent=self.root)
            return
        if self.settings.get("confirm_drag_move", True):
            if not messagebox.askyesno(
                    "폴더 이동", f"폴더를 옮길까요?\n\n{src}\n  \u2192  {dest}",
                    icon="warning", default="no", parent=self.root):
                return
        src_parent = self.tree.parent(src_node)
        if self.cur_folder and self.inside(self.cur_folder, src):
            self.tree.selection_set(src_parent)
            self.root.update_idletasks()
        try:
            try:
                os.rename(src, new)
            except OSError as ex:
                if not (getattr(ex, "winerror", 0) == 17 or ex.errno == errno.EXDEV):
                    raise
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                try:
                    shutil.move(src, new)
                finally:
                    self.root.config(cursor="")
        except Exception as ex:
            messagebox.showerror("폴더 이동", f"옮기지 못했습니다: {ex}", parent=self.root)
            self.refresh_node(src_parent)
            return
        self.search_reindex_soon()
        moved = {p: os.path.join(new, os.path.relpath(p, src))
                 for p in list(self.checked) if self.inside(p, src)}
        if moved:
            self.checked -= set(moved)
            self.checked |= set(moved.values())
            self.update_check_label()
        for p in [p for p in self.rotations if self.inside(p, src)]:
            self.rotations[os.path.join(new, os.path.relpath(p, src))] = self.rotations.pop(p)
        self.refresh_node(src_parent)
        if self.tree.exists(dest_node):
            self.refresh_node(dest_node)
        node = self.reveal(new)
        if node:
            self.tree.selection_set(node)
            self.tree.focus(node)
            self.tree.see(node)
