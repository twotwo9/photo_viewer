import os
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, colorchooser

from theme import (
    THUMB_MIN, THUMB_MAX, THUMB_DEFAULT,
    SEL_BUTTON_LABELS, STATUS_ITEMS, THEMES,
)
from settings_store import (
    save_settings, DEFAULT_SETTINGS, SETTINGS_FILE, CHECKED_FILE, THUMB_CACHE_DIR, INDEX_FILE, PINS_FILE,
)
from crash_log import LOG as CRASH_LOG
from media_raw import HAS_RAWPY, is_raw
from viewer_video import HAS_VLC
from dialogs import centered_geometry, messagebox
from hints import hint
from app_icon import icon_for


def data_paths():
    """정보 탭에 보여 줄 저장 파일 목록 (이름, 실제 경로)"""
    return [
        ("설정", SETTINGS_FILE),
        ("체크 목록", CHECKED_FILE),
        ("썸네일 저장소 (폴더)", THUMB_CACHE_DIR),
        ("검색 색인", INDEX_FILE),
        ("고정한 검색", PINS_FILE),
        ("오류 기록", CRASH_LOG),
    ]


def reveal_path(path, parent):
    """탐색기에서 그 파일(폴더)이 선택된 상태로 열기. 없으면 들어 있을 폴더만 엽니다."""
    path = os.path.normpath(path)
    folder = os.path.dirname(path)
    try:
        exists = os.path.exists(path)
        if sys.platform.startswith("win"):
            if exists:
                subprocess.Popen('explorer /select,"%s"' % path)
            else:
                os.startfile(folder)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if exists else ["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
        if not exists:
            messagebox.showinfo(
                "폴더에서 보기",
                "아직 만들어지지 않은 항목이라 들어갈 폴더만 열었습니다.\n"
                "해당 기능을 한 번 사용하면 생깁니다.", parent=parent)
    except Exception as e:
        messagebox.showerror("폴더에서 보기", f"폴더를 열지 못했습니다.\n{e}", parent=parent)


class SettingsMixin:
    # ---------- 설정 창 ----------
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.lift()
            return
        win = tk.Toplevel(self.root)
        win.withdraw()
        icon_for(win)
        self.settings_win = win
        win.title("설정")
        win.geometry(centered_geometry(440, 660))
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(bg=THEMES[self.settings["theme"]]["bg"])
        st = self.settings

        def close_win():
            win.destroy()
            self.root.focus_set()

        win.protocol("WM_DELETE_WINDOW", close_win)

        btns = ttk.Frame(win)
        btns.pack(side="bottom", fill="x", padx=16, pady=8)
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        tab_gen = ttk.Frame(nb, padding=14)
        tab_media = ttk.Frame(nb, padding=14)
        tab_font = ttk.Frame(nb, padding=14)
        nb.add(tab_gen, text="일반")
        nb.add(tab_media, text="RAW·동영상")
        tab_btn = ttk.Frame(nb, padding=14)
        nb.add(tab_font, text="메타정보")
        nb.add(tab_btn, text="버튼")
        tab_info = ttk.Frame(nb, padding=14)
        nb.add(tab_info, text="안내 문구")
        tab_about = ttk.Frame(nb, padding=14)
        nb.add(tab_about, text="정보")
        ttk.Label(tab_about, text="프로그램이 저장하는 파일 위치", wraplength=390).pack(anchor="w")
        ttk.Label(tab_about, text="설정과 기록은 프로그램 폴더가 아니라 아래의 사용자 폴더에 저장됩니다. "
                                  "'폴더에서 보기'를 누르면 탐색기에서 그 파일이 선택된 채로 열립니다.",
                  wraplength=390, justify="left").pack(anchor="w", pady=(2, 10))
        for pname, ppath in data_paths():
            pbox = ttk.Frame(tab_about)
            pbox.pack(fill="x", pady=(0, 10))
            ttk.Label(pbox, text=pname).pack(anchor="w")
            prow = ttk.Frame(pbox)
            prow.pack(fill="x", pady=(2, 0))
            ttk.Button(prow, text="폴더에서 보기", width=12, takefocus=False,
                       command=lambda p=ppath: reveal_path(p, win)).pack(side="right", anchor="n", padx=(8, 0))
            ttk.Label(prow, text=os.path.normpath(ppath), wraplength=270,
                      justify="left").pack(side="left", fill="x", expand=True)
        frame = tab_gen

        # 테마
        ttk.Label(frame, text="테마").pack(anchor="w", pady=(0, 6))
        var = tk.StringVar(value=st["theme"])
        swatches = []

        def on_theme():
            st["theme"] = var.get()
            self.apply_theme(var.get())
            save_settings(st)
            for fn in swatches:
                fn()

        ttk.Radiobutton(frame, text="라이트 모드", value="light",
                        variable=var, command=on_theme).pack(anchor="w", pady=2)
        ttk.Radiobutton(frame, text="다크 모드", value="dark",
                        variable=var, command=on_theme).pack(anchor="w", pady=2)

        # 썸네일 크기
        size_label = ttk.Label(frame, text=f"썸네일 크기: {st['thumb_size']}px")
        size_label.pack(anchor="w", pady=(16, 4))
        size_var = tk.IntVar(value=st["thumb_size"])

        def on_size(_=None):
            v = int(round(float(size_var.get()) / 10) * 10)
            size_label.config(text=f"썸네일 크기: {v}px")
            if self.size_job:
                self.root.after_cancel(self.size_job)
            self.size_job = self.root.after(300, lambda: self.set_thumb_size(v))

        ttk.Scale(frame, from_=THUMB_MIN, to=THUMB_MAX, orient="horizontal",
                  variable=size_var, command=on_size).pack(fill="x")

        pair_var = tk.BooleanVar(value=st["move_pairs"])

        def on_pair():
            st["move_pairs"] = pair_var.get()
            save_settings(st)

        ttk.Checkbutton(
            frame, text="이동·복사 시 같은 이름의 짝 파일(RAW+JPG, XMP)도 함께",
            variable=pair_var, command=on_pair,
        ).pack(anchor="w", pady=(16, 0))

        confirm_var = tk.BooleanVar(value=st.get("confirm_drag_move", True))

        def on_confirm():
            st["confirm_drag_move"] = confirm_var.get()
            save_settings(st)

        ttk.Checkbutton(
            frame, text="드래그로 폴더·사진을 옮길 때 먼저 확인 창 띄우기 (실수 방지)",
            variable=confirm_var, command=on_confirm,
        ).pack(anchor="w", pady=(8, 0))

        brow = ttk.Frame(frame)
        brow.pack(fill="x", pady=(10, 0))
        ttk.Label(brow, text="회전 저장 시 원본 보관 폴더 이름").pack(side="left")
        bvar = tk.StringVar(value=st["backup_dir"])
        bent = ttk.Entry(brow, textvariable=bvar, width=12)
        bent.pack(side="left", padx=8)

        def on_backup(_=None):
            v = bvar.get().strip()
            if not v or any(c in v for c in '\\/:*?"<>|'):
                v = DEFAULT_SETTINGS["backup_dir"]
            bvar.set(v)
            st["backup_dir"] = v
            save_settings(st)

        bent.bind("<Return>", on_backup)
        bent.bind("<FocusOut>", on_backup)

        keep_var = tk.BooleanVar(value=st.get("backup_keep", True))

        def apply_keep_state():
            bent.config(state="normal" if keep_var.get() else "disabled")

        def on_keep():
            if not keep_var.get():
                if not messagebox.askyesno(
                        "원본 보관 끄기",
                        "원본을 보관하지 않으면 회전 저장 때 원본 사진이 회전한 사진으로 바뀌고,"
                        " 원래 상태로 되돌릴 수 없습니다.\n계속할까요?",
                        icon="warning", default="no", parent=win):
                    keep_var.set(True)
                    return
            st["backup_keep"] = keep_var.get()
            save_settings(st)
            apply_keep_state()

        ttk.Checkbutton(
            frame, text="회전 저장 시 원본 파일 보관 (끄면 원본이 회전한 파일로 바뀜)",
            variable=keep_var, command=on_keep,
        ).pack(anchor="w", pady=(6, 0))
        apply_keep_state()

        dz_row = ttk.Frame(frame)
        dz_row.pack(fill="x", pady=(10, 0))
        dz_var = tk.StringVar(value=str(st["double_zoom"]))

        def on_dz(_=None):
            try:
                v = max(10, min(1000, int(dz_var.get())))
            except ValueError:
                v = st["double_zoom"]
            dz_var.set(str(v))
            st["double_zoom"] = v
            save_settings(st)

        def on_dz_typing(*_):
            try:
                v = max(10, min(1000, int(dz_var.get())))
            except ValueError:
                return
            st["double_zoom"] = v
            save_settings(st)

        dz_var.trace_add("write", on_dz_typing)
        ttk.Label(dz_row, text="더블 클릭 확대 비율").pack(side="left")
        dz_sp = ttk.Spinbox(dz_row, from_=10, to=1000, increment=10, width=6,
                            textvariable=dz_var, command=on_dz)
        dz_sp.pack(side="left", padx=8)
        dz_sp.bind("<Return>", on_dz)
        dz_sp.bind("<FocusOut>", on_dz)
        ttk.Label(dz_row, text="%").pack(side="left")

        ps_row = ttk.Frame(frame)
        ps_row.pack(fill="x", pady=(10, 0))
        ps_var = tk.StringVar(value=str(st["search_page_size"]))

        def on_ps(_=None):
            try:
                v = max(100, min(2000, int(ps_var.get())))
            except ValueError:
                v = st["search_page_size"]
            ps_var.set(str(v))
            changed = v != st["search_page_size"]
            st["search_page_size"] = v
            save_settings(st)
            if changed:
                self.search_repage()

        def on_ps_typing(*_):
            try:
                v = int(ps_var.get())
            except ValueError:
                return
            if 100 <= v <= 2000:
                st["search_page_size"] = v
                save_settings(st)

        ps_var.trace_add("write", on_ps_typing)
        ttk.Label(ps_row, text="검색 결과 쪽당 개수").pack(side="left")
        ps_sp = ttk.Spinbox(ps_row, from_=100, to=2000, increment=100, width=6,
                            textvariable=ps_var, command=on_ps)
        ps_sp.pack(side="left", padx=8)
        ps_sp.bind("<Return>", on_ps)
        ps_sp.bind("<FocusOut>", on_ps)
        ttk.Label(ps_row, text="개 (100~2000)").pack(side="left")

        ttk.Separator(frame).pack(fill="x", pady=12)
        ttk.Label(frame, text="창 제목표시줄").pack(anchor="w")
        trow = ttk.Frame(frame)
        trow.pack(fill="x", pady=4)

        def title_row(row, label, key, default_key):
            ttk.Label(trow, text=label).grid(row=row, column=0, sticky="w", pady=3)
            sw = tk.Label(trow, width=4, relief="solid", borderwidth=1)
            sw.grid(row=row, column=1, sticky="w", padx=(8, 0), pady=3)

            def shown():
                return st.get(key) or THEMES[st["theme"]][default_key]

            def refresh():
                sw.config(bg=shown())

            def pick():
                rgb, hexv = colorchooser.askcolor(color=shown(), parent=win, title=label)
                if hexv:
                    st[key] = hexv
                    save_settings(st)
                    refresh()
                    self.apply_title_colors()

            def clear():
                st[key] = ""
                save_settings(st)
                refresh()
                self.apply_title_colors()

            ttk.Button(trow, text="선택", width=6, command=pick).grid(
                row=row, column=2, padx=(12, 0), pady=3)
            ttk.Button(trow, text="기본색", width=6, command=clear).grid(
                row=row, column=3, padx=(6, 0), pady=3)
            swatches.append(refresh)
            refresh()

        title_row(0, "제목표시줄 색", "title_color", "bg")
        title_row(1, "제목 글자 색", "title_text_color", "fg")
        ttk.Label(frame, text=self.title_support(), wraplength=380).pack(anchor="w")

        frame = tab_media

        # RAW
        raw_var = tk.BooleanVar(value=st["raw_develop"])

        def on_raw():
            st["raw_develop"] = raw_var.get()
            save_settings(st)
            if self.cur and is_raw(self.cur):
                self.load_image(self.cur)

        ttk.Checkbutton(
            frame, text="RAW 직접 현상 (느리지만 원본 해상도)",
            variable=raw_var, command=on_raw,
        ).pack(anchor="w", pady=(16, 0))
        ttk.Label(
            frame,
            text="RAW 지원: 사용 가능" if HAS_RAWPY else hint("set_raw"),
        ).pack(anchor="w", pady=(2, 0))
        ttk.Label(
            frame,
            text="동영상 재생: 사용 가능" if HAS_VLC else hint("set_vlc"),
            wraplength=380,
        ).pack(anchor="w", pady=(2, 0))

        ttk.Separator(frame).pack(fill="x", pady=12)
        ttk.Label(frame, text="동영상 건너뛰기").pack(anchor="w")
        skip_row = ttk.Frame(frame)
        skip_row.pack(fill="x", pady=6)
        skip_var = tk.StringVar(value=str(st["skip_seconds"]))

        def on_skip(_=None):
            try:
                v = max(1, min(600, int(skip_var.get())))
            except ValueError:
                v = st["skip_seconds"]
            skip_var.set(str(v))
            st["skip_seconds"] = v
            save_settings(st)
            self.update_skip_buttons()

        ttk.Label(skip_row, text="앞뒤 건너뛰기 간격").pack(side="left")
        sp = ttk.Spinbox(skip_row, from_=1, to=600, width=5,
                         textvariable=skip_var, command=on_skip)
        sp.pack(side="left", padx=8)
        sp.bind("<Return>", on_skip)
        sp.bind("<FocusOut>", on_skip)
        ttk.Label(skip_row, text="초").pack(side="left")
        ttk.Label(
            frame, text="동영상을 볼 때 \u2190/\u2192 키 또는 화면 아래 \u23ea \u23e9 버튼으로 건너뛰고, Shift+\u2190/\u2192 키로 이전/다음 파일을 재생합니다.",
            wraplength=380,
        ).pack(anchor="w")

        frame = tab_font

        # 메타정보 표시
        meta_var = tk.BooleanVar(value=st["show_meta"])

        def on_meta():
            st["show_meta"] = meta_var.get()
            save_settings(st)
            self.apply_meta_visibility()

        ttk.Checkbutton(
            frame, text="사진 메타정보 표시 (폴더 트리 아래)",
            variable=meta_var, command=on_meta,
        ).pack(anchor="w", pady=(16, 0))
        ttk.Label(
            frame, text="메타정보 창 크기는 폴더 트리와의 경계선을 끌어 조절합니다.",
            wraplength=380,
        ).pack(anchor="w", pady=(2, 0))

        ttk.Separator(frame).pack(fill="x", pady=12)
        ttk.Label(frame, text="메타정보 글꼴").pack(anchor="w", pady=(0, 6))

        fnt = ttk.Frame(frame)
        fnt.pack(fill="x")
        fnt.columnconfigure(1, weight=1)

        default_label = "(기본)"
        families = sorted(
            {f for f in tkfont.families(self.root) if not f.startswith("@")},
            key=str.lower,
        )
        family_var = tk.StringVar(value=st["meta_family"] or default_label)
        size_v = tk.StringVar(value=str(st["meta_size"]))
        bold_var = tk.BooleanVar(value=st["meta_bold"])

        def on_font(_=None):
            fam = family_var.get()
            st["meta_family"] = "" if fam == default_label else fam
            try:
                st["meta_size"] = max(6, min(28, int(size_v.get())))
            except ValueError:
                pass
            size_v.set(str(st["meta_size"]))
            st["meta_bold"] = bold_var.get()
            save_settings(st)
            self.apply_meta_style()

        ttk.Label(fnt, text="글꼴").grid(row=0, column=0, sticky="w", pady=3)
        combo = ttk.Combobox(fnt, textvariable=family_var, state="readonly",
                             values=[default_label] + families)
        combo.grid(row=0, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=3)
        combo.bind("<<ComboboxSelected>>", on_font)

        ttk.Label(fnt, text="크기").grid(row=1, column=0, sticky="w", pady=3)
        spin = ttk.Spinbox(fnt, from_=6, to=28, width=5, textvariable=size_v,
                           command=on_font)
        spin.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=3)
        spin.bind("<Return>", on_font)
        spin.bind("<FocusOut>", on_font)
        ttk.Checkbutton(fnt, text="굵게", variable=bold_var,
                        command=on_font).grid(row=1, column=2, sticky="w", padx=12)

        def color_row(row, label, key):
            ttk.Label(fnt, text=label).grid(row=row, column=0, sticky="w", pady=3)
            sw = tk.Label(fnt, width=4, relief="solid", borderwidth=1)
            sw.grid(row=row, column=1, sticky="w", padx=(8, 0), pady=3)

            def refresh():
                sw.config(bg=self.effective_meta_color(key))

            def pick():
                rgb, hexv = colorchooser.askcolor(
                    color=self.effective_meta_color(key), parent=win, title=label)
                if hexv:
                    st[key] = hexv
                    save_settings(st)
                    refresh()
                    self.apply_meta_style()

            def clear():
                st[key] = ""
                save_settings(st)
                refresh()
                self.apply_meta_style()

            ttk.Button(fnt, text="선택", width=6, command=pick).grid(
                row=row, column=2, padx=(12, 0), pady=3)
            ttk.Button(fnt, text="기본색", width=6, command=clear).grid(
                row=row, column=3, padx=(6, 0), pady=3)
            swatches.append(refresh)
            refresh()

        color_row(2, "글자 색", "meta_color")
        color_row(3, "항목명 색", "meta_key_color")

        ttk.Label(
            tab_btn, text="미리보기 아래 버튼의 표시 여부와 순서입니다. 위에서 아래가 왼쪽에서 오른쪽 순서입니다.",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 10))
        btn_rows = ttk.Frame(tab_btn)
        btn_rows.pack(fill="x")

        def refresh_rows():
            for w in btn_rows.winfo_children():
                w.destroy()
            order = st["sel_btn_order"]
            for idx, bid in enumerate(order):
                r = ttk.Frame(btn_rows)
                r.pack(fill="x", pady=3)
                var = tk.BooleanVar(value=bid not in st["sel_btn_hidden"])
                ttk.Checkbutton(
                    r, text=SEL_BUTTON_LABELS[bid], variable=var,
                    command=lambda b=bid, v=var: set_visible(b, v),
                ).pack(side="left")
                ttk.Button(
                    r, text="\u25bc", width=3, takefocus=False,
                    state="disabled" if idx == len(order) - 1 else "normal",
                    command=lambda i=idx: move_btn(i, 1),
                ).pack(side="right", padx=2)
                ttk.Button(
                    r, text="\u25b2", width=3, takefocus=False,
                    state="disabled" if idx == 0 else "normal",
                    command=lambda i=idx: move_btn(i, -1),
                ).pack(side="right")

        def set_visible(bid, var):
            hidden = [b for b in st["sel_btn_hidden"] if b != bid]
            if not var.get():
                hidden.append(bid)
            st["sel_btn_hidden"] = hidden
            save_settings(st)
            self.build_sel_buttons()

        def move_btn(i, d):
            order = st["sel_btn_order"]
            j = i + d
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
                save_settings(st)
                refresh_rows()
                self.build_sel_buttons()

        refresh_rows()

        ttk.Label(
            tab_info, text="미리보기 아래 안내 문구에 표시할 항목을 선택하세요. 체크를 풀면 그 항목이 가려집니다.",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 10))

        def toggle_info(key, var):
            hidden = [b for b in st["status_hidden"] if b != key]
            if not var.get():
                hidden.append(key)
            st["status_hidden"] = hidden
            save_settings(st)
            if self.img is not None and self.cur:
                self.update_status()

        for key, label in STATUS_ITEMS.items():
            v = tk.BooleanVar(value=key not in st["status_hidden"])
            ttk.Checkbutton(tab_info, text=label, variable=v,
                            command=lambda k=key, vv=v: toggle_info(k, vv)).pack(anchor="w", pady=3)

        def reset():
            size_var.set(THUMB_DEFAULT)
            on_size()

        ttk.Button(btns, text="닫기", takefocus=False, command=close_win).pack(side="right")
        ttk.Button(btns, text="썸네일 크기 초기화", command=reset).pack(side="right", padx=6)

        self.show_window_smooth(win)
