"""Pages of a PDF in the result: blank scans, a short report per page and the pages of every RAG chunk."""
from __future__ import annotations

import re

import numpy as np
from PIL import Image, ImageFilter

FEW_CHARS = 20


def is_blank(img: Image.Image) -> bool:
    """A scanned sheet without text or pictures: specks, paper shade and dark edges of the scanner do not count."""
    small = img.convert('L').resize((max(1, img.width // 2), max(1, img.height // 2)), Image.BILINEAR)
    a = np.asarray(small.filter(ImageFilter.MedianFilter(5))).astype(np.int16)
    dy, dx = a.shape[0] // 25, a.shape[1] // 25
    a = a[dy:a.shape[0] - dy, dx:a.shape[1] - dx]
    return a.size == 0 or np.median(a) > 120 and int((a < np.median(a) - 40).sum()) < 30


def nearly_empty(pages: list[dict]) -> str | None:
    """A warning about pages with something on them but almost no text in the result."""
    lost = [str(p['page']) for p in pages if p.pop('content', False) and p['characters'] < FEW_CHARS]
    if not lost:
        return None
    return ('page(s) ' + ', '.join(lost[:50]) + (' and more' if len(lost) > 50 else '')
            + ' have pictures or marks but almost no text was read: look at them')


def _bare(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, with the place of each one in the text."""
    at = [i for i, ch in enumerate(text) if ch.isalnum()]
    return ''.join(text[i] for i in at).lower(), at


def page_starts(md: str, texts: list[tuple[int, str]]) -> list[tuple[int, int]]:
    """(place in the Markdown, page number) for every page whose text is found there. The text changes on the way
    (joined words, removed headers), so a page is looked for by several short samples from its beginning."""
    whole, at = _bare(md)
    if len(whole) != len(at):       # a letter that becomes two in lower case: places would shift
        whole = ''.join(md[i].lower()[:1] for i in at)
    out, pos = [], 0
    for page, text in texts:
        bare = ''.join(ch.lower()[:1] for ch in text if ch.isalnum())
        if not bare:
            continue
        for skip in range(0, min(len(bare), 600), 15):
            sample = bare[skip:skip + 40]
            if len(sample) < 12 and skip:
                break
            found = whole.find(sample, pos)
            if found >= 0:
                start = max(pos, found - skip)
                out.append((at[start], page))
                pos = found + len(sample)
                break
    return out


def add_pages(chunks: list[dict], md: str, starts: list[tuple[int, int]]) -> list[dict]:
    """Gives every chunk `page` and `pageEnd`: the pages where its text begins and ends."""
    if not starts:
        return chunks
    whole = ''.join(ch.lower()[:1] for ch in md if ch.isalnum())
    at = [i for i, ch in enumerate(md) if ch.isalnum()]
    pos = 0

    def page_at(place: int) -> int:
        return next((p for start, p in reversed(starts) if start <= place), starts[0][1])

    for chunk in chunks:
        bare = ''.join(ch.lower()[:1] for ch in chunk['text'] if ch.isalnum())
        if bare:
            found = whole.find(bare, pos)
            begin = found if found >= 0 else pos
            end = min(begin + len(bare), len(at))
            first, last = page_at(at[min(begin, len(at) - 1)]), page_at(at[max(end - 1, 0)])
            pos = end
        else:
            first = last = page_at(at[min(pos, len(at) - 1)]) if at else starts[0][1]
        chunk['page'], chunk['pageEnd'] = first, last
    return chunks
