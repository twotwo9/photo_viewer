import os
import re
import sys
import shutil
import time
import json
import math
import queue
import string
import threading
from io import BytesIO
from datetime import datetime
import tkinter as tk
from tkinter import ttk, colorchooser, filedialog, messagebox
import tkinter.font as tkfont
from PIL import Image, ImageTk, ImageOps, ImageDraw, ImageStat, JpegImagePlugin

try:
    import rawpy
    HAS_RAWPY = True
except Exception:
    rawpy = None
    HAS_RAWPY = False

try:
    import vlc
    HAS_VLC = True
except Exception:
    vlc = None
    HAS_VLC = False

try:
    import cv2
    HAS_CV2 = True
except Exception:
    cv2 = None
    HAS_CV2 = False

try:
    import av
    HAS_AV = True
except Exception:
    av = None
    HAS_AV = False

try:
    from send2trash import send2trash
    HAS_TRASH = True
except Exception:
    send2trash = None
    HAS_TRASH = False

EXT = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff")
RAW_EXT = (
    ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf",
    ".orf", ".rw2", ".raw", ".rwl", ".dng", ".pef", ".srw", ".3fr", ".fff",
    ".iiq", ".erf", ".kdc", ".dcr", ".mef", ".mos", ".mrw", ".x3f",
)
VIDEO_EXT = (
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".webm", ".mpg", ".mpeg",
    ".3gp", ".mts", ".m2ts", ".ts", ".flv", ".vob", ".ogv",
)
EXT_ALL = EXT + (RAW_EXT if HAS_RAWPY else ()) + (VIDEO_EXT if HAS_VLC else ())
DUMMY = "__dummy__"
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_settings.json")
CHECKED_FILE = os.path.join(os.path.expanduser("~"), ".photo_viewer_checked.json")

THUMB_MIN, THUMB_MAX, THUMB_DEFAULT = 60, 300, 120
ZOOM_MIN = 0.1
PAN_MARGIN = 0.5
MAX_SCALE = 16.0
KEY_ZOOM_STEP = 1.15
DRAG_ZOOM_SPEED = 0.006

RESAMPLE = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR

SEL_BUTTON_LABELS = {
    "check_all": "전체 선택",
    "uncheck": "선택 해제",
    "move": "이동",
    "copy": "복사",
    "delete": "삭제",
    "rot_left": "\u27f2 왼쪽 회전",
    "rot_right": "\u27f3 오른쪽 회전",
    "rotsave": "회전 저장",
    "fullscreen": "전체화면",
}
SEL_BUTTON_TEXT = dict(SEL_BUTTON_LABELS, rot_left="\u27f2", rot_right="\u27f3")
SEL_ORDER = list(SEL_BUTTON_LABELS)
STATUS_ITEMS = {
    "name": "파일 이름",
    "res": "해상도 (가로x세로)",
    "size": "파일 크기",
    "zoom": "확대 비율",
    "rot": "회전 각도 (회전한 경우)",
}

THEMES = {
    "light": {
        "bg": "#f0f0f0", "fg": "#000000", "field": "#ffffff",
        "select_bg": "#3399ff", "select_fg": "#ffffff",
        "preview": "#e6e6e6", "trough": "#e0e0e0", "button": "#e1e1e1",
        "border": "#b5b5b5", "accent": "#0b5cad", "line": "#9a9a9a", "cell_line": "#c4c4c4",
    },
    "dark": {
        "bg": "#1e1e1e", "fg": "#e0e0e0", "field": "#252526",
        "select_bg": "#094771", "select_fg": "#ffffff",
        "preview": "#000000", "trough": "#2b2b2b", "button": "#333333",
        "border": "#3c3c3c", "accent": "#6cb6ff", "line": "#5a5a5a", "cell_line": "#55555a",
    },
}


def is_raw(path):
    return path.lower().endswith(RAW_EXT)


def _thumb_to_image(th, raw, draft=None):
    if th.format == rawpy.ThumbFormat.JPEG:
        im = Image.open(BytesIO(th.data))
        if draft:
            im.draft("RGB", draft)
        im.load()
    else:
        im = Image.fromarray(th.data)
    if im.getexif().get(274):
        im = ImageOps.exif_transpose(im)
    else:
        tr = getattr(Image, "Transpose", Image)
        rot = {3: tr.ROTATE_180, 5: tr.ROTATE_90, 6: tr.ROTATE_270}
        flip = raw.sizes.flip
        if flip in rot:
            im = im.transpose(rot[flip])
    return im if im.mode == "RGB" else im.convert("RGB")


def load_raw_thumb(path, size):
    with rawpy.imread(path) as raw:
        try:
            im = _thumb_to_image(raw.extract_thumb(), raw, draft=(size * 2, size * 2))
        except Exception:
            im = Image.fromarray(raw.postprocess(use_camera_wb=True, half_size=True))
    im.thumbnail((size, size))
    return im


def load_raw_image(path, develop):
    with rawpy.imread(path) as raw:
        if not develop:
            try:
                im = _thumb_to_image(raw.extract_thumb(), raw)
                if max(im.size) >= 1200:
                    return im
            except Exception:
                pass
        return Image.fromarray(raw.postprocess(use_camera_wb=True, half_size=not develop))


def _exif_parts(exif):
    try:
        sub = exif.get_ifd(0x8769)
    except Exception:
        sub = {}
    try:
        gps = exif.get_ifd(0x8825)
    except Exception:
        gps = {}
    return sub, gps


def _raw_info(path):
    dims = None
    cands = []
    fmt = "RAW (" + os.path.splitext(path)[1][1:].upper() + ")"
    if HAS_RAWPY:
        try:
            with rawpy.imread(path) as raw:
                sz = raw.sizes
                w, h = sz.width, sz.height
                if sz.flip in (5, 6):
                    w, h = h, w
                dims = (w, h)
                try:
                    th = raw.extract_thumb()
                    if th.format == rawpy.ThumbFormat.JPEG:
                        with Image.open(BytesIO(th.data)) as ti:
                            ex = ti.getexif()
                            sub, gps = _exif_parts(ex)
                            cands.append((ex, sub, gps))
                except Exception:
                    pass
        except Exception:
            pass
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            sub, gps = _exif_parts(ex)
            cands.append((ex, sub, gps))
    except Exception:
        pass
    if not cands and dims is None:
        return None
    chosen = None
    for c in cands:
        if c[0].get(271) or c[1].get(33434):
            chosen = c
            break
    if chosen is None:
        chosen = cands[0] if cands else (Image.Exif(), {}, {})
    return dims, fmt, chosen[0], chosen[1], chosen[2]


def is_video(path):
    return path.lower().endswith(VIDEO_EXT)


def fmt_ms(ms):
    sec = max(0, int(ms // 1000))
    h, rem = divmod(sec, 3600)
    m, sc = divmod(rem, 60)
    return f"{h}:{m:02d}:{sc:02d}" if h else f"{m}:{sc:02d}"


def _first_video_frame(path):
    if HAS_CV2:
        cap = cv2.VideoCapture(path)
        try:
            best = None
            for _ in range(60):
                ok, frame = cap.read()
                if not ok:
                    break
                if best is None:
                    best = frame
                if frame.mean() > 12:
                    best = frame
                    break
            if best is not None:
                return Image.fromarray(cv2.cvtColor(best, cv2.COLOR_BGR2RGB))
        except Exception:
            pass
        finally:
            cap.release()
    if HAS_AV:
        try:
            with av.open(path) as container:
                best = None
                for i, fr in enumerate(container.decode(video=0)):
                    im = fr.to_image()
                    if best is None:
                        best = im
                    if ImageStat.Stat(im.convert("L").resize((32, 32))).mean[0] > 12:
                        best = im
                        break
                    if i >= 60:
                        break
                return best
        except Exception:
            pass
    return None


def load_video_thumb(path, size):
    im = _first_video_frame(path)
    if im is None:
        im = Image.new("RGB", (size, int(size * 0.75)), (45, 45, 45))
    im.thumbnail((size, size))
    w, h = im.size
    r = max(10, min(w, h) // 6)
    cx, cy = w // 2, h // 2
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 150))
    t = r // 2
    d.polygon([(cx - t // 2, cy - t), (cx - t // 2, cy + t), (cx + t, cy)],
              fill=(255, 255, 255, 230))
    return Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")


def _video_info(path):
    rows = []
    if not HAS_CV2:
        if HAS_AV:
            try:
                with av.open(path) as c:
                    vs = c.streams.video[0]
                    rows.append(("해상도", f"{vs.codec_context.width} x {vs.codec_context.height}"))
                    if vs.average_rate:
                        rows.append(("프레임", f"{float(vs.average_rate):.2f} fps"))
                    if c.duration:
                        rows.append(("재생시간", fmt_ms(c.duration / 1000)))
            except Exception:
                pass
        return rows
    cap = cv2.VideoCapture(path)
    try:
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if w and h:
            rows.append(("해상도", f"{w} x {h}"))
        if fps and fps > 0:
            rows.append(("프레임", f"{fps:.2f} fps"))
            if n and n > 0:
                rows.append(("재생시간", fmt_ms(n / fps * 1000)))
    except Exception:
        pass
    finally:
        cap.release()
    return rows


def unique_dest(dest_dir, name):
    base, ext = os.path.splitext(name)
    cand = os.path.join(dest_dir, name)
    n = 1
    while os.path.exists(cand):
        cand = os.path.join(dest_dir, f"{base} ({n}){ext}")
        n += 1
    return cand


def pair_files(paths):
    out = list(paths)
    seen = set(paths)
    exts = EXT + RAW_EXT + (".xmp",)
    cache = {}
    for p in paths:
        d, name = os.path.split(p)
        stem = os.path.splitext(name)[0].lower()
        if d not in cache:
            try:
                cache[d] = os.listdir(d)
            except Exception:
                cache[d] = []
        for n in cache[d]:
            q = os.path.join(d, n)
            if q in seen:
                continue
            if os.path.splitext(n)[0].lower() == stem and n.lower().endswith(exts):
                out.append(q)
                seen.add(q)
    return out


def run_fileop(op, items, dest, cancel, q):
    done, errors = [], []
    for i, src in enumerate(items):
        if cancel.is_set():
            break
        q.put(("progress", i, len(items), os.path.basename(src)))
        try:
            if not os.path.exists(src):
                raise FileNotFoundError("파일을 찾을 수 없습니다")
            target = unique_dest(dest, os.path.basename(src)) if dest else None
            for attempt in range(5):
                try:
                    if op == "move":
                        shutil.move(src, target)
                    elif op == "copy":
                        shutil.copy2(src, target)
                    elif HAS_TRASH:
                        send2trash(os.path.abspath(src))
                    else:
                        os.remove(src)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.2)
            done.append(src)
        except Exception as e:
            errors.append((os.path.basename(src), str(e)))
    q.put(("done", op, done, errors, cancel.is_set()))


def rotate_img(im, ang):
    tr = getattr(Image, "Transpose", Image)
    table = {90: tr.ROTATE_270, 180: tr.ROTATE_180, 270: tr.ROTATE_90}
    return im.transpose(table[ang]) if ang in table else im


def save_rotated_file(path, ang, sub):
    folder = os.path.dirname(path)
    name = os.path.basename(path)
    backup_dir = os.path.join(folder, sub)
    os.makedirs(backup_dir, exist_ok=True)
    tmp = os.path.join(folder, f".{name}.rot_tmp")
    try:
        with Image.open(path) as src:
            fmt = src.format
            if fmt == "GIF" and getattr(src, "n_frames", 1) > 1:
                raise ValueError("움직이는 GIF는 지원하지 않습니다")
            exif = src.getexif()
            info = dict(src.info)
            quant = getattr(src, "quantization", None)
            sampling = None
            if fmt == "JPEG":
                try:
                    sampling = JpegImagePlugin.get_sampling(src)
                except Exception:
                    sampling = None
            up = ImageOps.exif_transpose(src)
            up.load()
            rot = rotate_img(up, ang)
        if fmt == "JPEG" and rot.mode not in ("RGB", "L", "CMYK"):
            rot = rot.convert("RGB")
        kw = {}
        if info.get("icc_profile"):
            kw["icc_profile"] = info["icc_profile"]
        if fmt in ("JPEG", "PNG", "WEBP"):
            try:
                exif[274] = 1
                kw["exif"] = exif.tobytes()
            except Exception:
                pass
        if fmt == "JPEG":
            kw["quality"] = 95
            if quant:
                kw["qtables"] = quant
            if sampling is not None and sampling >= 0:
                kw["subsampling"] = sampling
        elif fmt == "WEBP":
            kw["quality"] = 95
        try:
            rot.save(tmp, format=fmt, **kw)
        except Exception:
            kw.pop("qtables", None)
            kw.pop("subsampling", None)
            kw.pop("exif", None)
            rot.save(tmp, format=fmt, **kw)

        backup = os.path.join(backup_dir, name)
        moved = False
        if not os.path.exists(backup):
            for attempt in range(5):
                try:
                    shutil.move(path, backup)
                    moved = True
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.2)
        try:
            os.replace(tmp, path)
        except Exception:
            if moved:
                shutil.move(backup, path)
            raise
        try:
            st = os.stat(backup)
            os.utime(path, (st.st_atime, st.st_mtime))
        except Exception:
            pass
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def run_rotsave(items, sub, cancel, q):
    done, errors = [], []
    for i, (path, ang) in enumerate(items):
        if cancel.is_set():
            break
        q.put(("progress", i, len(items), os.path.basename(path)))
        try:
            save_rotated_file(path, ang, sub)
            done.append(path)
        except Exception as e:
            errors.append((os.path.basename(path), str(e)))
    q.put(("done", "rotsave", done, errors, cancel.is_set()))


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


def _clean(v):
    return str(v).replace("\x00", "").strip()


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def _dms_to_deg(v, ref):
    try:
        d, m, sec = [float(x) for x in v]
        deg = d + m / 60 + sec / 3600
        if str(ref).upper() in ("S", "W"):
            deg = -deg
        return deg
    except Exception:
        return None


def get_metadata(path):
    rows = []
    try:
        st = os.stat(path)
        size = st.st_size
        size_txt = f"{size / 1024:,.0f} KB" if size < 1024 * 1024 else f"{size / 1024 / 1024:.2f} MB"
        rows.append(("파일명", os.path.basename(path)))
        rows.append(("용량", size_txt))
        rows.append(("수정일", datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    except Exception:
        rows.append(("파일명", os.path.basename(path)))
    if is_video(path):
        rows.extend(_video_info(path))
        return rows
    try:
        if is_raw(path):
            info = _raw_info(path)
            if info is None:
                return rows
            dims, fmt, exif, sub, gps = info
            if dims:
                rows.append(("해상도", f"{dims[0]} x {dims[1]} ({dims[0] * dims[1] / 1e6:.1f} MP)"))
            rows.append(("형식", fmt))
        else:
            with Image.open(path) as im:
                w, h = im.size
                rows.append(("해상도", f"{w} x {h} ({w * h / 1e6:.1f} MP)"))
                rows.append(("형식", f"{im.format} / {im.mode}"))
                exif = im.getexif()
                sub, gps = _exif_parts(exif)
    except Exception:
        return rows

    def add(label, val):
        if val not in (None, ""):
            rows.append((label, val))

    try:
        make, model = _clean(exif.get(271, "")), _clean(exif.get(272, ""))
        cam = model if (make and model.startswith(make)) else f"{make} {model}".strip()
        add("카메라", cam or None)
        add("렌즈", _clean(sub.get(42036, "")) or None)
        dt = _clean(sub.get(36867) or exif.get(306) or "")
        if len(dt) >= 19:
            dt = dt[:10].replace(":", "-") + dt[10:]
        add("촬영일시", dt or None)

        t = _num(sub.get(33434))
        if t:
            add("노출시간", f"1/{round(1 / t)}초" if t < 1 else f"{t:g}초")
        f = _num(sub.get(33437))
        if f:
            add("조리개", f"f/{f:.1f}")
        iso = sub.get(34855)
        if isinstance(iso, (tuple, list)) and iso:
            iso = iso[0]
        add("ISO", str(iso) if iso else None)
        fl = _num(sub.get(37386))
        if fl:
            txt = f"{fl:.0f}mm"
            f35 = _num(sub.get(41989))
            if f35:
                txt += f" (35mm 환산 {f35:.0f}mm)"
            add("초점거리", txt)
        ev = _num(sub.get(37380))
        if ev is not None and sub.get(37380) is not None:
            add("노출보정", f"{ev:+.1f} EV")
        flash = sub.get(37385)
        if flash is not None:
            add("플래시", "사용" if int(flash) & 1 else "미사용")
        add("소프트웨어", _clean(exif.get(305, "")) or None)

        lat = _dms_to_deg(gps.get(2), gps.get(1)) if gps.get(2) else None
        lon = _dms_to_deg(gps.get(4), gps.get(3)) if gps.get(4) else None
        if lat is not None and lon is not None:
            add("GPS", f"{lat:.6f}, {lon:.6f}")
            alt = _num(gps.get(6))
            if alt is not None:
                add("고도", f"{alt:.0f} m")
    except Exception:
        pass
    return rows


def load_settings():
    data = {
        "theme": "light", "thumb_size": THUMB_DEFAULT,
        "last_folder": "", "last_file": "", "geometry": "", "sash": [],
        "show_meta": False, "meta_height": 260, "raw_develop": False, "maximized": False, "video_volume": 70, "skip_seconds": 10, "move_dest": "", "move_pairs": False,
        "sel_btn_order": list(SEL_ORDER), "sel_btn_hidden": [],
        "title_color": "", "title_text_color": "", "backup_dir": "원본", "double_zoom": 50, "status_hidden": [],
        "meta_family": "", "meta_size": 9, "meta_bold": False,
        "meta_color": "", "meta_key_color": "",
    }
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("theme") in THEMES:
            data["theme"] = saved["theme"]
        size = int(saved.get("thumb_size", THUMB_DEFAULT))
        data["thumb_size"] = max(THUMB_MIN, min(THUMB_MAX, size))
        for key in ("last_folder", "last_file", "geometry"):
            if isinstance(saved.get(key), str):
                data[key] = saved[key]
        if isinstance(saved.get("show_meta"), bool):
            data["show_meta"] = saved["show_meta"]
        try:
            data["video_volume"] = max(0, min(100, int(saved.get("video_volume", 70))))
        except Exception:
            pass
        try:
            data["skip_seconds"] = max(1, min(600, int(saved.get("skip_seconds", 10))))
        except Exception:
            pass
        sh = saved.get("status_hidden")
        if isinstance(sh, list):
            data["status_hidden"] = [b for b in sh if b in STATUS_ITEMS]
        try:
            data["double_zoom"] = max(10, min(1000, int(saved.get("double_zoom", 50))))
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
        if isinstance(saved.get("maximized"), bool):
            data["maximized"] = saved["maximized"]
        if isinstance(saved.get("raw_develop"), bool):
            data["raw_develop"] = saved["raw_develop"]
        if isinstance(saved.get("meta_family"), str):
            data["meta_family"] = saved["meta_family"]
        if isinstance(saved.get("meta_bold"), bool):
            data["meta_bold"] = saved["meta_bold"]
        try:
            data["meta_size"] = max(6, min(28, int(saved.get("meta_size", 9))))
            data["meta_height"] = max(80, min(2000, int(saved.get("meta_height", 260))))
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


class Viewer:
    def __init__(self, root):
        self.root = root
        root.title("사진 뷰어")

        self.settings = load_settings()
        self.restore_geometry()

        self.img = None
        self.photo = None
        self.cur = None
        self.cur_folder = None
        self.pending_file = None
        self.files = []
        self.resize_job = None
        self.settings_win = None
        self.size_job = None

        # 미리보기 확대/이동 상태
        self.zoom = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.cur_scale = 1.0
        self.last_xy = (0, 0)
        self.space_down = False
        self.space_job = None
        self.panning = False
        self.cache = None
        self.render_job = None
        self.ui_save_job = None
        self.check_imgs = None
        self.checked = load_checked()
        self.checked_job = None
        self.anchor = None
        self.fileop_q = queue.Queue()
        self.fileop_win = None
        self.fileop_label = None
        self.fileop_bar = None
        self.last_click_toggle = 0.0
        self.click_job = None
        self.rdown = False
        self.rotations = {}
        self.base_img = None
        self.thumb_src = {}
        self.ui_ready = False
        self.meta_ready = False
        self.video_mode = False
        self.fullscreen = False
        self.fs_job = None
        self.fs_last_pos = None
        self.fs_last_move = 0.0
        self.vlc_instance = None
        self.vlc_player = None
        self.video_job = None
        self.seeking = False
        self.space_held = False
        self.load_token = 0
        self.raw_job = None
        self.raw_q = queue.Queue()

        # 썸네일 관련 상태
        self.gen = 0
        self.q = queue.Queue()
        self.thumb_photos = {}
        self.items = {}
        self.sel = -1
        self.cols = 1
        self.cell_w = self.cell_h = 0
        self.relayout_job = None

        self.style = ttk.Style(root)
        self.style.theme_use("clam")

        self.top_line = tk.Frame(root, height=1, bd=0, highlightthickness=0)
        self.top_line.pack(side="top", fill="x")
        self.pw = ttk.PanedWindow(root, orient="horizontal")
        self.pw.pack(fill="both", expand=True)

        # 왼쪽: 폴더 트리
        left = ttk.Frame(self.pw)
        self.left_pw = ttk.PanedWindow(left, orient="vertical")
        self.left_pw.pack(fill="both", expand=True)
        self.tree_box = ttk.Frame(self.left_pw)
        self.tree = ttk.Treeview(self.tree_box, show="tree", selectmode="browse")
        ys = ttk.Scrollbar(self.tree_box, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(self.tree_box, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree_box.pack(fill="both", expand=True)
        self.left_pw.add(self.tree_box, weight=1)

        self.meta_frame = ttk.Frame(self.left_pw)
        ttk.Label(self.meta_frame, text="메타정보").pack(anchor="w", padx=4, pady=(6, 2))
        self.meta_text = tk.Text(
            self.meta_frame, height=4, wrap="word", borderwidth=0,
            highlightthickness=0, state="disabled", cursor="arrow",
            font=("TkDefaultFont", 9), padx=6, pady=4,
        )
        self.meta_text.pack(fill="both", expand=True)
        self.pane_left = left
        self.pw.add(left, weight=0)

        # 가운데: 썸네일 영역
        mid = ttk.Frame(self.pw)
        self.canvas = tk.Canvas(
            mid, highlightthickness=0, borderwidth=0, yscrollincrement=40
        )
        ys2 = ttk.Scrollbar(mid, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=ys2.set)
        ys2.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.pane_mid = mid
        self.pw.add(mid, weight=0)

        # 오른쪽: 미리보기 (캔버스)
        right = ttk.Frame(self.pw)
        self.preview = tk.Canvas(right, highlightthickness=0, borderwidth=0)
        self.preview.pack(fill="both", expand=True)
        self.prev_item = self.preview.create_image(0, 0, anchor="nw")
        self.bottom_bar = ttk.Frame(right)
        self.bottom_bar.pack(fill="x")
        self.check_label = ttk.Label(self.bottom_bar, text=f"체크 {len(self.checked)}장")
        self.check_label.pack(side="left", padx=(6, 2), pady=2)
        self.sel_btn_frame = ttk.Frame(self.bottom_bar)
        self.sel_btn_frame.pack(side="left")
        self.build_sel_buttons()
        self.btn_settings = ttk.Button(
            self.bottom_bar, text="\u2699 설정", command=self.open_settings,
            takefocus=False,
        )
        self.btn_settings.pack(side="right", padx=(4, 2), pady=2)
        self.status = ttk.Label(self.bottom_bar, text="폴더를 선택하세요", anchor="e")
        self.status.pack(side="left", fill="x", expand=True, padx=6)

        # 동영상 재생 화면 (동영상 선택 시 미리보기 대신 표시)
        self.video_frame = ttk.Frame(right)
        self.video_screen = tk.Frame(self.video_frame, bg="black")
        self.video_screen.pack(fill="both", expand=True)
        self.video_screen.bind("<Button-3>", self.on_video_click)
        if sys.platform == "darwin":
            self.video_screen.bind("<Button-2>", self.on_video_click)
        ctrl = ttk.Frame(self.video_frame)
        ctrl.pack(fill="x")
        self.video_ctrl = ctrl
        skip = self.settings["skip_seconds"]
        self.btn_back = ttk.Button(ctrl, text=f"\u23ea {skip}초", width=7, takefocus=False,
                                   command=lambda: self.video_skip(-1))
        self.btn_back.pack(side="left", padx=(4, 0), pady=4)
        self.btn_play = ttk.Button(ctrl, text="\u23f8", width=4, takefocus=False,
                                   command=self.video_toggle)
        self.btn_play.pack(side="left", padx=4, pady=4)
        self.btn_fwd = ttk.Button(ctrl, text=f"{skip}초 \u23e9", width=7, takefocus=False,
                                  command=lambda: self.video_skip(1))
        self.btn_fwd.pack(side="left", padx=(0, 4), pady=4)
        self.video_scale = ttk.Scale(ctrl, from_=0, to=1000, orient="horizontal")
        self.video_scale.pack(side="left", fill="x", expand=True, padx=6)
        self.video_scale.bind("<ButtonPress-1>", lambda e: setattr(self, "seeking", True))
        self.video_scale.bind("<ButtonRelease-1>", self.video_seek_release)
        self.video_time = ttk.Label(ctrl, text="0:00 / 0:00", width=14, anchor="e")
        self.video_time.pack(side="left", padx=4)
        ttk.Label(ctrl, text="\U0001f50a").pack(side="left", padx=(8, 0))
        self.video_vol = ttk.Scale(ctrl, from_=0, to=100, orient="horizontal",
                                   length=90, command=self.on_volume)
        self.video_vol.set(self.settings["video_volume"])
        self.video_vol.pack(side="left", padx=(2, 6))
        self.pw.add(right, weight=1)

        self.tree.bind("<<TreeviewOpen>>", self.on_open)
        self.tree.bind("<<TreeviewSelect>>", self.on_folder_select)

        self.preview.bind("<Configure>", self.on_resize)
        self.preview.bind("<ButtonPress-1>", self.on_zoom_press)
        self.preview.bind("<B1-Motion>", self.on_zoom_drag)
        self.preview.bind("<ButtonRelease-1>", self.on_pan_release)
        self.preview.bind("<Double-Button-1>", self.on_double_click)
        for b in (2, 3):
            self.preview.bind(f"<ButtonPress-{b}>", self.on_pan_press)
            self.preview.bind(f"<B{b}-Motion>", self.on_pan_drag)
            self.preview.bind(f"<ButtonRelease-{b}>", self.on_pan_release)

        # 키보드 확대/축소
        for key in ("<minus>", "<KP_Subtract>"):
            root.bind(key, lambda e: self.zoom_by(1 / KEY_ZOOM_STEP))
        for key in ("<equal>", "<plus>", "<KP_Add>"):
            root.bind(key, lambda e: self.zoom_by(KEY_ZOOM_STEP))
        root.bind("<Key-0>", lambda e: self.reset_view())
        root.bind("<Control-s>", lambda e: self.begin_rotsave())
        root.bind("<Map>", lambda e: e.widget is root and root.after(80, self.apply_title_colors))
        root.bind("<F11>", lambda e: self.toggle_fullscreen())
        root.bind("<Return>", lambda e: self.toggle_fullscreen())
        root.bind("<KP_Enter>", lambda e: self.toggle_fullscreen())
        root.bind("<Key-f>", lambda e: self.toggle_fullscreen())
        root.bind("<Key-F>", lambda e: self.toggle_fullscreen())
        root.bind("<Escape>", lambda e: self.exit_fullscreen())
        for key, fn in (("<Left>", lambda: self.on_arrow(-1)),
                        ("<Right>", lambda: self.on_arrow(1)),
                        ("<Up>", lambda: self.move(-1)),
                        ("<Down>", lambda: self.move(1))):
            root.bind(key, lambda e, f=fn: f() if self.fullscreen else None)
        for key, step in (("<Key-r>", 90), ("<Key-R>", -90),
                          ("<bracketright>", 90), ("<bracketleft>", -90)):
            root.bind(key, lambda e, st=step: self.rotate_view(st))
        root.bind("<KeyPress-space>", self.on_space_down)
        root.bind("<KeyRelease-space>", self.on_space_up)

        self.canvas.bind("<Configure>", self.on_canvas_resize)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Enter>", self.bind_wheel)
        self.canvas.bind("<Leave>", self.unbind_wheel)
        for key, fn in (
            ("<Left>", lambda e: self.on_arrow(-1)),
            ("<Right>", lambda e: self.on_arrow(1)),
            ("<Up>", lambda e: self.move(-self.cols)),
            ("<Down>", lambda e: self.move(self.cols)),
            ("<Home>", lambda e: self.select(0)),
            ("<End>", lambda e: self.select(len(self.files) - 1)),
        ):
            self.canvas.bind(key, lambda e, f=fn: (f(e), "break")[1])
        self.canvas.bind("<Button-3>", self.on_canvas_rclick)
        if sys.platform == "darwin":
            self.canvas.bind("<Button-2>", self.on_canvas_rclick)
        self.canvas.bind("<Key-c>", lambda e: (self.toggle_check(self.sel), "break")[1])
        self.canvas.bind("<Control-a>", lambda e: (self.check_all(), "break")[1])
        self.canvas.bind("<Control-d>", lambda e: (self.uncheck_all(), "break")[1])

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        for key, sign in (("<Shift-Left>", -1), ("<Shift-Right>", 1)):
            self.canvas.bind(key, lambda e, sg=sign: (self.on_shift_arrow(sg), "break")[1])
            root.bind(key, lambda e, sg=sign: self.on_shift_arrow(sg))
        root.bind("<Configure>", self.on_root_configure, add="+")
        self.pw.bind("<ButtonRelease-1>", self.schedule_ui_save, add="+")
        self.left_pw.bind("<ButtonRelease-1>", self.schedule_ui_save, add="+")

        self.apply_theme(self.settings["theme"])
        self.apply_meta_visibility()
        self.load_roots()
        self.root.after(30, self.poll_thumbs)
        self.root.after(250, self.apply_title_colors)
        self.root.after(150, self.init_sashes)
        self.root.after(300, self.restore_last)

    # ---------- 위치 기억 ----------
    def restore_geometry(self):
        self.normal_geometry = self.settings.get("geometry", "")
        geo = self.normal_geometry
        m = re.match(r"^(\d+)x(\d+)(.*)$", geo or "")
        nums = re.findall(r"-?\d+", m[3]) if m else []
        if not m:
            self.root.geometry("1400x780")
        else:
            w, h = int(m[1]), int(m[2])
            if len(nums) == 2:
                x, y = int(nums[0]), int(nums[1])
                vw = self.root.winfo_vrootwidth() or self.root.winfo_screenwidth()
                vh = self.root.winfo_vrootheight() or self.root.winfo_screenheight()
                if -w + 100 <= x <= vw - 100 and -50 <= y <= vh - 100:
                    self.root.geometry(f"{w}x{h}+{x}+{y}")
                else:
                    self.root.geometry(f"{w}x{h}")
            else:
                self.root.geometry(f"{w}x{h}")
        if self.settings.get("maximized"):
            self.root.after(10, self.apply_maximized)

    def apply_maximized(self):
        try:
            self.root.state("zoomed")
        except tk.TclError:
            try:
                self.root.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def is_maximized(self):
        try:
            if self.root.state() == "zoomed":
                return True
        except tk.TclError:
            pass
        try:
            return bool(self.root.attributes("-zoomed"))
        except tk.TclError:
            return False

    def init_sashes(self, tries=0):
        width = self.pw.winfo_width()
        if width < 600:
            if tries < 40:
                self.root.after(100, lambda: self.init_sashes(tries + 1))
            else:
                self.ui_ready = True
            return
        p0, p1 = 240, 720
        sash = self.settings.get("sash")
        if sash:
            p0, p1 = sash[0], sash[1]
            if len(sash) == 3 and sash[2] > 0:
                ratio = width / sash[2]
                p0, p1 = int(p0 * ratio), int(p1 * ratio)
        p0 = max(120, min(p0, width - 500))
        p1 = max(p0 + 150, min(p1, width - 200))
        ok = False
        try:
            for _ in range(2):
                self.pw.sashpos(0, p0)
                self.pw.sashpos(1, p1)
            ok = (abs(int(self.pw.sashpos(0)) - p0) <= 3
                  and abs(int(self.pw.sashpos(1)) - p1) <= 3)
        except Exception:
            ok = False
        if not ok and tries < 40:
            self.root.after(100, lambda: self.init_sashes(tries + 1))
            return
        self.ui_ready = True

    def restore_last(self):
        folder = self.settings.get("last_folder")
        if not folder or not os.path.isdir(folder):
            return
        node = self.reveal(folder)
        if node:
            self.pending_file = self.settings.get("last_file") or None
            self.tree.selection_set(node)
            self.tree.focus(node)
            self.tree.see(node)

    def reveal(self, path):
        norm = os.path.normcase(os.path.abspath(path))
        best = None
        for node in self.tree.get_children(""):
            rp = self.path_of(node)
            if not rp:
                continue
            nrp = os.path.normcase(os.path.abspath(rp))
            prefix = nrp.rstrip("\\/") + os.sep
            if norm == nrp or (norm + os.sep).startswith(prefix):
                if best is None or len(rp) > len(best[1]):
                    best = (node, rp)
        if not best:
            return None
        node, rp = best
        try:
            rel = os.path.relpath(path, rp)
        except ValueError:
            return None
        parts = [] if rel == "." else rel.split(os.sep)
        for part in parts:
            self.ensure_loaded(node)
            self.tree.item(node, open=True)
            found = None
            for ch in self.tree.get_children(node):
                if os.path.normcase(self.tree.item(ch, "text")) == os.path.normcase(part):
                    found = ch
                    break
            if not found:
                return None
            node = found
        return node

    def on_root_configure(self, e):
        if e.widget is self.root:
            if not self.is_maximized() and self.root.state() == "normal":
                self.normal_geometry = self.root.geometry()
            self.schedule_ui_save()

    def schedule_ui_save(self, *_):
        if not self.ui_ready:
            return
        if self.ui_save_job:
            self.root.after_cancel(self.ui_save_job)
        self.ui_save_job = self.root.after(800, self.save_ui_state)

    def collect_ui_state(self):
        st = self.settings
        if self.fullscreen:
            st["last_folder"] = self.cur_folder or st.get("last_folder", "")
            st["last_file"] = self.cur or st.get("last_file", "")
            return
        try:
            maximized = self.is_maximized()
            if not maximized and self.root.state() == "normal":
                self.normal_geometry = self.root.geometry()
            st["maximized"] = maximized
            if self.normal_geometry:
                st["geometry"] = self.normal_geometry
        except Exception:
            pass
        st["last_folder"] = self.cur_folder or st.get("last_folder", "")
        st["last_file"] = self.cur or st.get("last_file", "")
        try:
            if self.ui_ready:
                st["sash"] = [int(self.pw.sashpos(0)), int(self.pw.sashpos(1)),
                              int(self.pw.winfo_width())]
        except Exception:
            pass
        try:
            if (self.meta_ready and st["show_meta"]
                    and str(self.meta_frame) in self.left_pw.panes()):
                total = self.left_pw.winfo_height()
                if total > 200:
                    mh = total - int(self.left_pw.sashpos(0))
                    st["meta_height"] = max(80, min(total - 80, mh))
        except Exception:
            pass

    def save_ui_state(self):
        self.ui_save_job = None
        self.collect_ui_state()
        save_settings(self.settings)

    def on_close(self):
        if self.fullscreen:
            self.exit_fullscreen()
        self.collect_ui_state()
        save_settings(self.settings)
        save_checked(self.checked)
        self.stop_video()
        self.gen += 1
        self.root.destroy()

    # ---------- 테마 ----------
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

    def apply_title_colors(self):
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
        try:
            self.root.update_idletasks()
            dwm = ctypes.windll.dwmapi
            user32 = ctypes.windll.user32
            for w in wins:
                wid = w.winfo_id()
                hwnd = user32.GetParent(wid) or wid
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

    # ---------- 설정 창 ----------
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.lift()
            return
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title("설정")
        win.geometry("440x590")
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(bg=THEMES[self.settings["theme"]]["bg"])
        st = self.settings

        def close_win():
            win.destroy()
            self.root.focus_set()

        win.protocol("WM_DELETE_WINDOW", close_win)
        win.after(80, self.apply_title_colors)
        win.after(300, self.apply_title_colors)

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

        brow = ttk.Frame(frame)
        brow.pack(fill="x", pady=(10, 0))
        ttk.Label(brow, text="회전 저장 시 원본 보관 폴더 이름").pack(side="left")
        bvar = tk.StringVar(value=st["backup_dir"])
        bent = ttk.Entry(brow, textvariable=bvar, width=12)
        bent.pack(side="left", padx=8)

        def on_backup(_=None):
            v = bvar.get().strip()
            if not v or any(c in v for c in '\\/:*?"<>|'):
                v = "원본"
            bvar.set(v)
            st["backup_dir"] = v
            save_settings(st)

        bent.bind("<Return>", on_backup)
        bent.bind("<FocusOut>", on_backup)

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
            text="RAW 지원: 사용 가능" if HAS_RAWPY else "RAW 지원 안 됨: pip install rawpy 필요",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Label(
            frame,
            text="동영상 재생: 사용 가능" if HAS_VLC else "동영상 재생 안 됨: VLC 설치 + pip install python-vlc",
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

    def effective_meta_color(self, key):
        t = THEMES[self.settings["theme"]]
        default = t["fg"] if key == "meta_color" else t["accent"]
        return self.settings.get(key) or default

    def apply_meta_style(self):
        st = self.settings
        try:
            fam = st["meta_family"] or tkfont.nametofont("TkDefaultFont").actual("family")
        except Exception:
            fam = "TkDefaultFont"
        weight = "bold" if st["meta_bold"] else "normal"
        t = THEMES[st["theme"]]
        self.meta_text.configure(
            font=(fam, st["meta_size"], weight),
            fg=self.effective_meta_color("meta_color"), bg=t["field"],
        )
        self.meta_text.tag_configure(
            "key", foreground=self.effective_meta_color("meta_key_color"))

    def apply_meta_visibility(self):
        shown = str(self.meta_frame) in self.left_pw.panes()
        if self.settings["show_meta"]:
            if not shown:
                self.meta_ready = False
                self.left_pw.add(self.meta_frame, weight=0)
                self.root.after(50, self.set_meta_height)
            self.show_meta(self.cur)
        elif shown:
            self.collect_ui_state()
            self.left_pw.forget(self.meta_frame)

    def set_meta_height(self, tries=0):
        try:
            if str(self.meta_frame) not in self.left_pw.panes():
                return
            self.root.update_idletasks()
            total = self.left_pw.winfo_height()
            if total < 200:
                if tries < 30:
                    self.root.after(100, lambda: self.set_meta_height(tries + 1))
                else:
                    self.meta_ready = True
                return
            mh = max(80, min(total - 80, self.settings["meta_height"]))
            self.left_pw.sashpos(0, total - mh)
            self.meta_ready = True
        except Exception:
            self.meta_ready = True

    def show_meta(self, path):
        if not self.settings.get("show_meta"):
            return
        t = self.meta_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if path:
            for key, val in get_metadata(path):
                t.insert("end", key + ": ", "key")
                t.insert("end", val + "\n")
        else:
            t.insert("end", "사진을 선택하세요")
        t.configure(state="disabled")

    def set_thumb_size(self, size):
        size = max(THUMB_MIN, min(THUMB_MAX, size))
        if size == self.settings["thumb_size"]:
            return
        self.settings["thumb_size"] = size
        save_settings(self.settings)
        self.reload_thumbs()

    # ---------- 폴더 트리 ----------
    def load_roots(self):
        roots = []
        home = os.path.expanduser("~")
        roots.append(("내 폴더 (" + home + ")", home))
        if os.name == "nt":
            for c in string.ascii_uppercase:
                p = c + ":\\"
                if os.path.exists(p):
                    roots.append((p, p))
        else:
            roots.append(("/", "/"))
        for text, path in roots:
            node = self.tree.insert("", "end", text=text, tags=(path,))
            self.tree.insert(node, "end", text=DUMMY)

    def path_of(self, node):
        tags = self.tree.item(node, "tags")
        return tags[0] if tags else None

    def ensure_loaded(self, node):
        children = self.tree.get_children(node)
        if len(children) == 1 and self.tree.item(children[0], "text") == DUMMY:
            self.tree.delete(children[0])
            self.fill_children(node)

    def on_open(self, _):
        self.ensure_loaded(self.tree.focus())

    def fill_children(self, node):
        path = self.path_of(node)
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception:
            return
        for name in names:
            full = os.path.join(path, name)
            if name.startswith(".") or not os.path.isdir(full):
                continue
            child = self.tree.insert(node, "end", text=name, tags=(full,))
            try:
                if any(os.path.isdir(os.path.join(full, x)) for x in os.listdir(full)):
                    self.tree.insert(child, "end", text=DUMMY)
            except Exception:
                pass

    def on_folder_select(self, _):
        sel = self.tree.selection()
        if not sel:
            return
        path = self.path_of(sel[0])
        self.files = []
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except Exception as e:
            self.status.config(text=f"폴더 열기 실패: {e}")
            return
        self.cur_folder = path
        self.anchor = None
        self.load_token += 1
        raw_skipped = video_skipped = 0
        for n in names:
            low = n.lower()
            if low.endswith(EXT_ALL):
                self.files.append(os.path.join(path, n))
            elif low.endswith(RAW_EXT):
                raw_skipped += 1
            elif low.endswith(VIDEO_EXT):
                video_skipped += 1
        info = f"{path}  |  사진 {len(self.files)}장"
        if raw_skipped:
            info += f"  |  RAW {raw_skipped}개는 pip install rawpy 후 표시됩니다"
        if video_skipped:
            info += f"  |  동영상 {video_skipped}개는 VLC와 python-vlc 설치 후 표시됩니다"
        elif not (HAS_CV2 or HAS_AV) and any(is_video(f) for f in self.files):
            info += "  |  동영상 썸네일은 pip install opencv-python 후 표시됩니다"
        self.status.config(text=info)
        self.img = None
        self.cur = None
        self.sel = -1
        self.show_image_ui()
        self.clear_preview()
        self.show_meta(None)
        self.canvas.yview_moveto(0)
        self.reload_thumbs()
        if self.files:
            idx = 0
            if self.pending_file in self.files:
                idx = self.files.index(self.pending_file)
            self.select(idx, focus=False, play=False)
        self.pending_file = None

    # ---------- 썸네일 ----------
    def reload_thumbs(self):
        self.gen += 1
        self.thumb_photos = {}
        self.thumb_src = {}
        self.layout()
        if not self.files:
            return
        threading.Thread(
            target=self.thumb_worker,
            args=(self.gen, list(self.files), self.settings["thumb_size"]),
            daemon=True,
        ).start()

    def thumb_worker(self, gen, files, size):
        for i, p in enumerate(files):
            if gen != self.gen:
                return
            try:
                if is_raw(p):
                    im = load_raw_thumb(p, size)
                elif is_video(p):
                    im = load_video_thumb(p, size)
                else:
                    im = Image.open(p)
                    im.draft("RGB", (size * 2, size * 2))
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((size, size))
            except Exception:
                im = None
            self.q.put((gen, i, im))

    def poll_thumbs(self):
        try:
            for _ in range(20):
                gen, i, im = self.q.get_nowait()
                if gen != self.gen or im is None:
                    continue
                self.thumb_src[i] = im
                photo = self.thumb_photo(i)
                self.thumb_photos[i] = photo
                item = self.items.get(i)
                if item:
                    self.canvas.itemconfig(item[1], image=photo)
        except queue.Empty:
            pass
        try:
            while True:
                self.handle_fileop_event(self.fileop_q.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                token, path, img, err = self.raw_q.get_nowait()
                if token != self.load_token:
                    continue
                if err is not None:
                    self.img = None
                    self.clear_preview()
                    self.status.config(text=f"RAW 열기 실패: {err}")
                else:
                    self.finish_load(path, img)
        except queue.Empty:
            pass
        self.root.after(30, self.poll_thumbs)

    def metrics(self):
        size = self.settings["thumb_size"]
        self.cell_w = size + 16
        self.cell_h = size + 38
        width = max(self.canvas.winfo_width(), self.cell_w)
        self.cols = max(1, width // self.cell_w)

    def layout(self):
        t = THEMES[self.settings["theme"]]
        self.metrics()
        c = self.canvas
        c.delete("all")
        self.items = {}
        size = self.settings["thumb_size"]
        max_chars = max(8, size // 7)
        for i, path in enumerate(self.files):
            x = (i % self.cols) * self.cell_w
            y = (i // self.cols) * self.cell_h
            selected = i == self.sel
            rect = c.create_rectangle(
                x + 3, y + 3, x + self.cell_w - 3, y + self.cell_h - 3,
                fill=t["select_bg"] if selected else t["field"],
                outline=t["accent"] if path in self.checked else t["cell_line"],
                width=2 if path in self.checked else 1,
            )
            img_id = c.create_image(
                x + self.cell_w // 2, y + 8 + size // 2, anchor="center",
                image=self.thumb_photos.get(i, ""),
            )
            name = os.path.basename(path)
            if len(name) > max_chars:
                name = name[: max_chars - 1] + "\u2026"
            c.create_text(
                x + self.cell_w // 2, y + size + 24, text=name,
                fill=t["select_fg"] if selected else t["fg"],
                font=("TkDefaultFont", 8),
            )
            chk = c.create_image(
                x + 7, y + 7, anchor="nw",
                image=self.check_imgs[1 if path in self.checked else 0],
            ) if self.check_imgs else None
            self.items[i] = (rect, img_id, chk)
        rows = (len(self.files) + self.cols - 1) // self.cols
        c.configure(scrollregion=(0, 0, self.cols * self.cell_w, rows * self.cell_h))

    def on_canvas_resize(self, _):
        if self.relayout_job:
            self.root.after_cancel(self.relayout_job)
        self.relayout_job = self.root.after(120, self.relayout_if_needed)

    def relayout_if_needed(self):
        old = self.cols
        self.metrics()
        if self.cols != old:
            self.layout()
            if self.sel >= 0:
                self.ensure_visible(self.sel)

    def on_canvas_click(self, e):
        self.canvas.focus_set()
        x = self.canvas.canvasx(e.x)
        y = self.canvas.canvasy(e.y)
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if col >= self.cols:
            return
        i = row * self.cols + col
        if not (0 <= i < len(self.files)):
            return
        lx, ly = x - col * self.cell_w, y - row * self.cell_h
        if e.state & 0x1:
            a = self.anchor
            if a is None or not (0 <= a < len(self.files)):
                a = max(self.sel, 0)
            lo, hi = sorted((a, i))
            for k in range(lo, hi + 1):
                self.checked.add(self.files[k])
                self.set_check_visual(k)
            self.anchor = a
            self.update_check_label()
            self.select(i, focus=False, play=False)
            return
        if (lx < 32 and ly < 32) or (e.state & 0x4):
            self.anchor = i
            self.toggle_check(i)
            return
        self.anchor = i
        self.select(i, focus=False)

    def move(self, step):
        if not self.files:
            return
        i = self.sel + step if self.sel >= 0 else 0
        self.select(max(0, min(len(self.files) - 1, i)))

    def select(self, i, focus=True, play=True):
        if not self.files or not (0 <= i < len(self.files)):
            return
        t = THEMES[self.settings["theme"]]
        old = self.sel
        self.sel = i
        c = self.canvas
        for idx in (old, i):
            item = self.items.get(idx)
            if item:
                c.itemconfig(item[0], fill=t["select_bg"] if idx == i else t["field"])
        self.update_text_colors(old, i, t)
        self.ensure_visible(i)
        path = self.files[i]
        if is_video(path) and not play:
            self.load_token += 1
            self.show_image_ui()
            self.img = None
            self.base_img = None
            self.clear_preview()
            self.cur = path
            self.show_meta(path)
            self.status.config(
                text=f"동영상  {os.path.basename(path)}  |  클릭하면 재생됩니다")
        elif is_video(path) and self.video_mode and self.cur == path:
            pass
        else:
            self.load_image(path)
        self.schedule_ui_save()

    def update_text_colors(self, old, new, t):
        texts = [it for it in self.canvas.find_all()
                 if self.canvas.type(it) == "text"]
        for idx, tid in enumerate(texts):
            if idx == new:
                self.canvas.itemconfig(tid, fill=t["select_fg"])
            elif idx == old:
                self.canvas.itemconfig(tid, fill=t["fg"])

    def ensure_visible(self, i):
        rows = (len(self.files) + self.cols - 1) // self.cols
        total = rows * self.cell_h
        if total <= 0:
            return
        top = (i // self.cols) * self.cell_h
        bottom = top + self.cell_h
        view_top = self.canvas.canvasy(0)
        view_h = self.canvas.winfo_height()
        if top < view_top:
            self.canvas.yview_moveto(top / total)
        elif bottom > view_top + view_h:
            self.canvas.yview_moveto(max(0, (bottom - view_h)) / total)

    def bind_wheel(self, _):
        self.canvas.bind_all("<MouseWheel>", self.on_wheel)
        self.canvas.bind_all("<Button-4>", self.on_wheel)
        self.canvas.bind_all("<Button-5>", self.on_wheel)

    def unbind_wheel(self, _):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def on_wheel(self, e):
        if e.num == 4:
            d = -1
        elif e.num == 5:
            d = 1
        else:
            d = -1 if e.delta > 0 else 1
        self.canvas.yview_scroll(d * 3, "units")

    # ---------- 미리보기 ----------
    def clear_preview(self):
        self.photo = None
        self.cache = None
        self.preview.itemconfig(self.prev_item, image="")

    def load_image(self, path):
        self.load_token += 1
        token = self.load_token
        if self.raw_job:
            self.root.after_cancel(self.raw_job)
            self.raw_job = None
        if is_video(path):
            self.play_video(path)
            return
        self.show_image_ui()
        if is_raw(path):
            self.status.config(text=f"RAW 불러오는 중...  {os.path.basename(path)}")
            self.raw_job = self.root.after(120, lambda: self.start_raw(token, path))
            return
        try:
            self.finish_load(path, Image.open(path))
        except Exception as e:
            self.img = None
            self.clear_preview()
            self.show_meta(None)
            self.status.config(text=f"열기 실패: {e}")

    def start_raw(self, token, path):
        self.raw_job = None
        if token != self.load_token:
            return
        develop = self.settings["raw_develop"]

        def work():
            try:
                self.raw_q.put((token, path, load_raw_image(path, develop), None))
            except Exception as e:
                self.raw_q.put((token, path, None, e))

        threading.Thread(target=work, daemon=True).start()

    def finish_load(self, path, img):
        img = ImageOps.exif_transpose(img)
        base = img.convert("RGB") if img.mode not in ("RGB", "RGBA") else img
        self.base_img = base
        self.img = self.rotated(base, self.rotations.get(path, 0))
        self.cur = path
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()
        self.show_meta(path)

    # ---------- 체크 / 이동 ----------
    def build_sel_buttons(self):
        for w in self.sel_btn_frame.winfo_children():
            w.destroy()
        cmds = {
            "check_all": self.check_all,
            "uncheck": self.uncheck_all,
            "move": lambda: self.begin_fileop("move"),
            "copy": lambda: self.begin_fileop("copy"),
            "delete": lambda: self.begin_fileop("delete"),
            "rot_left": lambda: self.rotate_view(-90),
            "rot_right": lambda: self.rotate_view(90),
            "rotsave": self.begin_rotsave,
            "fullscreen": self.toggle_fullscreen,
        }
        for bid in self.settings["sel_btn_order"]:
            if bid in self.settings["sel_btn_hidden"]:
                continue
            if bid in ("rot_left", "rot_right"):
                ttk.Button(self.sel_btn_frame, text=SEL_BUTTON_TEXT[bid], width=3,
                           takefocus=False, command=cmds[bid]).pack(side="left", padx=1, pady=2)
            else:
                ttk.Button(self.sel_btn_frame, text=SEL_BUTTON_TEXT[bid], takefocus=False,
                           style="Small.TButton", command=cmds[bid]).pack(side="left", padx=1, pady=2)

    def update_check_label(self):
        self.check_label.config(text=f"체크 {len(self.checked)}장")
        if self.checked_job:
            self.root.after_cancel(self.checked_job)
        self.checked_job = self.root.after(500, self.save_checked_now)

    def save_checked_now(self):
        self.checked_job = None
        save_checked(self.checked)

    def set_check_visual(self, i):
        item = self.items.get(i)
        if not item or i >= len(self.files):
            return
        t = THEMES[self.settings["theme"]]
        on = self.files[i] in self.checked
        self.canvas.itemconfig(item[0], outline=t["accent"] if on else t["cell_line"],
                              width=2 if on else 1)
        if len(item) > 2 and item[2] is not None:
            self.canvas.itemconfig(item[2], image=self.check_imgs[1 if on else 0])

    def toggle_check(self, i):
        if not (0 <= i < len(self.files)):
            return
        path = self.files[i]
        if path in self.checked:
            self.checked.discard(path)
        else:
            self.checked.add(path)
        self.set_check_visual(i)
        self.update_check_label()

    def check_all(self):
        self.checked.update(self.files)
        for i in range(len(self.files)):
            self.set_check_visual(i)
        self.update_check_label()

    def uncheck_all(self):
        self.checked.clear()
        for i in range(len(self.files)):
            self.set_check_visual(i)
        self.update_check_label()

    def index_at(self, e):
        x = self.canvas.canvasx(e.x)
        y = self.canvas.canvasy(e.y)
        if self.cell_w <= 0 or self.cell_h <= 0:
            return None
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if col >= self.cols or col < 0 or row < 0:
            return None
        i = row * self.cols + col
        return i if 0 <= i < len(self.files) else None

    def on_canvas_rclick(self, e):
        self.canvas.focus_set()
        i = self.index_at(e)
        t = THEMES[self.settings["theme"]]
        n = len(self.checked)
        m = tk.Menu(self.root, tearoff=0, bd=0, bg=t["field"], fg=t["fg"],
                    activebackground=t["select_bg"], activeforeground=t["select_fg"])
        if i is not None:
            label = "이 사진 체크 해제" if self.files[i] in self.checked else "이 사진 체크"
            m.add_command(label=label, command=lambda: self.toggle_check(i))
            m.add_separator()
        m.add_command(label="전체 선택", command=self.check_all)
        m.add_command(label="선택 해제", command=self.uncheck_all)
        m.add_separator()
        m.add_command(label=f"이동  ({n}장)", command=lambda: self.begin_fileop("move"))
        m.add_command(label=f"복사  ({n}장)", command=lambda: self.begin_fileop("copy"))
        m.add_command(label=f"삭제  ({n}장)", command=lambda: self.begin_fileop("delete"))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def backup_name(self):
        v = str(self.settings.get("backup_dir", "")).strip()
        if not v or any(c in v for c in '\\/:*?"<>|'):
            return "원본"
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
        sub = self.backup_name()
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

    def begin_fileop(self, op):
        if self.fileop_win and self.fileop_win.winfo_exists():
            return
        word = {"move": "이동", "copy": "복사", "delete": "삭제"}[op]
        paths = sorted(self.checked)
        if not paths:
            messagebox.showinfo(
                "알림", "먼저 사진을 체크하세요.\n(썸네일 왼쪽 위 네모 클릭, Ctrl+클릭, 또는 C 키)",
                parent=self.root)
            return
        if op == "delete":
            note = ("휴지통으로 보냅니다." if HAS_TRASH else
                    "휴지통을 쓸 수 없어 영구 삭제됩니다. 되돌릴 수 없습니다!\n"
                    "(휴지통을 쓰려면 pip install send2trash)")
            if messagebox.askyesno(
                    "삭제", f"체크한 파일 {len(paths)}개를 삭제할까요?\n\n{note}",
                    icon="warning", parent=self.root):
                self.start_fileop(op, paths, None)
            return
        dest = filedialog.askdirectory(
            title=f"체크한 사진을 {word}할 폴더 선택",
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
        self.fileop_win = win
        win.title({"move": "이동 중", "copy": "복사 중", "delete": "삭제 중",
                   "rotsave": "회전 저장 중"}[op])
        win.geometry("430x150")
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(bg=t["bg"])
        win.protocol("WM_DELETE_WINDOW", lambda: None)
        win.after(80, self.apply_title_colors)
        win.after(300, self.apply_title_colors)
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        self.fileop_label = ttk.Label(frame, text="준비 중...", wraplength=390)
        self.fileop_label.pack(anchor="w")
        self.fileop_bar = ttk.Progressbar(frame, maximum=total, length=390)
        self.fileop_bar.pack(fill="x", pady=12)
        ttk.Button(frame, text="취소", takefocus=False,
                   command=cancel.set).pack(anchor="e")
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
        if op == "rotsave":
            for pth in done:
                self.rotations.pop(pth, None)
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
            msg += f"\n원본은 각 사진 폴더 아래 '{self.backup_name()}' 폴더에 보관되었습니다."
        if cancelled:
            msg += "  (취소됨)"
        if errors:
            msg += f"\n실패: {len(errors)}개"
            for name, err in errors[:5]:
                msg += f"\n - {name}: {err}"
        messagebox.showinfo(word, msg, parent=self.root)

    # ---------- 회전 ----------
    @staticmethod
    def rotated(im, ang):
        tr = getattr(Image, "Transpose", Image)
        table = {90: tr.ROTATE_270, 180: tr.ROTATE_180, 270: tr.ROTATE_90}
        return im.transpose(table[ang]) if ang in table else im

    def thumb_photo(self, i):
        im = self.thumb_src[i]
        ang = self.rotations.get(self.files[i], 0) if i < len(self.files) else 0
        return ImageTk.PhotoImage(self.rotated(im, ang))

    def rotate_view(self, step):
        if self.video_mode or self.img is None or self.base_img is None or not self.cur:
            return
        ang = (self.rotations.get(self.cur, 0) + step) % 360
        if ang:
            self.rotations[self.cur] = ang
        else:
            self.rotations.pop(self.cur, None)
        self.img = self.rotated(self.base_img, ang)
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()
        i = self.sel
        if 0 <= i < len(self.files) and self.files[i] == self.cur and i in self.thumb_src:
            photo = self.thumb_photo(i)
            self.thumb_photos[i] = photo
            item = self.items.get(i)
            if item:
                self.canvas.itemconfig(item[1], image=photo)

    # ---------- 동영상 ----------
    def toggle_fullscreen(self):
        if self.fullscreen:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self):
        if self.fullscreen or (self.img is None and not self.video_mode):
            return
        self.collect_ui_state()
        self.ui_ready = False
        self.fullscreen = True
        self.set_alpha(0.0)
        try:
            self.top_line.pack_forget()
            self.pw.forget(self.pane_left)
            self.pw.forget(self.pane_mid)
            self.bottom_bar.pack_propagate(False)
            self.bottom_bar.configure(height=1)
            self.set_fullscreen_window(True)
        except tk.TclError:
            pass
        self.root.focus_set()
        self.fs_last_pos = None
        self.fs_last_move = time.monotonic()
        self.fs_poll()
        self.root.after(150, self.render)
        self.root.after(200, self.apply_title_colors)
        self.root.after(280, lambda: self.set_alpha(1.0))

    def exit_fullscreen(self):
        if not self.fullscreen:
            return
        self.fullscreen = False
        if self.fs_job:
            self.root.after_cancel(self.fs_job)
            self.fs_job = None
        self.set_alpha(0.0)
        steps = (
            lambda: self.set_fullscreen_window(False),
            lambda: self.bottom_bar.pack_propagate(True),
            lambda: self.bottom_bar.configure(height=0),
            lambda: self.top_line.pack(side="top", fill="x", before=self.pw),
            lambda: self.pw.insert(0, self.pane_left, weight=0),
            lambda: self.pw.insert(1, self.pane_mid, weight=0),
            lambda: self.video_ctrl.winfo_manager() == ""
            and self.video_ctrl.pack(fill="x"),
            lambda: self.canvas.focus_set(),
        )
        for step in steps:
            try:
                step()
            except Exception:
                pass
        self.root.after(200, self.finish_exit_fullscreen)
        self.root.after(700, lambda: self.set_alpha(1.0))
        self.root.after(1500, lambda: self.set_alpha(1.0))

    def finish_exit_fullscreen(self):
        self.init_sashes()
        self.render()
        self.apply_title_colors()
        self.root.after(250, lambda: (self.apply_title_colors(), self.set_alpha(1.0)))

    def set_alpha(self, v):
        try:
            cover = getattr(self, "cover", None)
            if cover is None:
                cover = tk.Frame(self.root, bd=0, highlightthickness=0)
                self.cover = cover
            scr = getattr(self, "screen_cover", None)
            if v < 1.0:
                bg = THEMES[self.settings["theme"]]["bg"]
                cover.configure(bg=bg)
                cover.place(x=0, y=0, relwidth=1, relheight=1)
                cover.lift()
                if scr is None:
                    scr = tk.Toplevel(self.root)
                    scr.overrideredirect(True)
                    scr.configure(bg=bg)
                    r = self.root
                    scr.geometry(f"{r.winfo_vrootwidth()}x{r.winfo_vrootheight()}"
                                 f"{r.winfo_vrootx():+d}{r.winfo_vrooty():+d}")
                    try:
                        scr.attributes("-topmost", True)
                    except tk.TclError:
                        pass
                    self.screen_cover = scr
                    scr.update()
            else:
                cover.place_forget()
                if scr is not None:
                    self.screen_cover = None
                    scr.destroy()
        except tk.TclError:
            pass

    def dwm_animation(self, disable):
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            wid = self.root.winfo_id()
            hwnd = ctypes.windll.user32.GetParent(wid) or wid
            v = ctypes.c_int(1 if disable else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def set_fullscreen_window(self, on):
        if not on:
            self.dwm_animation(True)
            self.root.after(1200, lambda: self.dwm_animation(False))
        if on:
            self.fs_was_max = self.is_maximized()
        self.root.attributes("-fullscreen", on)
        if not on and getattr(self, "fs_was_max", False):
            self.apply_maximized()

    def fs_poll(self):
        self.fs_job = None
        if not self.fullscreen:
            return
        try:
            pos = self.root.winfo_pointerxy()
            now = time.monotonic()
            if pos != self.fs_last_pos:
                self.fs_last_pos = pos
                self.fs_last_move = now
                self.fs_show_ctrl(True)
            elif now - self.fs_last_move > 2.5:
                self.fs_show_ctrl(False)
        except tk.TclError:
            pass
        self.fs_job = self.root.after(200, self.fs_poll)

    def fs_show_ctrl(self, show):
        if not self.video_mode:
            return
        shown = self.video_ctrl.winfo_manager() != ""
        if show and not shown:
            self.video_ctrl.pack(fill="x")
        elif not show and shown and not self.seeking:
            self.video_ctrl.pack_forget()

    def show_video_ui(self):
        if not self.video_mode:
            self.preview.pack_forget()
            self.video_frame.pack(fill="both", expand=True, before=self.bottom_bar)
            self.video_mode = True
            if sys.platform.startswith("win") and self.click_job is None:
                self.rdown = False
                self.click_job = self.root.after(40, self.poll_right_click)

    def show_image_ui(self):
        if self.video_mode:
            if self.click_job:
                self.root.after_cancel(self.click_job)
                self.click_job = None
            self.stop_video()
            self.video_frame.pack_forget()
            self.preview.pack(fill="both", expand=True, before=self.bottom_bar)
            self.video_mode = False

    def stop_video(self):
        if self.video_job:
            self.root.after_cancel(self.video_job)
            self.video_job = None
        if self.vlc_player:
            try:
                self.vlc_player.stop()
            except Exception:
                pass

    def play_video(self, path):
        self.img = None
        self.base_img = None
        self.cur = path
        if not HAS_VLC:
            self.status.config(text="동영상 재생에는 VLC와 python-vlc가 필요합니다")
            return
        self.show_video_ui()
        self.root.update_idletasks()
        try:
            if self.vlc_instance is None:
                self.vlc_instance = vlc.Instance()
                self.vlc_player = self.vlc_instance.media_player_new()
            pl = self.vlc_player
            pl.stop()
            pl.set_media(self.vlc_instance.media_new(path))
            handle = self.video_screen.winfo_id()
            if sys.platform.startswith("win"):
                pl.set_hwnd(handle)
            elif sys.platform == "darwin":
                pl.set_nsobject(handle)
            else:
                pl.set_xwindow(handle)
            try:
                pl.video_set_mouse_input(False)
                pl.video_set_key_input(False)
            except Exception:
                pass
            pl.play()
            self.root.after(300, lambda: pl.audio_set_volume(int(self.video_vol.get())))
        except Exception as e:
            self.status.config(text=f"동영상 재생 실패: {e}")
            return
        self.btn_play.config(text="\u23f8")
        self.video_scale.set(0)
        self.status.config(text=f"동영상  {os.path.basename(path)}")
        self.show_meta(path)
        if self.video_job:
            self.root.after_cancel(self.video_job)
        self.video_job = self.root.after(250, self.video_tick)

    def video_tick(self):
        self.video_job = None
        if not self.video_mode or not self.vlc_player:
            return
        pl = self.vlc_player
        try:
            length, t = pl.get_length(), pl.get_time()
            if length > 0 and t >= 0:
                if not self.seeking:
                    self.video_scale.set(t * 1000 / length)
                self.video_time.config(text=f"{fmt_ms(t)} / {fmt_ms(length)}")
            playing = pl.get_state() == vlc.State.Playing
            self.btn_play.config(text="\u23f8" if playing else "\u25b6")
        except Exception:
            pass
        self.video_job = self.root.after(250, self.video_tick)

    def update_skip_buttons(self):
        n = self.settings["skip_seconds"]
        self.btn_back.config(text=f"\u23ea {n}초")
        self.btn_fwd.config(text=f"{n}초 \u23e9")

    def on_arrow(self, sign):
        if self.video_mode:
            self.video_skip(sign)
        else:
            self.move(sign)

    def on_shift_arrow(self, sign):
        self.move(sign)

    def video_skip(self, sign):
        pl = self.vlc_player
        if not pl or not self.video_mode:
            return
        step = self.settings["skip_seconds"] * 1000
        length = pl.get_length()
        if length <= 0:
            return
        if pl.get_state() in (vlc.State.Ended, vlc.State.Stopped):
            if sign < 0:
                target = max(0, length - step)
                pl.play()
                self.root.after(250, lambda: pl.set_time(int(target)))
            return
        t = pl.get_time()
        if t < 0:
            return
        new = max(0, min(length - 500, t + sign * step))
        pl.set_time(int(new))
        self.video_scale.set(new * 1000 / length)

    def on_video_click(self, _=None):
        now = time.monotonic()
        if now - self.last_click_toggle < 0.35:
            return
        self.last_click_toggle = now
        self.video_toggle()

    def poll_right_click(self):
        self.click_job = None
        if not self.video_mode:
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            down = bool(u.GetAsyncKeyState(0x02) & 0x8000)
            if down and not self.rdown:
                top = u.GetAncestor(self.root.winfo_id(), 2)
                if u.GetForegroundWindow() == top:
                    x, y = self.root.winfo_pointerxy()
                    sx, sy = self.video_screen.winfo_rootx(), self.video_screen.winfo_rooty()
                    if (sx <= x < sx + self.video_screen.winfo_width()
                            and sy <= y < sy + self.video_screen.winfo_height()):
                        self.on_video_click()
            self.rdown = down
        except Exception:
            pass
        self.click_job = self.root.after(40, self.poll_right_click)

    def video_toggle(self):
        pl = self.vlc_player
        if not pl:
            return
        st = pl.get_state()
        if st == vlc.State.Playing:
            pl.set_pause(1)
        elif st in (vlc.State.Ended, vlc.State.Stopped, vlc.State.Error):
            pl.stop()
            pl.play()
        else:
            pl.play()

    def video_seek_release(self, _):
        self.seeking = False
        pl = self.vlc_player
        if not pl:
            return
        frac = max(0.0, min(1.0, self.video_scale.get() / 1000))
        if pl.get_state() in (vlc.State.Ended, vlc.State.Stopped):
            pl.play()
            self.root.after(200, lambda: pl.set_position(frac))
        else:
            pl.set_position(frac)

    def on_volume(self, value):
        v = int(float(value))
        self.settings["video_volume"] = v
        if self.vlc_player:
            try:
                self.vlc_player.audio_set_volume(v)
            except Exception:
                pass
        self.schedule_ui_save()

    def view_size(self):
        return max(self.preview.winfo_width(), 50), max(self.preview.winfo_height(), 50)

    def fit_scale(self):
        w, h = self.view_size()
        iw, ih = self.img.size
        return min(w / iw, h / ih, 8.0 if self.fullscreen else 1.0)

    def clamp_offsets(self, w, h, dw, dh):
        max_x = max(0.0, (dw - w) / 2)
        max_y = max(0.0, (dh - h) / 2)
        self.ox = max(-max_x, min(max_x, self.ox))
        self.oy = max(-max_y, min(max_y, self.oy))

    def resize_region(self, box, out):
        try:
            return self.img.resize(out, RESAMPLE, box=box, reducing_gap=2.0)
        except TypeError:
            return self.img.resize(out, RESAMPLE, box=box)

    def render(self, margin=False):
        if self.img is None:
            return
        w, h = self.view_size()
        iw, ih = self.img.size
        s = self.fit_scale() * self.zoom
        self.cur_scale = s
        dw, dh = iw * s, ih * s
        self.clamp_offsets(w, h, dw, dh)

        mx, my = (w * PAN_MARGIN, h * PAN_MARGIN) if margin else (0.0, 0.0)
        x0 = (w - dw) / 2 + self.ox
        y0 = (h - dh) / 2 + self.oy
        vx0, vy0 = max(-mx, x0), max(-my, y0)
        vx1, vy1 = min(w + mx, x0 + dw), min(h + my, y0 + dh)
        if vx1 - vx0 < 1 or vy1 - vy0 < 1:
            self.clear_preview()
            return

        box = ((vx0 - x0) / s, (vy0 - y0) / s, (vx1 - x0) / s, (vy1 - y0) / s)
        out = (max(1, round(vx1 - vx0)), max(1, round(vy1 - vy0)))
        im = self.resize_region(box, out)
        self.photo = ImageTk.PhotoImage(im)
        rx, ry = round(vx0), round(vy0)
        self.preview.itemconfig(self.prev_item, image=self.photo)
        self.preview.coords(self.prev_item, rx, ry)
        self.cache = {"x": rx, "y": ry, "w": out[0], "h": out[1],
                      "ox": self.ox, "oy": self.oy}
        self.update_status()

    def schedule_render(self):
        if self.render_job is None:
            self.render_job = self.root.after_idle(self.run_scheduled)

    def run_scheduled(self):
        self.render_job = None
        self.render()

    def update_status(self):
        iw, ih = self.img.size
        hidden = self.settings.get("status_hidden", [])
        parts = []
        if "name" not in hidden:
            parts.append(os.path.basename(self.cur))
        if "res" not in hidden:
            parts.append(f"{iw}x{ih}")
        if "size" not in hidden:
            parts.append(f"{os.path.getsize(self.cur) / 1024:,.0f} KB")
        if "zoom" not in hidden:
            parts.append(f"확대 {self.cur_scale * 100:.0f}%")
        if "rot" not in hidden and self.cur in self.rotations:
            parts.append(f"회전 {self.rotations[self.cur]}\u00b0")
        self.status.config(text="  |  ".join(parts))

    def zoom_by(self, ratio, ax=None, ay=None):
        if self.img is None:
            return
        w, h = self.view_size()
        if ax is None:
            ax = w / 2
        if ay is None:
            ay = h / 2
        fit = self.fit_scale()
        new = max(ZOOM_MIN, min(MAX_SCALE / fit, self.zoom * ratio))
        r = new / self.zoom
        self.ox = (ax - w / 2) - (ax - w / 2 - self.ox) * r
        self.oy = (ay - h / 2) - (ay - h / 2 - self.oy) * r
        self.zoom = new
        self.schedule_render()

    def reset_view(self):
        if self.img is None:
            return
        self.zoom, self.ox, self.oy = 1.0, 0.0, 0.0
        self.render()

    def on_double_click(self, e):
        if self.space_down or self.img is None:
            return
        if abs(self.zoom - 1.0) < 0.01:
            pct = self.settings.get("double_zoom", 50)
            w, h = self.view_size()
            new = max(ZOOM_MIN, min(MAX_SCALE / self.fit_scale(), 1 + pct / 100))
            r = new / self.zoom
            self.ox = -(e.x - w / 2 - self.ox) * r
            self.oy = -(e.y - h / 2 - self.oy) * r
            self.zoom = new
            self.render()
        else:
            self.reset_view()

    def set_cursor(self, name):
        try:
            self.preview.config(cursor=name)
        except tk.TclError:
            self.preview.config(cursor="fleur" if name else "")

    def on_zoom_press(self, e):
        self.preview.focus_set()
        self.last_xy = (e.x, e.y)
        self.zoom_anchor = (e.x, e.y)
        if self.space_down:
            self.start_pan()

    def on_zoom_drag(self, e):
        if self.panning:
            self.on_pan_drag(e)
            return
        dx, dy = e.x - self.last_xy[0], e.y - self.last_xy[1]
        self.last_xy = (e.x, e.y)
        if self.space_down:
            return
        delta = dx - dy
        if delta:
            ax, ay = self.zoom_anchor
            self.zoom_by(math.exp(delta * DRAG_ZOOM_SPEED), ax, ay)

    def on_space_down(self, _):
        if self.video_mode:
            if not self.space_held:
                self.space_held = True
                self.video_toggle()
            return
        if self.space_job:
            self.root.after_cancel(self.space_job)
            self.space_job = None
        if not self.space_down:
            self.space_down = True
            self.set_cursor("hand2")

    def on_space_up(self, _):
        self.space_held = False
        if self.video_mode:
            return
        if self.space_job:
            self.root.after_cancel(self.space_job)
        self.space_job = self.root.after(30, self.clear_space)

    def clear_space(self):
        self.space_job = None
        self.space_down = False
        self.set_cursor("")

    def start_pan(self):
        self.panning = self.img is not None
        if self.panning:
            self.set_cursor("fleur")

    def on_pan_press(self, e):
        self.preview.focus_set()
        self.last_xy = (e.x, e.y)
        self.start_pan()

    def on_pan_release(self, _):
        if self.panning:
            self.panning = False
            self.set_cursor("hand2" if self.space_down else "")

    def on_pan_drag(self, e):
        if self.img is None or not self.panning:
            return
        self.ox += e.x - self.last_xy[0]
        self.oy += e.y - self.last_xy[1]
        self.last_xy = (e.x, e.y)

        w, h = self.view_size()
        iw, ih = self.img.size
        sc = self.fit_scale() * self.zoom
        dw, dh = iw * sc, ih * sc
        self.clamp_offsets(w, h, dw, dh)

        c = self.cache
        if c is not None and abs(sc - self.cur_scale) < 1e-9:
            x0 = (w - dw) / 2 + self.ox
            y0 = (h - dh) / 2 + self.oy
            vx0, vy0 = max(0.0, x0), max(0.0, y0)
            vx1, vy1 = min(float(w), x0 + dw), min(float(h), y0 + dh)
            px = c["x"] + (self.ox - c["ox"])
            py = c["y"] + (self.oy - c["oy"])
            if (px <= vx0 + 1 and px + c["w"] >= vx1 - 1
                    and py <= vy0 + 1 and py + c["h"] >= vy1 - 1):
                self.preview.coords(self.prev_item, round(px), round(py))
                return
        self.render(margin=True)

    def on_resize(self, _):
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(100, self.render)


if __name__ == "__main__":
    root = tk.Tk()
    Viewer(root)
    root.mainloop()
