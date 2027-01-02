from PIL import Image, ImageStat, ImageDraw

from theme import VIDEO_EXT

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


def grab_video_frame(path, ms):
    """동영상의 ms(밀리초) 위치 프레임을 이미지로 (OpenCV 가 있을 때)"""
    if not HAS_CV2:
        return None
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_POS_MSEC, float(max(0, ms)))
        ok, frame = cap.read()
        if not ok or frame is None:
            return None
        return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    except Exception:
        return None
    finally:
        cap.release()
