import os
import time
import uuid
import tkinter as tk
from tkinter import ttk

from settings_store import load_pins, save_pins
from dialogs import messagebox, askmemo, _make, _show

TYPE_NAMES = {"all": "전체", "photo": "사진", "raw": "RAW", "video": "동영상"}
AUTOSAVE_MS = 20000


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


class PinMixin:
    # ---------- 검색 고정 (나중에 마지막 위치에서 이어 보기) ----------
    def init_pins(self):
        self.pins = load_pins()
        self.pin_active = None
        self.pending_pin = None
        self.pin_retry = 0
        row = ttk.Frame(self.pane_left)
        row.pack(side="top", fill="x", padx=4, pady=(3, 0), before=self.left_pw)
        ttk.Button(row, text="고정", width=5, takefocus=False,
                   command=self.pin_current).pack(side="left")
        ttk.Button(row, text="고정 목록", width=9, takefocus=False,
                   command=self.open_pin_list).pack(side="left", padx=(4, 0))
        self.pin_label = ttk.Label(row, text="", anchor="w")
        self.pin_label.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.root.after(AUTOSAVE_MS, self.pin_tick)

    # ----- 상태 <-> 저장 형식 -----
    def pin_state(self):
        """지금 검색 화면(또는 폴더로 나가 있는 동안의 저장 상태)에서 고정할 내용을 뽑음"""
        if self.search_mode and self.search_full:
            self.save_search_view()
            return {"query": self.search_query, "type": self.search_type,
                    "views": dict(self.search_memo), "pages": dict(self.page_memo),
                    "total": len(self.search_full)}
        snap = self.search_snapshot
        if snap:
            return {"query": snap["query"], "type": snap["type"],
                    "views": dict(snap["memo"]), "pages": dict(snap.get("pages", {})),
                    "total": len(snap["full"])}
        return None

    @staticmethod
    def _pack_state(state):
        return {
            "query": state["query"], "type": state["type"], "total": state["total"],
            "views": {k: list(v) for k, v in state["views"].items()},
            "pages": {f"{k[0]}|{k[1]}": list(v) for k, v in state["pages"].items()},
        }

    @staticmethod
    def _unpack_pin(pin):
        views = {}
        for k, v in pin.get("views", {}).items():
            try:
                views[k] = (int(v[0]), v[1], float(v[2]), int(v[3]))
            except Exception:
                pass
        pages = {}
        for k, v in pin.get("pages", {}).items():
            try:
                t, p = k.split("|")
                pages[(t, int(p))] = (v[0], float(v[1]), int(v[2]))
            except Exception:
                pass
        return views, pages

    def pin_find(self, pid):
        for p in self.pins:
            if p["id"] == pid:
                return p
        return None

    def pin_pos_text(self, pin):
        v = pin.get("views", {}).get(pin.get("type", "all"))
        name = TYPE_NAMES.get(pin.get("type", "all"), "전체")
        if not v:
            return name
        try:
            fn = os.path.basename(v[1]) if v[1] else ""
            return f"{name} · {int(v[0]) + 1}쪽" + (f" · {fn}" if fn else "")
        except Exception:
            return name

    # ----- 고정 만들기 / 메모 수정 -----
    def pin_current(self):
        state = self.pin_state()
        if state is None:
            messagebox.showinfo("고정", "검색 결과를 본 뒤에 고정할 수 있습니다.\n"
                                        "검색창에 검색어를 입력해 결과를 확인하세요.", parent=self.root)
            return
        pin = self.pin_find(self.pin_active) if self.pin_active else None
        header = (f"검색어: {state['query']}\n"
                  f"결과 {state['total']:,}개  |  {TYPE_NAMES.get(state['type'], '전체')} 보기\n"
                  "왜 이 검색을 했는지 메모를 남기세요. 지금 보던 위치도 함께 저장되고, "
                  "고정한 뒤에는 위치가 자동으로 계속 갱신됩니다.")
        memo = askmemo("검색 고정" if pin is None else "고정 메모 수정", header,
                       pin["memo"] if pin else "", parent=self.root)
        if memo is None:
            return
        packed = self._pack_state(state)
        if pin is None:
            pin = {"id": uuid.uuid4().hex, "created": _now(), "memo": memo}
            self.pins.append(pin)
            self.pin_active = pin["id"]
        pin["memo"] = memo
        pin["updated"] = _now()
        pin.update(packed)
        save_pins(self.pins)
        self.update_pin_ui()
        self.status.config(text=f"고정했습니다: {pin['query']}  (고정 목록에서 다시 열 수 있습니다)")

    def update_pin_ui(self):
        pin = self.pin_find(self.pin_active) if self.pin_active else None
        if pin:
            txt = (pin["memo"] or pin["query"]).replace("\n", " ")
            self.pin_label.config(text="고정됨: " + (txt if len(txt) <= 22 else txt[:21] + "\u2026"))
        else:
            self.pin_label.config(text="")

    # ----- 위치 자동 저장 -----
    def pin_autosave_now(self):
        pin = self.pin_find(self.pin_active) if self.pin_active else None
        if pin is None:
            return
        state = self.pin_state()
        if state is None:
            return
        pin.update(self._pack_state(state))
        pin["updated"] = _now()
        save_pins(self.pins)

    def pin_detach(self):
        """검색을 끝낼 때: 마지막 위치를 저장하고 고정 연결을 풀기"""
        try:
            self.pin_autosave_now()
        except Exception:
            pass
        self.pin_active = None
        self.pending_pin = None
        self.update_pin_ui()

    def pin_tick(self):
        try:
            self.pin_autosave_now()
        except Exception:
            pass
        self.root.after(AUTOSAVE_MS, self.pin_tick)

    # ----- 고정한 검색 다시 열기 -----
    def open_pin(self, pin):
        self.pending_pin = dict(pin)
        self.pin_retry = 0
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.search_job = None
        self.set_search_text(pin["query"])
        self.status.config(text=f"고정한 검색을 여는 중: {pin['query']}")
        self.run_pin_search()

    def run_pin_search(self):
        pin = self.pending_pin
        if not pin:
            return
        import threading
        from search_index import compile_query
        q = pin["query"]
        self.search_stop.set()
        self.search_stop = threading.Event()
        self.search_token += 1
        threading.Thread(target=self.search_worker,
                         args=(self.search_token, q, compile_query(q), self.search_index, self.search_stop),
                         daemon=True).start()

    def apply_pin(self, pin):
        """새로 나온 검색 결과 위에 고정해 둔 종류·쪽·사진·스크롤 위치를 입힘"""
        views, pages = self._unpack_pin(pin)
        self.search_type = pin.get("type") if pin.get("type") in TYPE_NAMES else "all"
        self.search_memo = views
        self.page_memo = pages
        self.search_shown = None
        self.pin_active = pin["id"]
        self.apply_search_type()
        self.restore_search_view()
        self.update_pin_ui()
        self.canvas.focus_set()

    # ----- 고정 목록 창 -----
    def open_pin_list(self):
        if not self.pins:
            messagebox.showinfo("고정 목록", "고정한 검색이 없습니다.\n검색 결과를 본 뒤 '고정' 버튼을 누르면 "
                                             "검색어와 메모, 보던 위치가 저장됩니다.", parent=self.root)
            return
        o, t, win, master = _make("고정한 검색", self.root)
        chosen = [None]
        try:
            box = tk.Frame(win, bg=t["bg"])
            box.pack(fill="both", expand=True, padx=14, pady=(14, 4))
            cols = ("query", "memo", "pos", "time")
            tv = ttk.Treeview(box, columns=cols, show="headings", height=10, selectmode="browse")
            for c, text, w in (("query", "검색어", 150), ("memo", "메모", 250),
                               ("pos", "마지막 위치", 200), ("time", "저장 시각", 120)):
                tv.heading(c, text=text)
                tv.column(c, width=w, anchor="w")
            sb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
            tv.configure(yscrollcommand=sb.set)
            tv.pack(side="left", fill="both", expand=True)
            sb.pack(side="left", fill="y")
            detail = tk.Label(win, text="", bg=t["bg"], fg=t["fg"], justify="left", anchor="nw",
                              wraplength=700, height=4)
            detail.pack(fill="x", padx=16, pady=(4, 0))

            def fill(select=None):
                tv.delete(*tv.get_children())
                for p in sorted(self.pins, key=lambda p: p.get("updated", ""), reverse=True):
                    memo1 = p["memo"].replace("\n", " ")
                    tv.insert("", "end", iid=p["id"], values=(
                        p["query"], memo1 if len(memo1) <= 40 else memo1[:39] + "\u2026",
                        self.pin_pos_text(p), p.get("updated", "")))
                kids = tv.get_children()
                pick = select if select in kids else (kids[0] if kids else None)
                if pick:
                    tv.selection_set(pick)
                    tv.focus(pick)
                show_detail()

            def cur_pin():
                s = tv.selection()
                return self.pin_find(s[0]) if s else None

            def show_detail(_=None):
                p = cur_pin()
                if p:
                    detail.config(text=f"검색어: {p['query']}   |   결과 {p.get('total', 0):,}개   |   "
                                       f"만든 때 {p.get('created', '')}\n메모: {p['memo'] or '(없음)'}")
                else:
                    detail.config(text="")

            def do_open(_=None):
                p = cur_pin()
                if p:
                    chosen[0] = p
                    win.destroy()

            def do_edit():
                p = cur_pin()
                if not p:
                    return
                memo = askmemo("고정 메모 수정", f"검색어: {p['query']}", p["memo"], parent=win)
                if memo is not None:
                    p["memo"] = memo
                    save_pins(self.pins)
                    fill(p["id"])
                    self.update_pin_ui()

            def do_delete():
                p = cur_pin()
                if not p:
                    return
                if messagebox.askyesno("고정 삭제", f"'{p['query']}' 고정을 삭제할까요?\n"
                                                    "(검색 결과 파일은 지워지지 않습니다.)", parent=win):
                    self.pins = [x for x in self.pins if x["id"] != p["id"]]
                    if self.pin_active == p["id"]:
                        self.pin_active = None
                    save_pins(self.pins)
                    self.update_pin_ui()
                    fill()

            row = tk.Frame(win, bg=t["bg"])
            row.pack(fill="x", padx=14, pady=(8, 14))
            ttk.Button(row, text="닫기", width=8, command=win.destroy).pack(side="right", padx=(8, 0))
            ttk.Button(row, text="삭제", width=8, command=do_delete).pack(side="right", padx=(8, 0))
            ttk.Button(row, text="메모 수정", width=9, command=do_edit).pack(side="right", padx=(8, 0))
            ttk.Button(row, text="열기", width=8, command=do_open).pack(side="right")
            tv.bind("<<TreeviewSelect>>", show_detail)
            tv.bind("<Double-1>", do_open)
            tv.bind("<Return>", do_open)
            win.bind("<Escape>", lambda e: win.destroy())
            fill()
            _show(win, o, master, tv)
        finally:
            try:
                win.destroy()
            except tk.TclError:
                pass
        if chosen[0]:
            self.open_pin(chosen[0])
