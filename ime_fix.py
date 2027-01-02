import sys
import tkinter as tk
import tkinter.font as tkfont

_ok = False
if sys.platform.startswith("win"):
    try:
        import ctypes
        from ctypes import wintypes

        class LOGFONTW(ctypes.Structure):
            _fields_ = [
                ("lfHeight", wintypes.LONG), ("lfWidth", wintypes.LONG),
                ("lfEscapement", wintypes.LONG), ("lfOrientation", wintypes.LONG),
                ("lfWeight", wintypes.LONG), ("lfItalic", wintypes.BYTE),
                ("lfUnderline", wintypes.BYTE), ("lfStrikeOut", wintypes.BYTE),
                ("lfCharSet", wintypes.BYTE), ("lfOutPrecision", wintypes.BYTE),
                ("lfClipPrecision", wintypes.BYTE), ("lfQuality", wintypes.BYTE),
                ("lfPitchAndFamily", wintypes.BYTE), ("lfFaceName", wintypes.WCHAR * 32),
            ]

        _user32 = ctypes.WinDLL("user32")
        _imm32 = ctypes.WinDLL("imm32")
        _user32.GetFocus.restype = wintypes.HWND
        _user32.GetAncestor.restype = wintypes.HWND
        _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        _imm32.ImmGetContext.restype = ctypes.c_void_p
        _imm32.ImmGetContext.argtypes = [wintypes.HWND]
        _imm32.ImmSetCompositionFontW.argtypes = [ctypes.c_void_p, ctypes.POINTER(LOGFONTW)]
        _imm32.ImmReleaseContext.argtypes = [wintypes.HWND, ctypes.c_void_p]
        _ok = True
    except Exception:
        _ok = False


def _logfont(w):
    """입력칸이 쓰는 글꼴을 윈도우 LOGFONT 로 바꿈 (글자 크기는 Tk 와 같은 픽셀 크기)"""
    try:
        spec = w.cget("font")
    except tk.TclError:
        spec = ""
    f = tkfont.Font(root=w, font=spec or "TkTextFont")
    a = f.actual()
    size = int(a.get("size", 9))
    if size < 0:
        height = size
    else:
        scaling = float(w.tk.call("tk", "scaling"))
        height = -max(1, int(round(size * scaling)))
    lf = LOGFONTW()
    lf.lfHeight = height
    lf.lfWeight = 700 if a.get("weight") == "bold" else 400
    lf.lfItalic = 1 if a.get("slant") == "italic" else 0
    lf.lfCharSet = 1
    lf.lfFaceName = str(a.get("family", ""))[:31]
    return lf


def apply_ime_font(w):
    """한글 등 조합 중인 글자(IME 미리보기)를 입력칸과 같은 글꼴·크기로 그리게 함"""
    if not _ok or not isinstance(w, tk.Misc):
        return
    lf = _logfont(w)
    wins = []
    focus = _user32.GetFocus()
    own = w.winfo_id()
    for h in (focus, own):
        if h:
            wins.append(h)
            root = _user32.GetAncestor(h, 2)
            if root:
                wins.append(root)
    done = set()
    for h in wins:
        key = int(h) if not isinstance(h, int) else h
        if key in done:
            continue
        done.add(key)
        himc = _imm32.ImmGetContext(h)
        if himc:
            try:
                _imm32.ImmSetCompositionFontW(himc, ctypes.byref(lf))
            finally:
                _imm32.ImmReleaseContext(h, himc)


def install(root):
    if not _ok:
        return

    def handler(e):
        try:
            apply_ime_font(e.widget)
        except Exception:
            pass

    def on_key(e):
        if e.keycode == 229:
            handler(e)

    for cls in ("TEntry", "Entry", "Text", "TCombobox", "TSpinbox", "Spinbox"):
        root.bind_class(cls, "<FocusIn>", handler, add="+")
        root.bind_class(cls, "<KeyPress>", on_key, add="+")
