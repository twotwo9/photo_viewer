import numpy as np
from PIL import Image, ImageFilter

DEFAULTS = dict(bw=0, temperature=0, exposure=0, contrast=0,
                highlights=0, shadows=0, vibrance=0, sharpness=0, noise=0)


def adjust_photo(image, values):
    p = dict(DEFAULTS, **values)
    rgb = image.convert("RGB")
    if not any(float(v) for v in p.values()):
        return rgb.copy()
    if p['noise'] > 0:
        filtered = rgb.filter(ImageFilter.MedianFilter(3))
        rgb = Image.blend(rgb, filtered, min(1., p['noise'] / 100.))
    a = np.asarray(rgb, dtype=np.float32) / 255.
    a *= np.array([1 + p['temperature'] * .003, 1., 1 - p['temperature'] * .003], dtype=np.float32)
    a = np.maximum(a, 0) ** 2.2
    a *= 2. ** p['exposure']
    a = np.maximum(a, 0) ** (1 / 2.2)
    lum = a @ np.array([.2126, .7152, .0722], dtype=np.float32)
    hi = np.clip((lum - .4) / .6, 0, 1) ** 2
    sh = np.clip(1 - lum / .6, 0, 1) ** 2
    a += (p['highlights'] / 100. * hi * .35 + p['shadows'] / 100. * sh * .35)[..., None]
    a = (a - .5) * (1 + p['contrast'] / 100. * .8) + .5
    lum = (a @ np.array([.2126, .7152, .0722], dtype=np.float32))[..., None]
    sat = np.max(a, axis=2) - np.min(a, axis=2)
    factor = 1 + p['vibrance'] / 100. * (1 - np.clip(sat, 0, 1))
    a = lum + (a - lum) * factor[..., None]
    if p['bw']:
        a = np.repeat(lum, 3, axis=2)
    out = Image.fromarray(np.uint8(np.clip(a, 0, 1) * 255 + .5))
    if p['sharpness'] > 0:
        out = out.filter(ImageFilter.UnsharpMask(radius=1.5, percent=int(p['sharpness'] * 2), threshold=3))
    return out
