import math
import os

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

_TR = getattr(Image, "Transpose", Image)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\gulim.ttc",
    r"C:\Windows\Fonts\batang.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def to_rgb(im):
    """편집용으로 RGB 로 바꿈 (투명한 부분은 흰색)"""
    if im.mode == "RGB":
        return im.copy()
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return im.convert("RGB")


def clamp_box(im, box):
    x0, y0, x1, y1 = box
    w, h = im.size
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return (max(0, min(w, int(round(x0)))), max(0, min(h, int(round(y0)))),
            max(0, min(w, int(round(x1)))), max(0, min(h, int(round(y1)))))


def crop(im, box):
    x0, y0, x1, y1 = clamp_box(im, box)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return im.crop((x0, y0, x1, y1))


def rotate(im, clockwise=True):
    return im.transpose(_TR.ROTATE_270 if clockwise else _TR.ROTATE_90)


def flip_h(im):
    return im.transpose(_TR.FLIP_LEFT_RIGHT)


def flip_v(im):
    return im.transpose(_TR.FLIP_TOP_BOTTOM)


def adjust(im, brightness=1.0, contrast=1.0):
    out = im
    if abs(brightness - 1.0) > 1e-3:
        out = ImageEnhance.Brightness(out).enhance(brightness)
    if abs(contrast - 1.0) > 1e-3:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    return out


def draw_pen(im, points, color, width):
    out = im.copy()
    d = ImageDraw.Draw(out)
    width = max(1, int(width))
    r = width / 2.0
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) == 1:
        x, y = pts[0]
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)
        return out
    d.line(pts, fill=color, width=width, joint="curve")
    for x, y in (pts[0], pts[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)
    return out


def draw_rect(im, box, color, width):
    out = im.copy()
    x0, y0, x1, y1 = box
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    ImageDraw.Draw(out).rectangle((x0, y0, x1, y1), outline=color, width=max(1, int(width)))
    return out


def draw_ellipse(im, box, color, width):
    out = im.copy()
    x0, y0, x1, y1 = box
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    ImageDraw.Draw(out).ellipse((x0, y0, x1, y1), outline=color, width=max(1, int(width)))
    return out


def draw_arrow(im, p0, p1, color, width):
    out = im.copy()
    d = ImageDraw.Draw(out)
    width = max(1, int(width))
    (x0, y0), (x1, y1) = p0, p1
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 2:
        return out
    ang = math.atan2(y1 - y0, x1 - x0)
    head = max(width * 4.0, 14.0)
    head = min(head, length * 0.6)
    bx, by = x1 - head * 0.85 * math.cos(ang), y1 - head * 0.85 * math.sin(ang)
    d.line([(x0, y0), (bx, by)], fill=color, width=width)
    spread = math.radians(24)
    left = (x1 - head * math.cos(ang - spread), y1 - head * math.sin(ang - spread))
    right = (x1 - head * math.cos(ang + spread), y1 - head * math.sin(ang + spread))
    d.polygon([(x1, y1), left, right], fill=color)
    return out


def find_font(size):
    size = max(8, int(size))
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def draw_text(im, xy, text, color, size):
    out = im.copy()
    if not text:
        return out
    font = find_font(size)
    d = ImageDraw.Draw(out)
    x, y = xy
    try:
        d.multiline_text((x, y), text, fill=color, font=font)
    except Exception:
        d.text((x, y), text, fill=color, font=font)
    return out


def pixelate(im, box, block=12):
    x0, y0, x1, y1 = clamp_box(im, box)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return im.copy()
    block = max(2, int(block))
    region = im.crop((x0, y0, x1, y1))
    w, h = region.size
    small = region.resize((max(1, w // block), max(1, h // block)), Image.BILINEAR)
    out = im.copy()
    out.paste(small.resize((w, h), Image.NEAREST), (x0, y0))
    return out


def save_image(im, path):
    ext = os.path.splitext(path)[1].lower()
    im = to_rgb(im)
    if ext in (".jpg", ".jpeg"):
        im.save(path, "JPEG", quality=95, subsampling=0)
    elif ext == ".webp":
        im.save(path, "WEBP", quality=95)
    elif ext == ".bmp":
        im.save(path, "BMP")
    else:
        im.save(path, "PNG")


def unique_path(folder, base, ext):
    p = os.path.join(folder, base + ext)
    n = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{base}_{n}{ext}")
        n += 1
    return p


SAVE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def normalize_ext(path, default=".png"):
    """지원하지 않는 확장자면 .png 를 붙임"""
    root, ext = os.path.splitext(path)
    if ext.lower() in SAVE_EXTS:
        return path
    return path + default
