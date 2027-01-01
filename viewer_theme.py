import sys
import tkinter as tk
import tkinter.font as tkfont
from PIL import Image, ImageDraw, ImageTk

from theme import THEMES


class ThemeMixin:
    def apply_theme(self, name):
        t = THEMES[name]
        s = self.style
        self.root.configure(bg=t["bg"])
        self.top_line.configure(bg=t["line"])
        self.root.after(60, self.apply_title_colors)
        self.apply_check_style(t)

        s.configure(".", background=t["bg"], foreground=t["fg"],
                    fieldbackground=t["field"], bordercolor=t["border"],
                    lightcolor=t["bg"], darkcolor=t["bg"])
        s.configure("TFrame", background=t["bg"])
        s.configure("TLabel", background=t["bg"], foreground=t["fg"])
        s.configure("TCheckbutton", background=t["bg"], foreground=t["fg"],
                    indicatorbackground=t["field"], indicatorforeground=t["fg"])
        s.map("TCheckbutton", background=[("active", t["bg"])],
              foreground=[("active", t["fg"])],
              indicatorbackground=[("active", t["field"])])
        s.configure("TEntry", fieldbackground=t["field"], foreground=t["fg"],
                    insertcolor=t["fg"])
        s.configure("TCombobox", fieldbackground=t["field"], background=t["button"],
                    foreground=t["fg"], arrowcolor=t["fg"],
                    selectbackground=t["select_bg"], selectforeground=t["select_fg"])
        s.map("TCombobox", fieldbackground=[("readonly", t["field"])],
              foreground=[("readonly", t["fg"])])
        s.configure("TSpinbox", fieldbackground=t["field"], background=t["button"],
                    foreground=t["fg"], arrowcolor=t["fg"], insertcolor=t["fg"])
        s.configure("TSeparator", background=t["border"])
        s.configure("Horizontal.TProgressbar", troughcolor=t["trough"],
                    background=t["select_bg"], bordercolor=t["border"],
                    lightcolor=t["select_bg"], darkcolor=t["select_bg"])
        s.configure("TNotebook", background=t["bg"], bordercolor=t["border"],
                    lightcolor=t["bg"], darkcolor=t["bg"])
        s.configure("TNotebook.Tab", background=t["button"], foreground=t["fg"],
                    padding=(14, 5), bordercolor=t["border"],
                    lightcolor=t["button"], darkcolor=t["button"])
        s.map("TNotebook.Tab",
              background=[("selected", t["bg"])],
              foreground=[("selected", t["fg"])],
              lightcolor=[("selected", t["bg"])], darkcolor=[("selected", t["bg"])])
        self.root.option_add("*TCombobox*Listbox.background", t["field"])
        self.root.option_add("*TCombobox*Listbox.foreground", t["fg"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", t["select_bg"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", t["select_fg"])
        s.configure("TRadiobutton", background=t["bg"], foreground=t["fg"])
        s.map("TRadiobutton", background=[("active", t["bg"])],
              foreground=[("active", t["fg"])])
        s.configure("TButton", background=t["button"], foreground=t["fg"],
                    bordercolor=t["border"], padding=5)
        s.map("TButton", background=[("active", t["select_bg"])],
              foreground=[("active", t["select_fg"])])
        try:
            fam = tkfont.nametofont("TkDefaultFont").actual("family")
        except Exception:
            fam = "TkDefaultFont"
        try:
            pads = [int(float(x)) for x in
                    str(s.lookup("TButton", "padding")).replace("{", " ").replace("}", " ").split()]
        except Exception:
            pads = []
        vert = pads[1] if len(pads) >= 2 else (pads[0] if pads else 5)
        s.configure("Small.TButton", padding=(3, vert))
        s.configure("TPanedwindow", background=t["border"])
        s.configure("Sash", sashthickness=5, background=t["border"])
        s.configure("Treeview", background=t["field"], foreground=t["fg"],
                    fieldbackground=t["field"], borderwidth=0)
        s.map("Treeview",
              background=[("selected", t["select_bg"])],
              foreground=[("selected", t["select_fg"])])
        s.configure("Horizontal.TScale", background=t["bg"],
                    troughcolor=t["trough"], bordercolor=t["border"])
        for orient in ("Vertical", "Horizontal"):
            s.configure(f"{orient}.TScrollbar", background=t["button"],
                        troughcolor=t["trough"], bordercolor=t["trough"],
                        arrowcolor=t["fg"])
            s.map(f"{orient}.TScrollbar",
                  background=[("active", t["select_bg"])])

        self.canvas.configure(bg=t["field"])
        self.preview.configure(bg=t["preview"])
        self.apply_meta_style()
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.configure(bg=t["bg"])
        self.layout()

    def make_check_image(self, t, checked, size=16):
        k = 4
        S = size * k
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        border = t["accent"] if checked else "#8a8a8a"
        d.rectangle((k, k, S - k - 1, S - k - 1), fill=t["field"], outline=border, width=k)
        if checked:
            pts = [(S * 0.24, S * 0.52), (S * 0.43, S * 0.72), (S * 0.78, S * 0.30)]
            d.line(pts, fill=t["accent"], width=int(S * 0.11), joint="curve")
        res = getattr(Image, "Resampling", Image).LANCZOS
        return im.resize((size, size), res)

    def title_support(self):
        if not sys.platform.startswith("win"):
            return "이 운영체제에서는 제목표시줄 색을 바꿀 수 없습니다."
        try:
            build = sys.getwindowsversion().build
        except Exception:
            build = 0
        if build >= 22000:
            return "Windows 11: 제목표시줄 색과 글자색을 바꿀 수 있습니다."
        return "Windows 10: 색 변경은 지원되지 않고, 테마에 맞춰 밝게/어둡게만 적용됩니다."

    def show_window_smooth(self, win):
        win.update_idletasks()
        try:
            win.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.apply_title_colors(True, win)
        win.deiconify()
        win.update()
        self.apply_title_colors(True, win)
        win.lift()
        try:
            win.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def apply_title_colors(self, force=False, only=None):
        if not sys.platform.startswith("win"):
            return
        import ctypes

        def colorref(hexv):
            r, g, b = int(hexv[1:3], 16), int(hexv[3:5], 16), int(hexv[5:7], 16)
            return r | (g << 8) | (b << 16)

        def luminance(hexv):
            r, g, b = int(hexv[1:3], 16), int(hexv[3:5], 16), int(hexv[5:7], 16)
            return 0.299 * r + 0.587 * g + 0.114 * b

        st = self.settings
        cap, txt = st.get("title_color", ""), st.get("title_text_color", "")
        if cap:
            dark = luminance(cap) < 140
            capv = colorref(cap)
            textv = colorref(txt) if txt else colorref("#ffffff" if dark else "#000000")
        else:
            dark = st["theme"] == "dark"
            capv = 0xFFFFFFFF
            textv = colorref(txt) if txt else 0xFFFFFFFF
        wins = [self.root]
        try:
            wins += [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        except tk.TclError:
            pass
        if only is not None:
            wins = [only]
        try:
            self.root.update_idletasks()
            dwm = ctypes.windll.dwmapi
            user32 = ctypes.windll.user32
            applied = self.__dict__.setdefault("_title_applied", {})
            for w in wins:
                wid = w.winfo_id()
                hwnd = user32.GetParent(wid) or wid
                state = (1 if dark else 0, capv, textv)
                if not force and applied.get(hwnd) == state:
                    continue
                applied[hwnd] = state
                for attr, val, ctype in ((20, 1 if dark else 0, ctypes.c_int),
                                         (35, capv, ctypes.c_uint),
                                         (36, textv, ctypes.c_uint)):
                    v = ctype(val)
                    dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def apply_check_style(self, t):
        off = self.make_check_image(t, False)
        on = self.make_check_image(t, True)
        if self.check_imgs is None:
            a, b = ImageTk.PhotoImage(off), ImageTk.PhotoImage(on)
            self.check_imgs = (a, b)
            st = self.style
            st.element_create("Photo.Checkbutton.indicator", "image", str(a),
                              ("selected", str(b)), width=22, sticky="w")
            st.layout("TCheckbutton", [
                ("Checkbutton.padding", {"sticky": "nswe", "children": [
                    ("Photo.Checkbutton.indicator", {"side": "left", "sticky": ""}),
                    ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                        ("Checkbutton.label", {"sticky": "nswe"})]}),
                ]}),
            ])
        else:
            self.check_imgs[0].paste(off)
            self.check_imgs[1].paste(on)
