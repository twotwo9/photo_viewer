import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

from theme import THEMES

_owner = None

ICONS = {
    "info": ("\u2139", "#4aa3ff"),
    "warning": ("\u26a0", "#e5a50a"),
    "error": ("\u2716", "#e05252"),
    "question": ("?", "#4aa3ff"),
}


def set_owner(viewer):
    global _owner
    _owner = viewer


def _center(win, master):
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        mx, my = master.winfo_rootx(), master.winfo_rooty()
        mw, mh = master.winfo_width(), master.winfo_height()
        if mw < 50 or mh < 50:
            raise tk.TclError
        x, y = mx + (mw - w) // 2, my + (mh - h) // 2
    except tk.TclError:
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 2
    x = max(0, min(x, win.winfo_screenwidth() - w))
    y = max(0, min(y, win.winfo_screenheight() - h))
    win.geometry(f"+{x}+{y}")


def centered_geometry(w, h):
    """메인 창 한가운데에 w x h 창을 놓는 geometry 문자열"""
    root = _owner.root
    try:
        root.update_idletasks()
        mx, my, mw, mh = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
        if mw < 50 or mh < 50:
            raise tk.TclError
        x, y = mx + (mw - w) // 2, my + (mh - h) // 2
    except tk.TclError:
        x, y = (root.winfo_screenwidth() - w) // 2, (root.winfo_screenheight() - h) // 2
    x = max(0, min(x, root.winfo_screenwidth() - w))
    y = max(0, min(y, root.winfo_screenheight() - h))
    return f"{w}x{h}+{x}+{y}"


def _make(title, parent):
    o = _owner
    t = THEMES[o.settings["theme"]]
    win = tk.Toplevel(o.root)
    win.withdraw()
    try:
        from app_icon import icon_for
        icon_for(win)
    except Exception:
        pass
    win.title(title or "")
    win.configure(bg=t["bg"])
    win.resizable(False, False)
    master = parent if parent is not None else o.root
    try:
        win.transient(master)
    except tk.TclError:
        win.transient(o.root)
    return o, t, win, master


def _show(win, o, master, focus_widget=None):
    _center(win, o.root)
    o.apply_title_colors()
    win.deiconify()
    win.after(60, o.apply_title_colors)
    win.after(300, o.apply_title_colors)
    try:
        win.grab_set()
    except tk.TclError:
        pass
    win.lift()
    if focus_widget is not None:
        focus_widget.focus_set()
    else:
        win.focus_force()
    win.wait_window(win)


def _dialog(kind, title, message, buttons, parent=None, default=0, cancel=None):
    o, t, win, master = _make(title, parent)
    result = [cancel]
    try:
        body = tk.Frame(win, bg=t["bg"])
        body.pack(fill="both", expand=True, padx=20, pady=(18, 8))
        glyph, color = ICONS[kind]
        tk.Label(body, text=glyph, bg=t["bg"], fg=color,
                 font=("TkDefaultFont", 22)).pack(side="left", anchor="n", padx=(0, 14))
        tk.Label(body, text=message, bg=t["bg"], fg=t["fg"], justify="left",
                 anchor="w", wraplength=430).pack(side="left", fill="both", expand=True)
        row = tk.Frame(win, bg=t["bg"])
        row.pack(fill="x", padx=16, pady=(6, 14))
        btns = []

        def pick(v):
            result[0] = v
            win.destroy()

        for label, val in reversed(buttons):
            b = ttk.Button(row, text=label, width=8, takefocus=True,
                           command=lambda v=val: pick(v))
            b.pack(side="right", padx=(8, 0))
            btns.append((val, b))
        btns.reverse()
        dval = buttons[default][1]
        dbtn = [b for v, b in btns if v == dval][0]
        win.bind("<Return>", lambda e: pick(dval))
        win.bind("<Escape>", lambda e: pick(cancel))
        win.protocol("WM_DELETE_WINDOW", lambda: pick(cancel))
        _show(win, o, master, dbtn)
    finally:
        try:
            win.destroy()
        except tk.TclError:
            pass
    return result[0]


def _native(name):
    from tkinter import messagebox as mb
    return getattr(mb, name)


def showinfo(title=None, message=None, **kw):
    try:
        _dialog("info", title, message, [("확인", True)], kw.get("parent"), 0, True)
        return "ok"
    except Exception:
        return _native("showinfo")(title, message, **kw)


def showwarning(title=None, message=None, **kw):
    try:
        _dialog("warning", title, message, [("확인", True)], kw.get("parent"), 0, True)
        return "ok"
    except Exception:
        return _native("showwarning")(title, message, **kw)


def showerror(title=None, message=None, **kw):
    try:
        _dialog("error", title, message, [("확인", True)], kw.get("parent"), 0, True)
        return "ok"
    except Exception:
        return _native("showerror")(title, message, **kw)


def askyesno(title=None, message=None, **kw):
    try:
        kind = "warning" if kw.get("icon") == "warning" else "question"
        default = 1 if kw.get("default") == "no" else 0
        return bool(_dialog(kind, title, message, [("예", True), ("아니오", False)],
                            kw.get("parent"), default, False))
    except Exception:
        return _native("askyesno")(title, message, **kw)


def askstring(title, prompt, **kw):
    parent = kw.get("parent")
    try:
        o, t, win, master = _make(title, parent)
    except Exception:
        from tkinter import simpledialog as sd
        return sd.askstring(title, prompt, **kw)
    result = [None]
    try:
        tk.Label(win, text=prompt, bg=t["bg"], fg=t["fg"], justify="left", anchor="w",
                 wraplength=430).pack(fill="x", padx=20, pady=(18, 6))
        var = tk.StringVar(value=kw.get("initialvalue", ""))
        ent = ttk.Entry(win, textvariable=var, width=44)
        ent.pack(padx=20, pady=(0, 6))
        row = tk.Frame(win, bg=t["bg"])
        row.pack(fill="x", padx=16, pady=(6, 14))

        def ok(_=None):
            result[0] = var.get()
            win.destroy()

        def cancel(_=None):
            win.destroy()

        ttk.Button(row, text="취소", width=8, command=cancel).pack(side="right", padx=(8, 0))
        ttk.Button(row, text="확인", width=8, command=ok).pack(side="right")
        win.bind("<Return>", ok)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        ent.select_range(0, "end")
        _show(win, o, master, ent)
    finally:
        try:
            win.destroy()
        except tk.TclError:
            pass
    return result[0]


def askmemo(title, header, initial="", **kw):
    """여러 줄 메모 입력 창. 저장하면 글자, 취소하면 None"""
    parent = kw.get("parent")
    o, t, win, master = _make(title, parent)
    result = [None]
    try:
        tk.Label(win, text=header, bg=t["bg"], fg=t["fg"], justify="left", anchor="w",
                 wraplength=470).pack(fill="x", padx=20, pady=(16, 6))
        box = tk.Text(win, width=54, height=6, wrap="word", bg=t["field"], fg=t["fg"],
                      insertbackground=t["fg"], relief="solid", borderwidth=1)
        box.pack(padx=20, pady=(0, 6))
        box.insert("1.0", initial)
        row = tk.Frame(win, bg=t["bg"])
        row.pack(fill="x", padx=16, pady=(6, 14))

        def ok(_=None):
            result[0] = box.get("1.0", "end").strip()
            win.destroy()
            return "break"

        def cancel(_=None):
            win.destroy()

        ttk.Button(row, text="취소", width=8, command=cancel).pack(side="right", padx=(8, 0))
        ttk.Button(row, text="저장", width=8, command=ok).pack(side="right")
        tk.Label(row, text="Ctrl+Enter 로 저장", bg=t["bg"], fg=t["fg"]).pack(side="left", padx=4)
        box.bind("<Control-Return>", ok)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        _show(win, o, master, box)
    finally:
        try:
            win.destroy()
        except tk.TclError:
            pass
    return result[0]


messagebox = SimpleNamespace(showinfo=showinfo, showwarning=showwarning,
                             showerror=showerror, askyesno=askyesno)
simpledialog = SimpleNamespace(askstring=askstring)
