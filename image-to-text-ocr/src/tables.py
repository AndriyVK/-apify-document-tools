"""Tables on scanned images: ruled grids found from their lines, tables without rules from word positions.
Shared with the document-to-markdown Actor (src/convert.py there); keep both copies in step."""
from __future__ import annotations

import os
import re
import statistics
import subprocess
import tempfile

import numpy as np
import pytesseract
from PIL import Image, ImageFilter, ImageOps

from .contrast import plain
from .codes import TO_CYR, CodeCheck, fix_code_columns


class ConversionError(Exception):
    pass


BL_MIN_ROWS = 3

BL_MIN_COLS = 3

GRID_DARK = 170          # pixel value below which a pixel counts as ink

GRID_MIN_ROWS = 2        # data rows + header -> at least 3 horizontal lines

GRID_MIN_COLS = 2

_DIGIT_LOOKALIKE = str.maketrans({'З': '3', 'з': '3', 'О': '0', 'о': '0', 'O': '0', 'o': '0', 'l': '1', 'I': '1',
                                  '|': '1', 'б': '6', 'Б': '6'})

_NUMERO = re.compile(r'^(?:№|N[oо°º2]|М[оеo]|Ne|Nе|N)\.?$')

_CYRILLIC_LANGS = {'ukr', 'rus', 'bel', 'bul', 'srp', 'mkd'}

_LATIN_LANGS = {'eng', 'deu', 'fra', 'spa', 'ita', 'por', 'pol', 'nld', 'ces'}

_wordlists: dict[str, set[str]] = {}



def _tesseract(img: Image.Image, langs: str, psm: int, extra: str = '') -> str:
    try:
        return pytesseract.image_to_string(plain(img), lang=langs, config=f'--psm {psm} {extra}'.strip())
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e


def _tesseract_data(img: Image.Image, langs: str) -> dict:
    try:
        return pytesseract.image_to_data(plain(img), lang=langs, config='--psm 3', output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e


def _find_borderless(d: dict) -> list[tuple[list[int], list[int]]]:
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text'])
             if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < BL_MIN_ROWS * BL_MIN_COLS:
        return []
    hmed = statistics.median(w[3] - w[1] for w in words)
    rows = []   # [y_center_sum, count, words]
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        yc = (w[1] + w[3]) / 2
        if rows and abs(yc - rows[-1][0] / rows[-1][1]) < 0.6 * hmed:
            rows[-1][0] += yc
            rows[-1][1] += 1
            rows[-1][2].append(w)
        else:
            rows.append([yc, 1, [w]])
    gap = 0.9 * hmed
    lines = []
    for _, _, ws in rows:
        ws.sort()
        segs = [[ws[0][0], ws[0][2]]]
        for w in ws[1:]:
            if w[0] - segs[-1][1] > gap:
                segs.append([w[0], w[2]])
            else:
                segs[-1][1] = max(segs[-1][1], w[2])
        lines.append((min(w[1] for w in ws), max(w[3] for w in ws), segs))
    tables, run = [], []
    for ln in lines + [None]:
        if ln is not None and len(ln[2]) >= BL_MIN_COLS and (not run or ln[0] - run[-1][1] < 2.5 * hmed):
            run.append(ln)
            continue
        if len(run) >= BL_MIN_ROWS:
            tables.append(run)
        run = [ln] if ln is not None and len(ln[2]) >= BL_MIN_COLS else []
    grids = []
    for run in tables:
        spans = sorted([a, b] for _, _, segs in run for a, b in segs)
        cols = [spans[0]]
        for a, b in spans[1:]:
            if a - cols[-1][1] > 0.5 * hmed:
                cols.append([a, b])
            else:
                cols[-1][1] = max(cols[-1][1], b)
        if len(cols) < BL_MIN_COLS:
            continue
        pad = int(0.3 * hmed)
        xs = [cols[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(cols, cols[1:])] + [cols[-1][1] + pad]
        ys = ([run[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(run, run[1:])] + [run[-1][1] + pad])
        ys, xs = _apart(sorted(ys)), _apart(sorted(xs))      # handwriting and ornaments give rows without height
        if len(ys) > BL_MIN_ROWS and len(xs) > BL_MIN_COLS:
            grids.append((ys, xs))
    return grids


def _has_rule(img: Image.Image) -> bool:
    """A long horizontal dark run (any table rule; on a page skewed by up to ~3 deg it is still >= w/12)."""
    small = np.asarray(img.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.BILINEAR)) < GRID_DARK
    wide = small | np.roll(small, 1, axis=1) | np.roll(small, -1, axis=1)
    return bool(_runs(wide, max(40, small.shape[1] // 24)).any())


def _deskew(img: Image.Image) -> Image.Image:
    """Rotate by the angle (-3..3 deg) that makes text lines and rules sharpest in the row profile. A rough search on
    a small copy, then an exact one: at 0.1 deg a thin rule across the page already leaves its pixel row."""
    small = img.resize((max(1, img.width // 4), max(1, img.height // 4)), Image.BILINEAR)
    known = getattr(img, '_straightened', None)
    if known is not None:           # rules were looked for first, words without rules after that
        return known
    scores: dict[int, float] = {}

    def look_at(tenth: int) -> float:
        if tenth not in scores:
            ink = np.asarray(small.rotate(tenth / 10, resample=Image.BILINEAR, fillcolor=255)) < GRID_DARK
            prof = ink.sum(axis=1).astype(np.float64)
            scores[tenth] = float(((prof[1:] - prof[:-1]) ** 2).sum())
        return scores[tenth]

    for tenth in range(-30, 31, 2):         # every second angle, then the neighbours of the best ones
        look_at(tenth)
    for tenth in sorted(scores, key=scores.get, reverse=True)[:4]:
        for near in (tenth - 1, tenth + 1):
            if -30 <= near <= 30:
                look_at(near)
    best_angle = max(sorted(scores), key=scores.get) / 10
    exact = _exact_angle(img, best_angle)
    if abs(exact - best_angle) > 0.02 or not best_angle:
        best_angle = exact
    if abs(best_angle) < 0.03:
        img._straightened = img
        return img
    straight = img.rotate(best_angle, resample=Image.BICUBIC, fillcolor=255)
    straight.info['deskew_angle'] = best_angle
    img._straightened = straight
    return straight


def _exact_angle(img: Image.Image, rough: float) -> float:
    """The angle near `rough` to about 0.01 deg: the page is cut into vertical strips, their row profiles are shifted
    as the rotation would shift them and summed up. No image is rotated, so a straight page has no advantage."""
    ink = (np.asarray(img) < GRID_DARK).astype(np.float32)
    h, w = ink.shape
    edges = np.linspace(0, w, min(64, w) + 1).astype(int)
    strips = np.stack([ink[:, a:b].sum(axis=1) for a, b in zip(edges, edges[1:])])
    centers, ys = (edges[:-1] + edges[1:]) / 2 - w / 2, np.arange(h, dtype=np.float32)

    def score(angle: float) -> float:
        shift = np.tan(np.radians(angle)) * centers
        prof = sum(np.interp(ys + s, ys, strip) for s, strip in zip(shift, strips))
        return float((np.diff(prof) ** 2).sum())

    for step in (0.05, 0.01):
        rough = max((rough + k * step for k in range(-4, 5)), key=score)
    return round(rough, 3)


def _runs(mask: np.ndarray, length: int) -> np.ndarray:
    """Per row of a boolean mask: True where a run of >= length True values ends (window sum test)."""
    cs = np.cumsum(mask, axis=1, dtype=np.int32)
    cs = np.concatenate([np.zeros((mask.shape[0], 1), np.int32), cs], axis=1)
    return (cs[:, length:] - cs[:, :-length]) >= length


def _segments(idx: np.ndarray, gap: int = 2) -> list[tuple[int, int]]:
    """Sorted indices -> (first, last) groups of neighbours."""
    out = []
    for i in idx.tolist():
        if out and i - out[-1][1] <= gap:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


def _apart(lines: list[int], least: int = 12) -> list[int]:
    """Rules at least `least` pixels from the one before (a millimetre at 300 dpi)."""
    out = lines[:1]
    out += [v for i, v in enumerate(lines) if i and v - lines[i - 1] >= least]
    return out


def _find_grids(img: Image.Image) -> list[tuple[list[int], list[int]]]:
    """Ruled tables as (row line y's, column line x's), top to bottom. Empty when there is no full grid."""
    ink = np.asarray(img) < GRID_DARK
    h, w = ink.shape
    wide, tall = ink.copy(), ink.copy()
    for d in (1, 2):     # bridge breaks of up to 4 px in a rule
        wide |= np.roll(ink, d, axis=1) | np.roll(ink, -d, axis=1)
        tall |= np.roll(ink, d, axis=0) | np.roll(ink, -d, axis=0)
    min_h = max(80, w // 12)
    hrun = _runs(wide, min_h)
    hlines = []
    for y0, y1 in _segments(np.flatnonzero(hrun.any(axis=1))):
        if y1 - y0 > 12:     # a solid block (photo, black bar), not a rule
            continue
        xs = np.flatnonzero(hrun[y0:y1 + 1].any(axis=0))
        hlines.append(((y0 + y1) // 2, int(xs.min()), int(xs.max()) + min_h))
    grids, used = [], set()
    for i in sorted(range(len(hlines)), key=lambda k: hlines[k][1] - hlines[k][2]):   # longest rule first
        if i in used:
            continue
        y, x0, x1 = hlines[i]
        # a rule of the same table lies inside its width and spans most of it (noise can cut a rule's end)
        group = [j for j, (yy, a, b) in enumerate(hlines)
                 if j not in used and a >= x0 - 15 and b <= x1 + 15 and b - a >= 0.6 * (x1 - x0)]
        rows = sorted(hlines[j][0] for j in group)
        if len(rows) < GRID_MIN_ROWS + 1:
            continue
        top, bottom = rows[0], rows[-1]
        # column rules: ink from the top rule to the bottom one, looked for only inside the table box
        left = max(0, x0 - 15)
        box = tall[top + 3:bottom - 2, left:min(w, x1 + 15)]
        if box.shape[0] < 10:
            continue
        box = box | np.roll(box, 1, axis=1) | np.roll(box, -1, axis=1)      # a rule may lean by a pixel or two
        full = np.flatnonzero(box.mean(axis=0) >= 0.9)
        cols = [left + (c0 + c1) // 2 for c0, c1 in _segments(full) if c1 - c0 <= 12]
        if len(cols) < GRID_MIN_COLS + 1 or cols[0] > x0 + 15 or cols[-1] < x1 - 15:
            continue
        rows, cols = _apart(rows), _apart(cols)     # a chart's hatching or a double rule leaves no room for text
        if len(rows) < GRID_MIN_ROWS + 1 or len(cols) < GRID_MIN_COLS + 1:
            continue
        used.update(group)
        grids.append((rows, cols))
    return sorted(grids, key=lambda g: g[0][0])


def _to_straight(data: dict, img: Image.Image, straight: Image.Image) -> dict:
    """Words read on the page as scanned, with boxes moved to where they are on the straightened page: text
    outside tables keeps Tesseract's own reading (straightening resamples the image and can change a comma)."""
    angle = straight.info.get('deskew_angle', 0.0) if straight is not img else 0.0
    if not angle:
        return data
    a = np.radians(angle)
    cx, cy = img.width / 2, img.height / 2
    out = dict(data)
    out['left'], out['top'] = [], []
    for x, y, w, h in zip(data['left'], data['top'], data['width'], data['height']):
        xc, yc = x + w / 2 - cx, y + h / 2 - cy
        nx, ny = cx + xc * np.cos(a) + yc * np.sin(a), cy - xc * np.sin(a) + yc * np.cos(a)
        out['left'].append(int(nx - w / 2))
        out['top'].append(int(ny - h / 2))
    return out


TALLEST = 30_000
HOPELESS = 45       # mean confidence of the cells


def _read_sheet(cells: list[Image.Image], langs: str, confs: list[float] | None = None) -> list[tuple[str, bool]]:
    """Cells in one Tesseract call: a sheet of cells one under another (a call per cell is ~30 times slower).
    Per cell: its text and whether it looks misread (stray marks, a lone letter, letters in a number).
    `confs` gets the confidence of every word."""
    pads = [ImageOps.expand(c, border=20, fill=255) for c in cells]
    high = 0
    for n, p in enumerate(pads):        # a big table: Tesseract takes no picture higher than 32767 pixels
        high += p.height + 30
        if n and high > TALLEST:
            return _read_sheet(cells[:n], langs, confs) + _read_sheet(cells[n:], langs, confs)
    sheet = Image.new('L', (max(p.width for p in pads), sum(p.height + 30 for p in pads)), 255)
    spans, y = [], 0
    for p in pads:
        sheet.paste(p, (0, y))
        spans.append((y, y + p.height))
        y += p.height + 30
    try:
        d = pytesseract.image_to_data(plain(sheet), lang=langs, config='--psm 6 -c preserve_interword_spaces=1',
                                      output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e
    words = [[] for _ in cells]
    for i, t in enumerate(d['text']):
        if d['level'][i] != 5 or not t.strip():
            continue
        yc = d['top'][i] + d['height'][i] / 2
        k = next((n for n, (a, b) in enumerate(spans) if a <= yc < b), None)
        if k is not None:
            words[k].append((d['left'][i], t.strip()))
            if confs is not None:
                confs.append(float(d['conf'][i]))
    out = []
    for ws in words:
        ws.sort()
        kept = [t for _, t in ws if re.search(r'[^\W_]', t)]
        text = ' '.join(kept).strip(' |_:;`\'"(')
        bad = (len(kept) != len(ws) or (len(text) == 1 and not text.isdigit())
               or bool(re.search(r'\d', text) and re.search(r'[^\d\s.,\-]', text)
                       and not re.search(r'[^\W\d_]{2}', text))
               or bool(re.search(r'\d[.,;:]$|^[^\w-]|^\d{4,}(?:[.,]\d+)?$', text)))   # '2500': gap lost?
        out.append((text, bad))
    return out


def _has_text(cell: Image.Image) -> bool:
    """Ink of at least one letter in the cell, not only scan specks or a piece of a rule at its edge."""
    ink = np.asarray(cell.filter(ImageFilter.MedianFilter(5)))[4:-4, 4:-4] < 128
    return ink.size > 0 and int(ink.sum()) >= 40


def _dash(cell: Image.Image) -> bool:
    """A cell with nothing but a dash in its middle: Tesseract does not see it, and "no price" looks like a lost price."""
    ink = np.asarray(cell.filter(ImageFilter.MedianFilter(3)))[3:-3, 3:-3] < 150
    if ink.shape[0] < 12 or ink.shape[1] < 12:
        return False
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(ys):
        return False
    high, wide = ys[-1] - ys[0] + 1, xs[-1] - xs[0] + 1
    return bool(high <= 0.2 * ink.shape[0] and 2 * high <= wide <= min(0.5 * ink.shape[1], 1.5 * ink.shape[0])
                and ink[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1].mean() > 0.7
                and 0.25 * ink.shape[0] < (ys[0] + ys[-1]) / 2 < 0.8 * ink.shape[0] and xs[0] > 1 and xs[-1] < ink.shape[1] - 2)


TWINS = set('вгґжзиклмнопстухцчшщэюяcosvwxz')     # small letters of the shape and without tails of their capitals


def _capital(cell: Image.Image, text: str, expected: bool = False) -> str:
    """'тасьма' for 'Тасьма': the shape of both letters is the same, only the height tells. Changed when the first letter is clearly
    higher than the second one, which has no tail or stroke above the line; less is enough when a capital is `expected`."""
    if len(text) < 2 or text[0] not in TWINS or text[1] not in TWINS | set('аеaemnru'):
        return text
    ink = np.asarray(cell)[4:-4, 4:-4] < 128
    if not ink.any():
        return text
    dark = np.flatnonzero(ink.sum(axis=0) >= 1)
    parts = np.split(dark, np.flatnonzero(np.diff(dark) > 1) + 1)
    parts = [p for p in parts if ink[:, p[0]:p[-1] + 1].sum() >= 12]
    if len(parts) < 2:
        return text
    (top, low), (top2, low2) = ((rows[0], rows[-1]) for rows in (np.flatnonzero(ink[:, p[0]:p[-1] + 1].any(axis=1)) for p in parts[:2]))
    high, small = low - top + 1, low2 - top2 + 1
    wide = parts[1][-1] - parts[1][0] + 1
    if small >= (8 if expected else 11) and (1.17 if expected else 1.3) * small <= high <= 1.7 * small and abs(low - low2) <= 0.15 * small + 1 and wide <= 1.7 * small:
        return text[0].upper() + text[1:]
    return text


def _read_table(crops, langs: str, check: CodeCheck | None = None) -> list[list[str]]:
    """All cells in one call; cells that look misread are read again in one call with scan specks filtered
    out, and only those still in doubt one by one."""
    flat = [c for row in crops for c in row]
    check = check or CodeCheck()
    before = len(check.cell_confs)
    first = _read_sheet(flat, langs, check.cell_confs)
    texts = [t for t, _ in first]
    confs, n = check.cell_confs[before:], len(crops[0])
    if len(flat) >= 100 and confs and sum(confs) / len(confs) < HOPELESS and sum(bad for _, bad in first) >= 0.4 * sum(bool(t) for t in texts):
        # too blurred: reading every cell three times more gives nothing and takes most of the time
        check.cells += sum(map(bool, texts))
        check.unsure += sum(map(bool, texts))
        return [texts[r * n:(r + 1) * n] for r in range(len(crops))]
    doubt = [k for k, (text, bad) in enumerate(first) if bad or not text and _has_text(flat[k])]
    if doubt:
        again = _read_sheet([flat[k].filter(ImageFilter.MedianFilter(3)) for k in doubt], langs)
        still = []
        for k, (text, bad) in zip(doubt, again):
            old = texts[k]
            same = re.sub(r'\s', '', text) == re.sub(r'\s', '', old)
            if text and (not bad or not old or (same and text.count(' ') > old.count(' '))):
                texts[k] = text
            else:
                still.append(k)
        for k in still[:6]:   # rare: a few cells at most
            texts[k] = _read_cell(flat[k], langs) or texts[k]
    table = [texts[r * n:(r + 1) * n] for r in range(len(crops))]
    _even_thousands(table, crops, langs)
    for r, row in enumerate(table):
        for c, cell in enumerate(row):
            row[c] = _gap_thousands(crops[r][c], cell)
    heads = [cell[0].isupper() for cell in table[0] if cell[:1].isalpha()]
    for c, text in enumerate(table[0]):         # before the numbers are named by their columns
        if text[:1].islower():
            word = text.split()[0]
            below = word[0].upper() + word[1:] in {row[c].split()[0] for row in table[1:] if row[c].strip()}
            table[0][c] = _capital(flat[c], text, below or len(heads) >= 4 and sum(heads) >= 0.6 * len(heads))
    before = len(check.numbers)
    numbers = _check_numbers(table, crops, langs, check)
    marks, likely = [], set()
    _cyrillic_cells(table, crops, langs, marks, likely, check.alphabet, numbers)
    first_words = [{row[c].split()[0] for row in table if row[c].strip()} for c in range(n)]
    for k, cell in enumerate(flat):
        text = table[k // n][k % n]
        if k >= n and text[:1].islower():      # the same word has a capital in another row
            word = text.split()[0]
            table[k // n][k % n] = _capital(cell, text, word[0].upper() + word[1:] in first_words[k % n])
        if len(table[k // n][k % n]) <= 4 and _dash(cell):       # a long one is read as 'ee'
            table[k // n][k % n] = '-'
    check.odd_numbers(table, lambda r, c: _has_text(crops[r][c]))
    check.cells += sum(bool(cell) for row in table for cell in row)
    check.unsure += len(check.numbers) - before
    check.add(table, marks, likely)
    return table


def _read_cell(cell: Image.Image, langs: str) -> str:
    """A cell as one text line. Scan specks read as stray marks ('З -'): read again with specks filtered out
    (not always: the filter can close the thousands gap in '2 500')."""
    def read(im):
        raw = _tesseract(ImageOps.expand(im, border=20, fill=255), langs, 7, '-c preserve_interword_spaces=1')
        return re.sub(r'\s+', ' ', raw).strip(), _clean_cell(raw)
    raw, text = read(cell)
    if raw != text or (len(text) == 1 and not text.isdigit()):
        _, again = read(cell.filter(ImageFilter.MedianFilter(3)))
        if again and re.sub(r'\s', '', again) != re.sub(r'\s', '', text):
            return again
        if again and again.count(' ') > text.count(' '):   # same characters: keep the reading with the gaps
            return again
    return text


def _cyrillic_cells(table, crops, langs: str, doubts=None, likely=None, alphabet: str = 'auto',
                    numbers=frozenset()) -> None:
    """With Latin and Cyrillic languages together, a short cell of a Cyrillic table is often read as Latin
    ('шт.' -> 'LUT.', 'М500' -> 'M500'). Such a cell is read again with the Cyrillic languages only and the new
    reading is kept when its words are words of those languages."""
    parts = langs.split('+')
    cyr = [x for x in parts if x in _CYRILLIC_LANGS]
    if not cyr or not set(parts) & _LATIN_LANGS:
        return
    text = ' '.join(c for r in table for c in r)
    n_cyr, n_lat = len(re.findall(r'[\u0400-\u04ff]', text)), len(re.findall(r'[A-Za-z]', text))
    lat = [x for x in parts if x in _LATIN_LANGS]
    codes = fix_code_columns(table, lambda cells, latin: [t for t, _ in _read_sheet(
        [crops[r][c] for r, c in cells], '+'.join(lat if latin else cyr))], n_cyr >= 1.5 * n_lat, doubts, likely, alphabet)
    if n_cyr < 1.5 * n_lat:
        return
    words = [_wordlist(x) for x in cyr]
    latin = [(r, c) for r, row in enumerate(table) for c, cell in enumerate(row)
             if (r, c) not in codes and (r, c) not in numbers and re.search(r'[A-Za-z]', cell)]
    if not latin:
        return
    for (r, c), (again, _) in zip(latin, _read_sheet([crops[r][c] for r, c in latin], '+'.join(cyr))):
        letters = [re.sub(r'[^\w]|\d|_', '', w).lower() for w in again.split()]
        if len(re.findall(r'\d', again)) < len(re.findall(r'\d', table[r][c])):      # digits got lost
            continue
        if not re.search(r'[^\W\d_]', again):     # 'M' (metres) read again as '17': only the alphabet was in question
            if len(table[r][c]) == 1:
                table[r][c] = table[r][c].translate(TO_CYR)
            continue
        if again and not re.search(r'[A-Za-z]', again) and all(
                not w or any(w in d for d in words) for w in letters):
            table[r][c] = again


def _clean_cell(text: str) -> str:
    """One cell read as a line: parts after a wide gap that hold no letter or digit are scan specks."""
    parts = [p for p in re.split(r'\s{3,}', text.strip()) if re.search(r'\w', p)]
    tokens = re.sub(r'\s+', ' ', ' '.join(parts)).split()
    while tokens and not re.search(r'\w', tokens[0]):    # stray marks at the edges: '- (', '|'
        tokens.pop(0)
    while tokens and not re.search(r'\w', tokens[-1]):
        tokens.pop()
    return ' '.join(tokens).strip(' |_:;`\'"(')


def _fix_columns(table: list[list[str]]) -> list[list[str]]:
    """In a column of numbers, letters that look like digits are digits ('З' -> '3'); its header read as
    'Мо' / 'No' is the number sign '№'."""
    if len(table) < 3:
        return table
    width = max(len(r) for r in table)
    for c in range(width):
        cells = [r[c] for r in table[1:] if c < len(r) and r[c]]
        numeric = [x for x in cells if re.fullmatch(r'[\d\s.,\-]+', x)]
        if not cells or len(numeric) * 2 < len(cells):
            continue
        for r in table[1:]:
            if c < len(r) and r[c]:
                r[c] = re.sub(r'^[^\w\-]+|[^\w]+$', '', r[c]) or r[c]   # '412,00.' -> '412,00'
            if c < len(r) and r[c] and r[c] not in numeric:
                fixed = r[c].translate(_DIGIT_LOOKALIKE)
                if re.fullmatch(r'[\d\s.,\-]+', fixed) and re.search(r'\d', r[c]):
                    r[c] = fixed
                elif re.fullmatch(r'[\d\s.,\-]+', fixed) and len(r[c]) <= 2:
                    r[c] = fixed
        if c < len(table[0]) and _NUMERO.match(table[0][c]) and all(re.fullmatch(r'\d+', x) for x in
                                                                     (r[c] for r in table[1:] if c < len(r) and r[c])):
            table[0][c] = '№'
    return table


def table_to_markdown(rows) -> str:
    width = max(len(r) for r in rows)
    clean = [[_cell(c) for c in list(r) + [''] * (width - len(r))] for r in rows]
    lines = ['| ' + ' | '.join(clean[0]) + ' |', '| ' + ' | '.join(['---'] * width) + ' |']
    lines += ['| ' + ' | '.join(r) + ' |' for r in clean[1:]]
    return '\n'.join(lines)


def _cell(c) -> str:
    return re.sub(r'\s+', ' ', str(c or '')).replace('|', '\\|').strip()


def _wordlist(lang: str) -> set[str]:
    """Words of Tesseract's dictionary for a language (lower case), read once from its traineddata."""
    if lang in _wordlists:
        return _wordlists[lang]
    words: set[str] = set()
    try:
        tessdata = os.environ.get('TESSDATA_PREFIX') or _tessdata_dir()
        src = os.path.join(tessdata, f'{lang}.traineddata')
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, lang)
            subprocess.run(['combine_tessdata', '-e', src, base + '.lstm-word-dawg', base + '.lstm-unicharset'],
                           capture_output=True, timeout=60, check=True)
            subprocess.run(['dawg2wordlist', base + '.lstm-unicharset', base + '.lstm-word-dawg', base + '.txt'],
                           capture_output=True, timeout=120, check=True)
            with open(base + '.txt', encoding='utf-8') as f:
                words = {w.strip().lower() for w in f if w.strip()}
    except Exception:  # noqa: BLE001 - no dictionary means no correction, never a failed conversion
        words = set()
    _wordlists[lang] = words
    return words


def _tessdata_dir() -> str:
    out = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, timeout=30)
    m = re.search(r'"([^"]+)"', out.stdout + out.stderr)
    return m.group(1) if m else '/usr/share/tesseract-ocr/5/tessdata'


_GROUPED = re.compile(r'\d{1,3}(?:([ .,])\d{3})+(?:([.,])\d+)?')


def _even_thousands(table, crops, langs: str) -> None:
    """In a column where numbers group thousands with a space ('74 160,00'), a number grouped with a dot
    ('40.530,00') is most likely a misread gap: read again, and when the digits stay the same, group it like
    the rest of the column. A column that really uses dots is left alone."""
    for c in range(len(table[0])):
        styles = {}
        for r in range(1, len(table)):
            m = _GROUPED.fullmatch(table[r][c]) if c < len(table[r]) else None
            if m:
                styles[r] = (m.group(1), m.group(2))
        if len(styles) < 3:
            continue
        seps = [g for g, _ in styles.values()]
        main = max(set(seps), key=seps.count)
        if main != ' ' or seps.count(main) * 2 <= len(seps):
            continue
        for r, (g, dec) in styles.items():
            if g == main or g == dec:
                continue
            old = table[r][c]
            again = _read_cell(crops[r][c].filter(ImageFilter.MedianFilter(3)), langs)
            same = re.sub(r'\D', '', again) == re.sub(r'\D', '', old)
            if same and _GROUPED.fullmatch(again) and _GROUPED.fullmatch(again).group(1) == main:
                table[r][c] = again
            else:
                head, _, tail = old.rpartition(dec) if dec else (old, '', '')
                table[r][c] = head.replace(g, main) + (dec + tail if dec else '')


_NUMBER = re.compile(r'[-+]?\d[\d\s.,]*%?')


def _letters_only(text: str) -> bool:
    """A few letters in a column of numbers are a misread number; a word ('договірна') can be meant."""
    return bool(re.search(r'[^\W\d_]', text)) and not re.search(r'\d', text) and len(text) <= 4


def _digits(crop: Image.Image, lang: str) -> str:
    """A cell read as a number and nothing else. A lone digit is sometimes not seen at all, then once more as one word
    cut out close to its ink."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(xs):
        return ''
    close = crop.crop((max(0, xs[0] - 3), max(0, ys[0] - 3), xs[-1] + 4, ys[-1] + 4))
    for part, mode in ((crop, 7), (close, 8)):
        big = part.resize((part.width * 2, part.height * 2), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
        text = _tesseract(ImageOps.expand(big, border=20, fill=255), lang, mode,
                          '-c tessedit_char_whitelist=0123456789,.').strip()
        if text:
            return text
    return ''


def _narrow(crop: Image.Image, letters: int) -> bool:
    """Fewer signs than letters were read, and each as narrow as a digit ('шт' run together is wider than tall)."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    signs = _glyphs(crop)
    return 0 < signs < letters / 1.5 and xs[-1] - xs[0] + 1 <= 0.8 * signs * (ys[-1] - ys[0] + 1)


def _glyphs(crop: Image.Image) -> int:
    """Separate signs side by side in a cell."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    return len(_segments(np.flatnonzero(ink.any(axis=0)), gap=1))


def _check_numbers(table, crops, langs: str, check: CodeCheck) -> set[tuple[int, int]]:
    """Columns of numbers are read a second time from a slightly smoothed image: noise turns '72' into '12', and
    nothing in the text shows it. Where the readings differ, a third one decides and the number goes to the warnings.
    Returns the cells of these columns: no other step reads them again."""
    lang = next((x for x in langs.split('+') if x in _LATIN_LANGS), langs)
    cells, odd, alone = [], [], set()
    for c in range(len(table[0]) if len(table) > 2 else 0):
        column = [(r, c) for r in range(1, len(table)) if table[r][c]]
        if sum(bool(_NUMBER.fullmatch(table[r][c])) for r, c in column) >= max(2, 0.6 * len(column)):
            column = [rc for rc in column if len(table[rc[0]][c]) <= 20]
            cells += column
            if table[0][c] == 'Кость':      # 'К-сть' (quantity), the hyphen got lost
                table[0][c] = 'К-сть'
        elif sum(not re.search(r'\d', table[r][c]) for r, c in column) >= max(3, 0.6 * len(column)):
            odd += [(r, c) for r, c in column if _NUMBER.fullmatch(table[r][c])]     # 'м' read as '17' among units

    def read(where, image_filter, lang=lang):
        return [t for t, _ in _read_sheet([crops[r][c].filter(image_filter) for r, c in where], lang)]

    for c in range(len(table[0]) if len(table) > 2 else 0):      # '1' alone in its column read as 'al'
        for r in range(1, len(table)):
            text = table[r][c]
            if 1 < len(text) and _letters_only(text) and (r, c) not in cells and _narrow(crops[r][c], len(text)):
                digits = _digits(crops[r][c], lang)
                if _NUMBER.fullmatch(digits) and len(digits) == _glyphs(crops[r][c]):
                    check.numbers.append(f'{table[0][c]} {digits}'.strip())
                    table[r][c] = digits
                    alone.add((r, c))
    if odd:
        for (r, c), new in zip(odd, read(odd, ImageFilter.GaussianBlur(1), langs)):
            if new and not re.search(r'\d', new):
                check.numbers.append(f'{table[0][c]} {new} or {table[r][c]}'.strip())
                table[r][c] = new
            elif sum(len(row[c]) <= 5 for row in table[1:]) > 0.8 * (len(table) - 1):      # a column of units
                check.numbers.append(f'{table[0][c]} {table[r][c]}'.strip())
    if not cells:
        return set(cells) | alone

    def bare(text):
        return re.sub(r'\s', '', text).rstrip('.,').replace(',', '.')

    second = dict(zip(cells, read(cells, ImageFilter.GaussianBlur(1))))
    differ = [(r, c) for r, c in cells if bare(second[r, c]) != bare(table[r][c]) or _letters_only(table[r][c])]
    if not differ:
        return set(cells) | alone
    third = dict(zip(differ, read(differ, ImageFilter.MedianFilter(3))))
    for r, c in differ:
        old, new = table[r][c], second[r, c]
        if not _NUMBER.fullmatch(new) or _NUMBER.fullmatch(old) and bare(third[r, c]) == bare(old):
            old, new = new, old
        if _letters_only(new):      # '77' read as 'УМ' twice: only digits are allowed now
            digits = _digits(crops[r][c], lang)
            new = digits if _NUMBER.fullmatch(digits) else new
        table[r][c] = new
        if _NUMBER.fullmatch(new) or _NUMBER.fullmatch(old) or _letters_only(new):
            check.numbers.append(f'{table[0][c]} {new}'.strip() + (f' or {old}' if _NUMBER.fullmatch(old) else ''))
    return set(cells) | alone


def _find_loose(d: dict, img: Image.Image | None = None) -> list[tuple[list[int], list[int]]]:
    """Tables without rules: those with full rows and those that only the heading shows ("Name | Fact | Lack | Note"
    over rows with one or two cells filled). `img`: the straightened page, to find columns that Tesseract left out."""
    full, out = _find_borderless(d), []
    for rows, cols in _find_sparse(d):
        same = [g for g in full if g[0][0] < rows[-1] and g[0][-1] > rows[0]]
        if any(len(g[0]) >= len(rows) for g in same):
            continue
        full = [g for g in full if g not in same]
        out.append(_widen(img, rows, cols) if img is not None else (rows, cols))
    return sorted(full + out, key=lambda g: g[0][0])


def _word_rows(words, tolerance: float):
    """Lines of words as (top, bottom, parts far from each other) and the usual height of a word. A column of row
    numbers is often read as one line turned on its side: such tall boxes are left out."""
    height = statistics.median(w[3] - w[1] for w in words)
    lines = []
    for w in sorted((w for w in words if w[3] - w[1] < 2 * height), key=lambda w: (w[1] + w[3]) / 2):
        yc = (w[1] + w[3]) / 2
        if lines and yc - lines[-1][0] < tolerance * height:
            lines[-1][1].append(w)
        else:
            lines.append((yc, [w]))
    rows = []
    for _, ws in lines:
        parts = []
        for a, _, b, _ in sorted(ws):
            if parts and a - parts[-1][1] <= 1.8 * height:
                parts[-1][1] = max(parts[-1][1], b)
            else:
                parts.append([a, b])
        usual = [w for w in ws if w[3] - w[1] < 1.45 * height] or ws        # two row numbers in one box are taller
        rows.append((min(w[1] for w in usual), max(w[3] for w in usual), parts))
    return rows, height


def _may_be_sparse(d: dict) -> bool:
    """A quick look at the page before it is straightened: is there a line of four parts and enough rows under it?"""
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text']) if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < 8:
        return False
    rows, _ = _word_rows(words, 1.2)
    return any(len(parts) >= 4 for _, _, parts in rows[:-4])


def _even_steps(rows) -> list[int] | None:
    """Tops of table rows. They go at an even step, unlike lines of an advertisement; where Tesseract skipped a whole
    row, the step is double and the row is put back. None when the lines are uneven."""
    tops = [r[0] for r in rows]
    steps = [b - a for a, b in zip(tops, tops[1:])]
    step = statistics.median_low(steps)
    out, lost = [tops[0]], 0
    for top in tops[1:]:
        gap = top - out[-1]
        times = round(gap / step) if step else 0
        if not 1 <= times <= 3 or abs(gap - times * step) > 0.3 * step:
            return None
        lost += times - 1
        base = out[-1]
        out += [round(base + gap * k / times) for k in range(1, times + 1)]
    return out if lost <= 0.35 * len(out) else None


def _find_sparse(d: dict) -> list[tuple[list[int], list[int]]]:
    """A line of four or more words or phrases far from each other is a table heading when the lines under it stay each
    within the columns it sets; a line of plain text would cross them."""
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text']) if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < 8:
        return []
    rows, height = _word_rows(words, 0.6)
    grids, i = [], 0
    while i < len(rows):
        cols, last, filled = [list(p) for p in rows[i][2]], i, 0
        used = [0] * len(cols)
        if len(cols) >= 4:
            for j in range(i + 1, len(rows)):
                if rows[j][0] - rows[last][1] > 8 * height:
                    break
                parts = [p for p in rows[j][2] if p[1] > cols[0][0] - height]      # a row number to the left: see _widen
                at = [[k for k, c in enumerate(cols) if a < c[1] + 0.5 * height and b > c[0] - 0.5 * height]
                      for a, b in parts]
                if not at or any(len(k) != 1 for k in at) or len({k[0] for k in at}) < len(at):
                    break
                for (a, b), (k,) in zip(parts, at):
                    cols[k] = [min(cols[k][0], a), max(cols[k][1], b)]
                if any(b[0] - a[1] < 0.5 * height for a, b in zip(cols, cols[1:])):
                    break
                for k in at:
                    used[k[0]] += 1
                last, filled = j, filled + (len(at) > 1)
        lines = _even_steps(rows[i:last + 1]) if last - i >= 3 and filled and max(used) >= 0.7 * (last - i) else None
        if lines and len(lines) > 5:
            pad = int(0.3 * height)
            xs = [cols[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(cols, cols[1:])] + [cols[-1][1] + pad]
            ys = [lines[0] - pad] + [int((a + b + height) / 2) for a, b in zip(lines, lines[1:])]
            ys, xs = _apart(ys + [int(lines[-1] + height) + pad]), _apart(xs)
            if len(ys) > 6 and len(xs) > 4:
                grids.append((ys, xs))
        i = max(last, i) + 1
    return grids


def _widen(img: Image.Image, rows: list[int], cols: list[int]) -> tuple[list[int], list[int]]:
    """Adds what Tesseract left out of a table without rules: rows at its end and a column of row numbers on the left."""
    ink = np.asarray(img.convert('L').filter(ImageFilter.MedianFilter(3))) < 140
    height = int(statistics.median(b - a for a, b in zip(rows[1:], rows[2:-1])))
    rows = list(rows)
    while len(rows) < 200:
        top = rows[-2] + height     # the last row takes a full step, the next one lies under it
        band = ink[top:top + height, max(0, cols[0]):cols[-1]]
        inside = [ink[top:top + height, a + 4:b - 4].any() for a, b in zip(cols, cols[1:])]
        crossed = any(ink[top:top + height, x - 3:x + 4].any() for x in cols[1:-1])
        if band.shape[0] < height or crossed or sum(inside) < 1 or not inside[0] and not inside[1]:
            break
        rows = rows[:-1] + [top, top + height]
    x0 = max(0, cols[0] - 6 * height)
    left = ink[rows[0]:rows[-1], x0:cols[0]]
    used = np.flatnonzero(left.any(axis=0))
    if not len(used):
        return rows, cols
    a, b = _segments(used, gap=max(4, int(0.25 * height)))[-1]
    hits = sum(bool(left[r0 - rows[0]:r1 - rows[0], a:b + 1].any()) for r0, r1 in zip(rows, rows[1:]))
    solid = left[:, a:b + 1].any(axis=1).mean() > 0.9       # the edge of the sheet, not text
    if hits < 0.6 * (len(rows) - 1) or solid or b - a > 3 * height:
        return rows, cols
    return rows, [max(0, x0 + a - 10), (x0 + b + cols[0]) // 2] + cols[1:]


def _is_table(table) -> bool:
    """False for plain text caught in a frame: the edges of a sheet, a border or specks beside the text look like a grid
    where one column is full and the others are empty but for a mark or two."""
    words = sum(len(str(c or '').split()) for row in table for c in row)
    if words < 10:
        return words > 0
    filled = sorted((sum(bool(row[c]) for row in table) for c in range(len(table[0]))), reverse=True)
    return sum(filled[1:]) > 0.2 * filled[0]


def _rows_lost(data: dict, rows: list[int], cols: list[int]) -> bool:
    """More lines of text across the columns than rows in the grid: some rules were not found."""
    words = sorted((data['top'][i] + data['height'][i] / 2, data['height'][i], data['left'][i] + data['width'][i] / 2)
                   for i, t in enumerate(data['text']) if data['level'][i] == 5 and re.search(r'\w', t or ''))
    words = [w for w in words if cols[0] <= w[2] <= cols[-1]]
    if not words:
        return False
    height = statistics.median(w[1] for w in words)
    lines, last = [], None
    for y, _, x in words:
        if last is None or y - last > 0.6 * height:
            lines.append((y, set()))
        lines[-1][1].add(sum(x > v for v in cols))
        last = y
    # A line of the table has text in most columns; a wrapped name fills only one
    need = max(3, 0.7 * (len(cols) - 1))
    pitch = max(b - a for a, b in zip(rows, rows[1:]))
    full = [y for y, at in lines if len(at) >= need and rows[0] - 6 * pitch < y < rows[-1] + 6 * pitch]
    return len(full) >= len(rows) - 1 + 3


def _gap_thousands(cell: Image.Image, text: str) -> str:
    """'2500' where the image shows '2 500': Tesseract can drop a narrow thousands gap. The glyphs are measured:
    when every thousands boundary is a gap at least twice as wide as the gaps between the other characters,
    the spaces go back. Anything that does not split into exactly one glyph per character stays as read."""
    m = re.fullmatch(r'(\d{4,})([.,]\d+)?', text)
    if not m:
        return text
    ink = (np.asarray(cell.filter(ImageFilter.MedianFilter(3))) < 140).any(axis=0)
    runs, x = [], 0
    while x < len(ink):
        if ink[x]:
            start = x
            while x < len(ink) and ink[x]:
                x += 1
            runs.append((start, x))
        else:
            x += 1
    if len(runs) != len(text):
        return text
    gaps = [b[0] - a[1] for a, b in zip(runs, runs[1:])]
    n = len(m.group(1))
    marks = [i for i in range(1, n) if (n - i) % 3 == 0]          # gap before digit i starts a group
    others = [g for i, g in enumerate(gaps, 1) if i not in marks]
    if not others:
        return text
    usual = statistics.median(others)
    if all(gaps[i - 1] >= max(2 * usual, usual + 6) for i in marks):
        digits = m.group(1)
        grouped = ''.join((' ' if i in marks else '') + ch for i, ch in enumerate(digits))
        return grouped + (m.group(2) or '')
    return text
