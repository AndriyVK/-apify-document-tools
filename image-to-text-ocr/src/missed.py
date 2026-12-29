"""Lines of text that stay on a page after reading: a faded part below a clear paragraph, blurred lines beside a stamp.
They are read separately, with their own contrast; what cannot be read is named, so that the loss is seen."""
from __future__ import annotations

import re
from typing import Callable, NamedTuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .contrast import at_most, darker, mean, stronger, sure_words

SIDE = 1754         # A4 at 150 dpi is enough to see lines
STEP = 8            # pixels in a side of a square
MAX_AREAS = 8       # places of a page read again: each takes less than a second
WINDOW = 160        # pixels, about ten letters
WIDE = 10           # squares: shorter marks are specks, page numbers, parts of a drawing


REPEAT = 0.42       # dotted leaders, stars, boxes for letters repeat themselves by 0.46-0.98
DIP = 0.7           # and fall by 0.75-1.8 between the repeats; text and numbers by 0.5 and less when they repeat at all


class Area(NamedTuple):
    box: tuple[int, int, int, int]
    strips: list[tuple[int, int]]       # top and bottom of every line
    behind: bool                        # even on the right, ragged on the left: seen from behind
    pattern: bool                       # may be dotted leaders: is read, but not named
    leaders: list[tuple[int, int, int, int]] = []       # rows of dots between a title and its page number: are not read


def _repeats(line: np.ndarray) -> tuple[float, float]:
    """How much a line of marks repeats itself at an even step, 0-1, and how deep it falls before the repeat."""
    x, n = line - line.mean(), len(line)
    if n < 60 or not x.any():
        return 0.0, 0.0
    f = np.fft.rfft(x, 2 * n)
    a = np.fft.irfft(f * np.conj(f))[:n]
    a = (a / a[0] * n / (n - np.arange(n)))[:max(16, min(n // 4, 64))]
    tops = [(float(a[i]), float(a[i] - a[:i].min())) for i in range(4, len(a) - 1) if a[i] >= a[i - 1] and a[i] >= a[i + 1]]
    return max(tops, default=(0.0, 0.0))


LEADER = 0.55       # a window of dots repeats itself by 0.56-0.98 and falls by 1.0-1.8; of text and numbers a rare window by 0.59 and 1.08


def _leaders(line: np.ndarray) -> list[tuple[int, int]]:
    """Parts of a line that are rows of dots, in squares. Measured in windows: a title or a page number hides the step of the whole line.
    A row is taken when one of its windows is beyond doubt, text never has such."""
    rows: list[tuple[int, int, bool]] = []
    last = max(len(line) - WINDOW, 0)
    for x in sorted({*range(0, last, 4 * STEP), last}):
        again, dip = _repeats(line[x:x + WINDOW])
        if again >= LEADER and dip >= 0.9:
            a, b, sure = x // STEP, min(x + WINDOW, len(line)) // STEP, again >= 0.7
            if rows and a <= rows[-1][1]:
                rows[-1] = (rows[-1][0], b, rows[-1][2] or sure)
            else:
                rows.append((a, b, sure))
    return [(a, b) for a, b, sure in rows if sure]


def _strips(marks: np.ndarray, raw: np.ndarray, free: np.ndarray, level: float) -> list[tuple]:
    """Rows of squares that look like lines of text: (top, bottom, left, right, may be a pattern, rows of dots in it). Photos and drawings have marks of any
    height, rules and frames are even along their whole length, dots and boxes repeat themselves."""
    h, w = free.shape
    squares = marks[:h * STEP, :w * STEP].reshape(h, STEP, w, STEP)
    dense = ((squares > level).mean(axis=(1, 3)) > 0.15) & free
    rows = dense.sum(axis=1) >= WIDE
    out, start = [], None
    for y in range(h + 1):
        if y < h and rows[y]:
            start = y if start is None else start
            continue
        if start is None:
            continue
        top, bottom, start = start, y, None
        if bottom - top > 7:                # higher than a line: a picture
            continue
        used = np.flatnonzero(dense[top:bottom].any(axis=0))
        left, right = int(used[0]), int(used[-1]) + 1
        if len(used) < 0.35 * (right - left):
            continue
        along = marks[top * STEP:bottom * STEP, left * STEP:right * STEP].max(axis=0)
        if float(np.std(along)) < 0.2 * float(np.mean(along)):      # a rule: no letters, no spaces
            continue
        again, dip = _repeats(raw[top * STEP:bottom * STEP, left * STEP:right * STEP].mean(axis=0))
        if again >= REPEAT and dip >= DIP:
            continue
        dots = [(left + a, left + b) for a, b in _leaders(raw[top * STEP:bottom * STEP, left * STEP:right * STEP].mean(axis=0))]
        if dots:
            used = np.array([x for x in used if not any(a <= x < b for a, b in dots)], int)
            if len(used) < WIDE and (used < dots[0][0]).sum() < 4:      # nothing but dots, or a page number: a short title is text
                continue
            left, right = int(used[0]), int(used[-1]) + 1
        out.append((top, bottom, left, right, again >= REPEAT and dip >= 0.4, dots))
    return out


def find_missed(page: Image.Image, boxes: list[tuple[float, float, float, float]]) -> list[Area]:
    """Places of the page with lines of text outside of `boxes` (x0, y0, x1, y1: words and tables that were read)."""
    small = at_most(page.convert('L'), SIDE)
    k = small.width / page.width
    h, w = small.height // STEP, small.width // STEP
    if h < 20 or w < 20:
        return []
    raw = np.clip(darker(small), 0, None).astype(np.float32)
    marks = Image.fromarray(np.clip(raw * 4, 0, 255).astype('uint8')).filter(ImageFilter.GaussianBlur(1.5))
    m = np.asarray(marks).astype(np.float32) / 4
    middle = float(np.median(m))
    grain = 1.4826 * float(np.median(np.abs(m - middle)))
    free = np.ones((h, w), bool)
    edge_y, edge_x = h // 25 + 1, w // 25 + 1
    free[:edge_y] = free[h - edge_y:] = False
    free[:, :edge_x] = free[:, w - edge_x:] = False
    for x0, y0, x1, y1 in boxes:
        pad = 0.35 * (y1 - y0) * k / STEP + 1
        free[max(int(y0 * k / STEP - pad), 0):int(y1 * k / STEP + pad) + 1,
             max(int(x0 * k / STEP - pad), 0):int(x1 * k / STEP + pad) + 1] = False
    groups: list[list[tuple]] = []
    for strip in _strips(m, raw, free, max(2.5, middle + 4 * grain)):
        top, _, left, right, *_ = strip
        last = groups[-1] if groups else None
        if last:
            l0, r0 = min(x[2] for x in last), max(x[3] for x in last)
            if top - last[-1][1] <= 8 and min(right, r0) - max(left, l0) > 0.4 * min(right - left, r0 - l0):
                last.append(strip)
                continue
        groups.append([strip])
    out = []
    for g in groups:
        ragged_left, ragged_right = (float(np.std([x[k] for x in g])) for k in (2, 3))
        # in squares, half a square is chance; a narrow block even on the right is a column of numbers
        behind = len(g) >= 6 and ragged_right <= 0.4 and ragged_left >= 0.7 and max(x[3] for x in g) - min(x[2] for x in g) > 0.4 * w
        box = (max(int((min(x[2] for x in g) * STEP - 14) / k), 0), max(int((g[0][0] * STEP - 10) / k), 0),
               min(int((max(x[3] for x in g) * STEP + 14) / k), page.width), min(int((g[-1][1] * STEP + 10) / k), page.height))
        out.append(Area(box, [(int(x[0] * STEP / k), int(x[1] * STEP / k)) for x in g], behind, 2 * sum(x[4] for x in g) >= len(g),
                        [(int(a * STEP / k), int((x[0] - 1) * STEP / k), int(b * STEP / k), int((x[1] + 1) * STEP / k)) for x in g for a, b in x[5]]))
    return out


def _babble(text: str) -> bool:
    """'sesesssessescsess': dots, a rule or a hatch read as letters."""
    letters = [ch for ch in text.lower() if ch.isalpha()]
    return len(letters) >= 8 and len(set(letters)) < 0.3 * len(letters) and len(letters) > 0.7 * len(text)


def _good_lines(found: dict) -> set[tuple]:
    """Lines read as a whole: a sure word among nonsense is chance."""
    lines: dict[tuple, list[tuple[float, str]]] = {}
    for i, text in enumerate(found['text']):
        if (text or '').strip() and float(found['conf'][i]) >= 0:
            lines.setdefault(tuple(found[k][i] for k in ('block_num', 'par_num', 'line_num')), []).append((float(found['conf'][i]), text))
    return {k for k, words in lines.items() if sum(c for c, _ in words) / len(words) >= 65
            and any(c >= 80 and sum(ch.isalnum() for ch in t) >= 3 for c, t in words)}


GAP = 40            # pixels of white between places read together


def _view(page: Image.Image, area: Area) -> Image.Image:
    """The place with its marks darkened. Smoothed a little first: darkened paper grain breaks the digits of pale lines."""
    soft = min(max((page.width / 1654) ** 1.5, 0.5), 2)         # a pixel for A4 at 200 dpi, two at 300
    view = stronger(page.crop(area.box).convert('L').filter(ImageFilter.GaussianBlur(soft)))
    k = view.width / (area.box[2] - area.box[0])
    for x0, y0, x1, y1 in area.leaders:
        view.paste(255, tuple(round(v * k) for v in (x0 - area.box[0], y0 - area.box[1], x1 - area.box[0], y1 - area.box[1])))
    return view


def _read_together(views: list[Image.Image], read: Callable[[Image.Image], dict]) -> list[dict]:
    """The places one under another in one picture: every start of Tesseract takes as long as reading a line. The words of each
    place come back with coordinates inside it."""
    if not views:
        return []
    sheet = Image.new('L', (max(v.width for v in views), sum(v.height + GAP for v in views)), 255)
    tops, y = [], 0
    for v in views:
        sheet.paste(v, (0, y))
        tops.append(y)
        y += v.height + GAP
    data = read(sheet)
    out = []
    for v, top in zip(views, tops):
        mine = [i for i in range(len(data['text'])) if top <= data['top'][i] + data['height'][i] / 2 < top + v.height + GAP / 2
                and (data['text'][i] or '').strip() and float(data['conf'][i]) >= 0]
        part = {k: [data[k][i] for i in mine] for k in data}
        part['top'] = [t - top for t in part['top']]
        out.append(part)
    return out


NUMBER = re.compile(r'\W?\d[\d.,]{2,}\d\W?')      # taken from a place read well also when unsure, and named in `doubts`
SURE = 85           # confidence of a number in pale lines below which it is worth a look: wrong ones had 50-81


def doubtful(words: list[tuple[str, float, int, int]]) -> list[str]:
    """Numbers of a place read separately that may be wrong, words are (text, confidence, left, right): read with doubt, with
    letters among the digits, or written not as the rest of their column ('40784,42' and '11.41.56' among '456.21')."""
    def form(core):     # '456.21' -> '.', '1,456.21' -> '.', '11.41.56' -> 'x', '1456' -> ''
        marks = re.findall(r'[^\w\s]', core)
        return '' if not marks else 'x' if len(marks) > 1 and marks[-1] in marks[:-1] else marks[-1]

    numbers = [(re.sub(r'^[^\w]+|[^\w]+$', '', t), c, a, b) for t, c, a, b in words if any(ch.isdigit() for ch in t)]
    out = []
    for core, conf, a, b in numbers:
        column = [form(o) for o, _, x0, x1 in numbers if min(b, x1) - max(a, x0) >= 0.5 * min(b - a, x1 - x0)]
        odd = len(column) >= 4 and column.count(form(core)) <= 0.3 * len(column) \
            and max(column.count(f) for f in column) >= 0.7 * len(column)
        if conf < SURE or odd or conf < 93 and any(ch.isalpha() for ch in core):
            out.append(core)
    return out


def names(numbers: list[str]) -> str:
    numbers = list(dict.fromkeys(numbers))
    return ', '.join(numbers[:50]) + (' and more' if len(numbers) > 50 else '')


def read_missed(page: Image.Image, data: dict, moved: dict | None, boxes: list[tuple],
                read: Callable[[Image.Image], dict], doubts: list[str] | None = None) -> list[tuple[int, int, int, int]]:
    """Lines of text the first reading left out are read by `read` with their own contrast and put into `data` (and `moved`, the
    same words with other places) where they belong. Returns the areas (x, y, width, height) that were not read or were read with doubt.
    `doubts` gets the numbers to be checked by eye: a wrong number without a mark is worse than a lost one."""
    known = [(x, y, x + w, y + h) for t, c, x, y, w, h in zip(data['text'], data['conf'], data['left'], data['top'],
                                                              data['width'], data['height']) if (t or '').strip() and float(c) >= 0]
    lost, added = [], False
    areas = find_missed(page, known + [tuple(b) for b in boxes])
    views = [_view(page, a) for a in areas[:MAX_AREAS]]
    readings = _read_together(views, read)
    for f in readings:              # the whole line goes: what stands beside babble is chance too
        lines = list(zip(f['block_num'], f['par_num'], f['line_num']))
        bad = {ln for ln, t in zip(lines, f['text']) if _babble(t)}
        for v in f.values():
            v[:] = [x for x, ln in zip(v, lines) if ln not in bad]
    # a place read well is taken as it is, from any other only the lines read well
    wells = [sure_words(f) >= 3 and (mean(f) or 0) >= 60 for f in readings]
    goods = [set() if well else _good_lines(f) for f, well in zip(readings, wells)]
    # the other side of thin paper is text seen in a mirror
    doubt = [n for n, a in enumerate(areas[:MAX_AREAS]) if not wells[n] and (goods[n] or len(a.strips) >= 4)]
    turned = dict(zip(doubt, _read_together([ImageOps.mirror(views[n]) for n in doubt], read)))
    for n, (area, strips, behind, pattern, _) in enumerate(areas):
        read_strips, taken = set(), []
        found, well, good = (readings[n], wells[n], goods[n]) if n < MAX_AREAS else (None, False, set())
        if n in turned and (sure_words(turned[n]) >= max(3, 1.5 * sure_words(found)) or sure_words(found) < 3 and (
                behind and sure_words(turned[n]) > sure_words(found) or (mean(turned[n]) or 0) >= max(30, (mean(found) or 0) + 12))):
            continue
        # of a line read well every word is taken, also an unsure one: a number must not vanish from the middle
        full = _good_lines(found) if found else set()
        above = [b for b, y, t in zip(data['block_num'], data['top'], data['text']) if (t or '').strip() and y < area[1]]
        block = max(above, default=0) + (n + 1) / 100      # after the blocks that begin above it
        for i, text in enumerate(found['text'] if found else []):
            x, y, conf = found['left'][i] + area[0], found['top'][i] + area[1], float(found['conf'][i])
            line = tuple(found[k][i] for k in ('block_num', 'par_num', 'line_num'))
            xc, yc = x + found['width'][i] / 2, y + found['height'][i] / 2
            if not (text or '').strip() or re.fullmatch(r'([^\W\d_])\1{2,}', text.strip()) or line not in full and (
                    not well or conf < 30 and not NUMBER.fullmatch(text.strip())) \
                    or any(x0 <= xc <= x1 and y0 <= yc <= y1 for x0, y0, x1, y1 in known):
                continue        # the last: a word that is there already
            added = True
            taken.append((text, conf, x, x + found['width'][i]))
            read_strips |= {j for j, (t, b) in enumerate(strips) if t <= yc <= b}
            for k in data:
                data[k].append({'left': x, 'top': y, 'block_num': block}.get(k, found[k][i]))
            if moved is not None:
                for k, v in (('left', x), ('top', y)):
                    if moved[k] is not data[k]:
                        moved[k].append(v)
        if doubts is not None:
            doubts += doubtful(taken)
        # two or three strips may be folds of the paper; a line or two of a block may be a rule or a speck
        # read, but with doubt (blurred numbers): the words are given and the place is named too
        missing = len(strips) - len(read_strips) > max(1, len(strips) // 4)
        if len(strips) >= 4 and not pattern and (missing or (mean(found) or 0) < 75):
            lost.append((area[0], area[1], area[2] - area[0], area[3] - area[1]))
    if added:           # the words stand in the order of their blocks
        turn = sorted(range(len(data['text'])), key=lambda i: data['block_num'][i])
        lists = {id(v): v for d in (data, moved or {}) for v in d.values()}
        for v in lists.values():
            v[:] = [v[i] for i in turn]
    return lost


def hopeless(page: Image.Image, known: list[tuple], read: Callable[[Image.Image], dict]) -> bool:
    """Whether the lines that were not read are too blurred: then darkening the whole page takes half a minute for nothing."""
    areas = [a for a in find_missed(page, known) if len(a.strips) >= 2]
    return bool(areas) and all(sure_words(read(_view(page, a))) == 0 for a in areas[:2])
