import os
import shutil
import time

from PIL import Image, ImageOps, JpegImagePlugin

from theme import EXT, RAW_EXT

try:
    from send2trash import send2trash
    HAS_TRASH = True
except Exception:
    send2trash = None
    HAS_TRASH = False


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
    keep = bool(sub)
    folder = os.path.dirname(path)
    name = os.path.basename(path)
    backup_dir = os.path.join(folder, sub) if keep else None
    if keep:
        os.makedirs(backup_dir, exist_ok=True)
    tmp = os.path.join(folder, f".{name}.rot_tmp")
    try:
        orig_stat = os.stat(path)
    except OSError:
        orig_stat = None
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

        backup = os.path.join(backup_dir, name) if keep else None
        moved = False
        if keep and not os.path.exists(backup):
            for attempt in range(5):
                try:
                    shutil.move(path, backup)
                    moved = True
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.2)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    if moved:
                        shutil.move(backup, path)
                    raise
                time.sleep(0.2)
            except Exception:
                if moved:
                    shutil.move(backup, path)
                raise
        try:
            st = os.stat(backup) if moved or (keep and os.path.exists(backup)) else orig_stat
            if st is not None:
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
