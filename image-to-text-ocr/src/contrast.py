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
