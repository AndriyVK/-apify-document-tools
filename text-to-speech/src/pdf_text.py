"""Text of a PDF in reading order for a voice: punctuation in its place, headings and list items as paragraphs."""
from __future__ import annotations

import re
import statistics
import unicodedata

import pypdfium2.raw as raw

BULLET = re.compile(r'^\s*[\uf0b7\uf0a7\u2022\u25cf\u25aa\u25e6\u2023\u2043\u00b7]\s*')
END = re.compile(r'[.!?…:;]["»”)]?$')
HYPHEN = ('\ufffe', '\u00ad', '\x02')   # how PDFium marks a word cut at the line end


def _lines(tp) -> list[tuple[str, float, float]]:
    """[(line, letter height, right edge)] in PDFium's order, which follows columns. Some programs (LibreOffice among them) write
    the punctuation of a line after its words: the letters of such a line are put back by their place on the page."""
    out, cur = [], []
    for i in range(tp.count_chars()):
        c = chr(raw.FPDFText_GetUnicode(tp, i))
        if c in '\r\n':
            if cur:
                out.append(_line(cur))
                cur = []
        elif c != '\x00':
            left, bottom, right, top = tp.get_charbox(i, loose=True)
            cur.append((c, left, right, top - bottom))
    if cur:
        out.append(_line(cur))
    return [x for x in out if x[0].strip()]


def _line(chars) -> tuple[str, float, float]:
    solid = [x for x in chars if not x[0].isspace()]
    if not solid:
        return '', 0.0, 0.0
    edge = max(x[2] for x in solid)
    height = statistics.median(x[3] for x in solid) or 1.0
    text = ''.join(x[0] for x in chars)
    back = any(b[1] < a[1] - 0.5 * height for a, b in zip(solid, solid[1:]))
    if not back or any(unicodedata.bidirectional(x[0]) in ('R', 'AL', 'AN') for x in solid):
        return text, height, edge
    solid.sort(key=lambda x: x[1])
    text = solid[0][0]
    for a, b in zip(solid, solid[1:]):
        text += (' ' if b[1] - a[2] > 0.12 * height else '') + b[0]
    return text, height, edge


def pdf_text(pdf) -> str:
    """Paragraphs separated by blank lines."""
    paras, cur, cur_height, cur_edge = [], '', 0.0, 0.0
    for page in pdf:
        tp = page.get_textpage()
        lines = _lines(tp)
        widest = max((x[2] for x in lines), default=0)
        for text, height, edge in lines:
            item = bool(BULLET.match(text))
            text = re.sub(r'\s+', ' ', BULLET.sub('', text)).strip()
            if not text:
                continue
            if cur.endswith(HYPHEN):
                cur, cur_edge = cur[:-1] + text, edge
                continue
            resized = abs(height - cur_height) > 0.08 * max(height, cur_height)
            if cur and (item or resized and not text[0].islower() or END.search(cur) and cur_edge < 0.93 * widest):
                paras.append(cur)
                cur = ''
            cur = f'{cur} {text}' if cur else text
            cur_height, cur_edge = height, edge
    if cur:
        paras.append(cur)
    return '\n\n'.join(re.sub(r' +([,.;:!?…])(?=\s|$)', r'\1', p) for p in paras)
