"""A second look at pages that give almost no text: pale print, yellowed paper, coloured covers. The same file is used by
document-to-markdown and image-to-text-ocr."""
from __future__ import annotations

import re

import numpy as np
from PIL import Image, ImageFilter

FEW_CHARS = 20
LONG_SIDE = 3508      # A4 at 300 dpi: a larger page is read no better, only longer


def plain(img: Image.Image) -> Image.Image:
    """The picture marked to be handed to Tesseract without compression: a PNG of a page takes 0.1 s to write for nothing."""
    if getattr(img, 'mode', '') in ('L', 'RGB'):
        img.format = 'PPM'      # not BMP: it carries a resolution, and Tesseract then reads differently
    return img


def uneven_light(img: Image.Image) -> bool:
    """Paper lit from one side or lying on a table: a photo, not a scan (a scan has even light, 0.93 and more)."""
    small = img.convert('L')
    small.thumbnail((600, 600))
    paper = np.asarray(small.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(8)))
    dark, light = np.percentile(paper, (5, 95))
    return bool(dark < 0.9 * light)


def at_most(img: Image.Image, long_side: int) -> Image.Image:
    k = long_side / max(img.size)
    return img if k >= 1 else img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.BILINEAR)


def darker(img: Image.Image) -> np.ndarray:
    """How much darker every pixel of a grey page is than the paper around it: shade and colour of the paper cancel out."""
    img = img.filter(ImageFilter.MedianFilter(3))
    paper = img.resize((max(1, img.width // 16), max(1, img.height // 16)), Image.BILINEAR).filter(
        ImageFilter.MedianFilter(5)).resize(img.size, Image.BILINEAR)
    return np.asarray(paper).astype(np.int16) - np.asarray(img).astype(np.int16)


def stronger(img: Image.Image) -> Image.Image:
    """The page with its marks as dark as print on white paper, not larger than A4 at 300 dpi."""
    marks = darker(at_most(img.convert('L'), LONG_SIDE))
    top = max(float(np.percentile(marks, 99.5)), 10.0)
    return Image.fromarray((255 - np.clip(marks * (220 / top), 0, 255)).astype('uint8'))


def probe(strong: Image.Image) -> Image.Image:
    """A smaller copy, enough to see whether there is text: on paper grain Tesseract is several times faster with it."""
    return at_most(strong, LONG_SIDE * 2 // 3)


def few(text: str) -> bool:
    return len(re.findall(r'[^\W_]', text)) < FEW_CHARS


def sure_words(data: dict) -> int:
    """Words and numbers of three characters and more that Tesseract is sure of."""
    return sum(float(c) >= 70 and bool(re.search(r'[^\W_]{3,}', t or '')) for t, c in zip(data['text'], data['conf']))


def mean(data: dict) -> float | None:
    confs = [float(c) for t, c in zip(data['text'], data['conf']) if (t or '').strip() and float(c) >= 0]
    return sum(confs) / len(confs) if confs else None


def is_text(data: dict, had: str = '') -> bool:
    """Whether Tesseract's words are text and not paper grain: on real pages most words are read with confidence,
    on grain and stains hardly any."""
    words = [float(c) for t, c in zip(data['text'], data['conf']) if re.search(r'[^\W\d_]{3,}', t or '')]
    good = sum(c >= 70 for c in words)
    return good >= 3 and good > 2 * len(re.findall(r'[^\W\d_]{3,}', had)) and sum(words) / len(words) >= 50


def look(img: Image.Image) -> str:
    """'blank', 'faint' or 'ink'. A scanned sheet is blank when it has no text or pictures: specks, paper shade and dark
    edges of the scanner do not count. Pale marks (a worn-out ribbon, a weak copy) are 'faint': they are worth reading."""
    grey = img.convert('L')
    small = at_most(grey.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.BILINEAR), LONG_SIDE // 2)
    clean = small.filter(ImageFilter.MedianFilter(5))       # without specks
    a = np.asarray(clean).astype(np.int16)
    dy, dx = a.shape[0] // 25, a.shape[1] // 25
    inner = a[dy:a.shape[0] - dy, dx:a.shape[1] - dx]
    if inner.size == 0:
        return 'blank'
    spots = darker(clean)[dy:a.shape[0] - dy, dx:a.shape[1] - dx]
    marks = darker(small)[dy:a.shape[0] - dy, dx:a.shape[1] - dx]
    noise = 1.4826 * float(np.median(np.abs(marks - np.median(marks))))
    # compared with the paper around it: the shade of a photo or of a book fold is not ink; grain this strong is no paper
    if np.median(inner) <= 120 or noise > 5 or int((spots > 40).sum()) >= 30:
        return 'ink'
    # pale lines out of focus: weak marks, but wide ones, that stay when the grain is smoothed away
    soft, wide = (np.asarray(small.filter(ImageFilter.GaussianBlur(r))).astype(np.int16) for r in (3, 25))
    dy, dx = a.shape[0] // 16, a.shape[1] // 16
    if float(((wide - soft)[dy:a.shape[0] - dy, dx:a.shape[1] - dx] >= 4).mean()) > 0.015:
        return 'faint'
    # about 400 pixels (of 2 million) is less than one pale line of text and more than forty specks
    if int((marks > max(10, 5 * noise)).sum()) > 400 * max(marks.size / 2_000_000, 0.25):
        return 'faint'
    # a lone page number is less than that, but its marks stand together; grain, specks and a pressed-in stamp give no two such squares
    page = at_most(grey, LONG_SIDE)
    if min(page.size) < 5 * STEP:
        return 'blank'
    near = Image.fromarray((_dense(page, 20, 6) * 255).astype('uint8')).filter(ImageFilter.BoxBlur(2))      # squares of 25 around
    return 'faint' if np.asarray(near).max() >= 255 * 1.5 / 25 else 'blank'


STEP = 16           # pixels in a side of a square of `_dense`


def _dense(small: Image.Image, least: float, noises: float) -> np.ndarray:
    """Squares of the page with marks darker than the paper by `least` and by `noises` times its grain. Specks do not count."""
    marks = Image.fromarray(np.clip(darker(small) * 4, 0, 255).astype('uint8')).filter(ImageFilter.GaussianBlur(2))
    m = np.asarray(marks).astype(np.float32) / 4
    noise = 1.4826 * float(np.median(np.abs(m - np.median(m))))
    h, w = m.shape[0] // STEP, m.shape[1] // STEP
    dense = (m[:h * STEP, :w * STEP] > max(least, float(np.median(m)) + noises * noise)).reshape(h, STEP, w, STEP).mean(axis=(1, 3)) > 0.12
    dy, dx = h // 25 + 1, w // 25 + 1
    dense[:dy] = dense[h - dy:] = False
    dense[:, :dx] = dense[:, w - dx:] = False
    return dense


def marked_area(page: Image.Image) -> tuple[int, int, int, int] | None:
    """The only small place of an almost empty page with something on it: a stamp, one word, a page number. None when there
    is nothing or the marks lie all over the page."""
    small = at_most(page.convert('L'), LONG_SIDE)
    if min(small.size) < 5 * STEP:
        return None
    dense = _dense(small, 10, 6)
    rows, cols = np.flatnonzero(dense.any(axis=1)), np.flatnonzero(dense.any(axis=0))
    if not len(rows) or (rows[-1] - rows[0] + 1) * (cols[-1] - cols[0] + 1) > 0.3 * dense.size:
        return None
    k = page.width / small.width
    x0, y0 = cols[0] * STEP - 30, rows[0] * STEP - 30
    x1, y1 = (cols[-1] + 1) * STEP + 30, (rows[-1] + 1) * STEP + 30
    return max(int(x0 * k), 0), max(int(y0 * k), 0), min(int(x1 * k), page.width), min(int(y1 * k), page.height)


def only_there(page: Image.Image, box: tuple[int, int, int, int]) -> bool:
    """Whether there is nothing outside of `box`, not even the palest line: then there is nothing to read again."""
    small = at_most(page.convert('L'), LONG_SIDE)
    dense = _dense(small, 2, 4)
    k = small.width / page.width / STEP
    x0, y0, x1, y1 = (v * k for v in box)
    dense[max(int(y0) - 1, 0):int(y1) + 2, max(int(x0) - 1, 0):int(x1) + 2] = False
    # paper grain gives single squares here and there, a pale word eight and more in neighbouring rows
    rows = dense.sum(axis=1)
    return int(np.convolve(rows, np.ones(3, int)).max()) < 8
