import os
from io import BytesIO

from PIL import Image, ImageOps

from theme import RAW_EXT

try:
    import rawpy
    HAS_RAWPY = True
except Exception:
    rawpy = None
    HAS_RAWPY = False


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

def load_raw_edit_image(path):
    """편집 진입 시 썸네일과 같은 내장 이미지를 우선 사용한다."""
    with rawpy.imread(path) as raw:
        try:
            image = _thumb_to_image(raw.extract_thumb(), raw)
            image.load()
            image.info["knode_raw_edit_source"] = "embedded"
            return image
        except Exception:
            image = Image.fromarray(raw.postprocess(use_camera_wb=True, half_size=True))
            image.info["knode_raw_edit_source"] = "developed_fallback"
            return image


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
