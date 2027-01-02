import os
import re
import copy
import json

from theme import (
    THEMES, THUMB_MIN, THUMB_MAX, THUMB_DEFAULT,
    SEL_BUTTON_LABELS, SEL_ORDER, STATUS_ITEMS,
)

SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_settings.json")
CHECKED_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_checked.json")
THUMB_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".photo_viewer_thumbs")
INDEX_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_index.json")
PINS_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_pins.json")


def load_checked():
    out = set()
    try:
        with open(CHECKED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for p in data:
            if not isinstance(p, str):
                continue
            if os.path.exists(p) or not os.path.isdir(os.path.dirname(p)) \
                    and not os.path.exists(os.path.dirname(p)):
                out.add(p)
    except Exception:
        pass
    return out

def save_checked(paths):
    try:
        with open(CHECKED_FILE, "w", encoding="utf-8") as f:
            json.dump(sorted(paths), f, ensure_ascii=False)
    except Exception:
        pass

DEFAULT_SETTINGS = {
    "editor_sections_open": {},
    "theme": "dark", "thumb_size": THUMB_DEFAULT,
    "last_folder": "", "last_file": "", "geometry": "1400x780+52+52", "sash": [306, 821, 1920],
    "show_meta": True, "meta_height": 254, "raw_develop": False, "maximized": True,
    "video_volume": 100, "skip_seconds": 5, "move_dest": "", "move_pairs": True,
    "confirm_drag_move": True,
    "sel_btn_order": list(SEL_ORDER), "sel_btn_hidden": ["fullscreen"],
    "title_color": "#373737", "title_text_color": "", "backup_dir": "원본저장폴더",
    "backup_keep": True, "double_zoom": 260, "search_page_size": 1500,
    "status_hidden": ["size", "name", "res", "time", "rot"],
    "meta_family": "", "meta_size": 9, "meta_bold": False,
    "meta_color": "", "meta_key_color": "",
}

def load_settings():
    data = copy.deepcopy(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("theme") in THEMES:
            data["theme"] = saved["theme"]
        sections = saved.get("editor_sections_open")
        if isinstance(sections, dict):
            data["editor_sections_open"] = {key: value for key, value in sections.items()
                                            if isinstance(key, str) and isinstance(value, bool)}
        size = int(saved.get("thumb_size", THUMB_DEFAULT))
        data["thumb_size"] = max(THUMB_MIN, min(THUMB_MAX, size))
        for key in ("last_folder", "last_file", "geometry"):
            if isinstance(saved.get(key), str):
                data[key] = saved[key]
        if isinstance(saved.get("show_meta"), bool):
            data["show_meta"] = saved["show_meta"]
        try:
            data["video_volume"] = max(0, min(100, int(saved.get("video_volume", DEFAULT_SETTINGS["video_volume"]))))
        except Exception:
            pass
        try:
            data["skip_seconds"] = max(1, min(600, int(saved.get("skip_seconds", DEFAULT_SETTINGS["skip_seconds"]))))
        except Exception:
            pass
        sh = saved.get("status_hidden")
        if isinstance(sh, list):
            data["status_hidden"] = [b for b in sh if b in STATUS_ITEMS]
        try:
            data["double_zoom"] = max(10, min(1000, int(saved.get("double_zoom", DEFAULT_SETTINGS["double_zoom"]))))
        except Exception:
            pass
        try:
            data["search_page_size"] = max(100, min(2000, int(saved.get("search_page_size", DEFAULT_SETTINGS["search_page_size"]))))
        except Exception:
            pass
        order = saved.get("sel_btn_order")
        if isinstance(order, list):
            clean = list(dict.fromkeys(b for b in order if b in SEL_BUTTON_LABELS))
            data["sel_btn_order"] = clean + [b for b in SEL_ORDER if b not in clean]
        hidden = saved.get("sel_btn_hidden")
        if isinstance(hidden, list):
            data["sel_btn_hidden"] = [b for b in hidden if b in SEL_BUTTON_LABELS]
        bd = saved.get("backup_dir")
        if isinstance(bd, str) and bd.strip() and not any(c in bd for c in '\\/:*?"<>|'):
            data["backup_dir"] = bd.strip()
        if isinstance(saved.get("move_dest"), str):
            data["move_dest"] = saved["move_dest"]
        if isinstance(saved.get("move_pairs"), bool):
            data["move_pairs"] = saved["move_pairs"]
        if isinstance(saved.get("backup_keep"), bool):
            data["backup_keep"] = saved["backup_keep"]
        if isinstance(saved.get("confirm_drag_move"), bool):
            data["confirm_drag_move"] = saved["confirm_drag_move"]
        if isinstance(saved.get("maximized"), bool):
            data["maximized"] = saved["maximized"]
        if isinstance(saved.get("raw_develop"), bool):
            data["raw_develop"] = saved["raw_develop"]
        if isinstance(saved.get("meta_family"), str):
            data["meta_family"] = saved["meta_family"]
        if isinstance(saved.get("meta_bold"), bool):
            data["meta_bold"] = saved["meta_bold"]
        try:
            data["meta_size"] = max(6, min(28, int(saved.get("meta_size", DEFAULT_SETTINGS["meta_size"]))))
            data["meta_height"] = max(80, min(2000, int(saved.get("meta_height", DEFAULT_SETTINGS["meta_height"]))))
        except Exception:
            pass
        for key in ("meta_color", "meta_key_color", "title_color", "title_text_color"):
            v = saved.get(key)
            if isinstance(v, str) and re.match(r"^#[0-9a-fA-F]{6}$", v):
                data[key] = v
        sash = saved.get("sash")
        if isinstance(sash, list) and len(sash) in (2, 3) and all(isinstance(v, int) for v in sash):
            data["sash"] = sash
    except Exception:
        pass
    return data

def save_settings(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_pins():
    """고정한 검색 목록 (검색어, 메모, 마지막 위치)"""
    out = []
    try:
        with open(PINS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for p in data if isinstance(data, list) else []:
            if not isinstance(p, dict) or not isinstance(p.get("id"), str) \
                    or not isinstance(p.get("query"), str):
                continue
            p["memo"] = p["memo"] if isinstance(p.get("memo"), str) else ""
            p["type"] = p["type"] if p.get("type") in ("all", "photo", "raw", "video") else "all"
            p["views"] = p["views"] if isinstance(p.get("views"), dict) else {}
            p["pages"] = p["pages"] if isinstance(p.get("pages"), dict) else {}
            p["created"] = p["created"] if isinstance(p.get("created"), str) else ""
            p["updated"] = p["updated"] if isinstance(p.get("updated"), str) else p["created"]
            out.append(p)
    except Exception:
        pass
    return out[:500]

def save_pins(pins):
    try:
        tmp = PINS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(pins, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PINS_FILE)
    except Exception:
        pass
