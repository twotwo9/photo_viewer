import os
from datetime import datetime

from PIL import Image

from media_raw import is_raw, _exif_parts, _raw_info
from media_video import is_video, _video_info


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


def get_shot_date(path):
    try:
        if is_video(path):
            return ""
        if is_raw(path):
            info = _raw_info(path)
            if info is None:
                return ""
            exif, sub = info[2], info[3]
        else:
            with Image.open(path) as im:
                exif = im.getexif()
                sub, _ = _exif_parts(exif)
        dt = _clean(sub.get(36867) or exif.get(306) or "")
        if len(dt) >= 19:
            dt = dt[:10].replace(":", "-") + dt[10:]
        return dt
    except Exception:
        return ""
