"""A second look at pages that give almost no text: pale print, yellowed paper, coloured covers. The same file is used by
document-to-markdown and image-to-text-ocr."""
from __future__ import annotations

import re

import numpy as np
from PIL import Image, ImageFilter

FEW_CHARS = 20
LONG_SIDE = 3508      # A4 at 300 dpi: a larger page is read no better, only longer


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
    return 'faint' if int((marks > max(10, 5 * noise)).sum()) > 400 * max(marks.size / 2_000_000, 0.25) else 'blank'
