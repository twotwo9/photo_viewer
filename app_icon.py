import os
import sys


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def set_app_id():
    """작업 표시줄에서 python 대신 이 프로그램의 아이콘으로 묶이게 함 (Windows)"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("knode.viewer")
    except Exception:
        pass


def apply_app_icon(root):
    """이후에 만들어지는 모든 창(설정, 진행 창 등)까지 같은 아이콘을 쓰도록 기본값으로 지정"""
    ico = resource_path("knode viewer.ico")
    png = resource_path("app_icon.png")
    if sys.platform.startswith("win") and os.path.exists(ico):
        try:
            root.iconbitmap(default=ico)
            return
        except Exception:
            pass
    if os.path.exists(png):
        try:
            import tkinter as tk
            img = tk.PhotoImage(file=png)
            root.iconphoto(True, img)
            root._app_icon_img = img
        except Exception:
            pass


def icon_for(win):
    """제목표시줄이 있는 창마다 같은 아이콘을 직접 지정 (Windows)"""
    if not sys.platform.startswith("win"):
        return
    ico = resource_path("knode viewer.ico")
    if os.path.exists(ico):
        try:
            win.iconbitmap(ico)
        except Exception:
            pass
