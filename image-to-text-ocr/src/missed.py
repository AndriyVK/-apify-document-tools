"""Lines of text that stay on a page after reading: a faded part below a clear paragraph, blurred lines beside a stamp.
They are read separately, with their own contrast; what cannot be read is named, so that the loss is seen."""
from __future__ import annotations

import re
from itertools import pairwise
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
            a, b, sure = x // STEP, min(x + WINDOW, len(line)) // STEP, again >= 0.8 or again >= 0.65 and dip >= 1.2
            if rows and a <= rows[-1][1]:
                rows[-1] = (rows[-1][0], b, rows[-1][2] or sure)
            else:
                rows.append((a, b, sure))
    return [(a, b) for a, b, sure in rows if sure]


def _only_dots(line: np.ndarray, sharp: np.ndarray, level: float, a: int, b: int) -> tuple[int, int] | None:
    """The part of a line between two squares that is dots, in pixels: dots are much lower than the letters and figures of the line.
    `sharp`: the same line not smoothed."""
    tops = line[:, a * STEP:b * STEP].max(axis=0)       # pale dots are paler than letters: most of the part is dots
    marks = line > max(level, min(0.3 * float(tops.max()), 0.6 * float(np.median(tops))))
    high = np.where(marks.any(axis=0), marks.shape[0] - marks[::-1].argmax(axis=0) - marks.argmax(axis=0), 0)
    here = high[a * STEP:b * STEP]
    if not here.any():
        return None
    dot, letter = float(np.median(here[here > 0])), float(np.percentile(high[high > 0], 98))
    if dot > 0.5 * letter:
        return None
    tall = here > min(1.5 * dot + 2, max(0.45 * letter, dot + 1))
    letters = np.flatnonzero(tall & (np.convolve(tall, np.ones(5), 'same') >= 3))      # a speck is not a letter
    ends = [-6, *(int(x) for x in letters), len(here) + 5]       # the longest stretch without a letter
    x0, x1 = max(((p + 6, q - 5) for p, q in zip(ends, ends[1:])), key=lambda r: r[1] - r[0])
    # '...... .75': the last dot stands farther than the others, it belongs to the number
    dark = sharp[:, a * STEP + max(x0, 0):a * STEP + max(x1 + 2, 1)].max(axis=0)
    on = dark > 0.4 * float(np.percentile(dark, 90))
    starts = np.flatnonzero(on & ~np.r_[False, on[:-1]])
    if len(starts) >= 8:
        steps = np.diff(starts)
        if steps[-1] >= 1.5 * float(np.median(steps)) and steps[-1] >= np.median(steps) + 3:
            x1 = x0 + int(starts[-1] - 1 - 0.3 * np.median(steps))
    return (a * STEP + x0, a * STEP + x1) if x1 - x0 >= 8 * STEP else None


def _strips(marks: np.ndarray, raw: np.ndarray, free: np.ndarray, level: float) -> list[tuple]:
    """Rows of squares that look like lines of text: (top, bottom, left, right, may be a pattern, rows of dots in it, in pixels). Photos and drawings have marks of any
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
        line = marks[max(top - 1, 0) * STEP:(bottom + 1) * STEP, left * STEP:right * STEP]     # smoothed: grain is not a letter
        dots = [(left * STEP + x[0], left * STEP + x[1]) for a, b in _leaders(raw[top * STEP:bottom * STEP, left * STEP:right * STEP].mean(axis=0))
                if (x := _only_dots(line, raw[max(top - 1, 0) * STEP:(bottom + 1) * STEP, left * STEP:right * STEP], level, max(a - 4, 0), min(b + 6, right - left)))]     # windows go by steps: a dot or two may stay outside
        dots = [d for n, d in enumerate(dots) if not n or d[0] > dots[n - 1][1]]
        if dots:
            used = np.array([x for x in used if not any(a <= (x + 0.5) * STEP < b for a, b in dots)], int)
            if len(used) < WIDE and (used * STEP < dots[0][0]).sum() < 4:      # nothing but dots, or a page number: a short title is text
                continue
            left, right = int(used[0]), int(used[-1]) + 1
        out.append((top, bottom, left, right, again >= REPEAT and dip >= 0.4, dots))
    return out


def _marks(page: Image.Image) -> tuple[np.ndarray, np.ndarray, float, float] | None:
    """The marks of a page as they are and smoothed, its scale, the level above paper grain. Kept with the page: needed twice."""
    if (seen := getattr(page, 'marks_seen', None)) is not None:
        return seen
    small = at_most(page.convert('L'), SIDE)
    if small.height // STEP < 20 or small.width // STEP < 20:
        return None
    raw = np.clip(darker(small), 0, None).astype(np.float32)
    marks = Image.fromarray(np.clip(raw * 4, 0, 255).astype('uint8')).filter(ImageFilter.GaussianBlur(1.5))
    m = np.asarray(marks).astype(np.float32) / 4
    middle = float(np.median(m))
    grain = 1.4826 * float(np.median(np.abs(m - middle)))
    page.marks_seen = (raw, m, small.width / page.width, max(2.5, middle + 4 * grain))
    return page.marks_seen


def _inside(h: int, w: int) -> np.ndarray:
    free = np.ones((h, w), bool)
    edge_y, edge_x = h // 25 + 1, w // 25 + 1
    free[:edge_y] = free[h - edge_y:] = False
    free[:, :edge_x] = free[:, w - edge_x:] = False
    return free


def _dot_first(number: Image.Image) -> bool:
    """Whether a number starts with a point: Tesseract reads '.75' as '75' now and then."""
    ink = darker(number.convert('L'))
    ink = ink > 0.4 * max(float(ink.max()), 20)
    ys = np.flatnonzero(ink.sum(axis=1) >= 2)
    if not len(ys):
        return False
    high = np.where(ink.any(axis=0), ink.shape[0] - ink[::-1].argmax(axis=0) - ink.argmax(axis=0), 0)
    xs = np.flatnonzero(high)
    gaps = np.flatnonzero(np.diff(xs) > 1)
    ends = xs[gaps]
    whole = ys[-1] - ys[0] + 1
    if not len(ends) or xs[gaps[0] + 1] - ends[0] > 0.35 * whole:       # a dot left of the row stands farther
        return False
    dot = ink[:, xs[0]:ends[0] + 1]
    rows = np.flatnonzero(dot.any(axis=1))
    return bool(2 <= len(rows) <= 0.35 * whole and dot.shape[1] <= 0.35 * whole and rows[0] > ys[0] + 0.55 * whole)


LINE = ('block_num', 'par_num', 'line_num')


def _apart(page: Image.Image, data: dict, moves: list[tuple], read: Callable[[Image.Image, bool], dict], near: bool = True) -> list[str]:
    """'13' and '.75' put next to each other can be read as one word '13.75', and a thin 'ii' can be missed: such lines are read again
    in parts. Not `near`: only what was missed. Returns the words that could not be taken apart."""
    joined, missed, moved = [], [], False
    for x0, y0, x1, y1, _ in moves:
        line = [n for n, t in enumerate(data['text']) if (t or '').strip() and y0 <= data['top'][n] + data['height'][n] / 2 <= y1]
        over = [n for n in line if near and data['left'][n] < x0 - 3 and data['left'][n] + data['width'][n] > x0 + 3]
        if over:
            joined.append((over[0], x0, y0, x1, y1))
        elif line and not any(x0 <= data['left'][n] + data['width'][n] / 2 <= x1 and re.search(r'\w', data['text'][n]) for n in line):
            missed.append((max(line, key=lambda n: data['left'][n]), x0, y0, x1, y1))
        elif near and 'word_num' in data and (title := [n for n in line if data['left'][n] + data['width'][n] <= x0 + 3]):
            # the value taken for a column of its own goes back to the line of its title
            last = max(title, key=lambda n: data['left'][n])
            for i, n in enumerate(sorted((n for n in line if n not in title), key=lambda n: data['left'][n]), 1):
                if any(data[key][n] != data[key][last] for key in LINE):
                    for key in LINE:
                        data[key][n] = data[key][last]
                    data['word_num'][n] = data['word_num'][last] + i / 100
                    moved = True
    if not joined and not missed and not moved:
        return []
    parts = [page.crop((max(data['left'][n] - 8, 0), max(y0, 0), x0 - 1, y1)) for n, x0, y0, x1, y1 in joined]
    parts += [page.crop((x0, max(y0, 0), x1, y1)) for _, x0, y0, x1, y1 in joined + missed]
    readings = _read_together([ImageOps.expand(p.convert('L'), 12, 255) for p in parts], lambda sheet: read(sheet, True))      # nothing for no parts
    texts = [' '.join(t.strip() for t in r['text']) for r in readings]
    confs = [mean(r) or 0 for r in readings]
    doubts, k = [], len(joined)

    def add(n: int, text: str, conf: float, x0: int, x1: int) -> None:
        for key in data:
            data[key].append(data[key][n])
        for key, v in (('text', text), ('conf', conf), ('left', x0), ('width', x1 - x0)):
            data[key][-1] = v
        if 'word_num' in data:
            data['word_num'][-1] += 0.5         # after the word `n`

    for i, (n, x0, y0, x1, y1) in enumerate(joined):
        a, b, whole = texts[i], texts[k + i], data['text'][n].strip()
        if not a or not b or re.sub(r'\W', '', a + b) != re.sub(r'\W', '', whole):       # the same signs, only apart
            if not re.search(r'\d', whole):
                continue
            # not read apart: cut at the point nearest to the seam, and the number is named
            seam = (x0 - data['left'][n]) / max(data['width'][n], 1) * len(whole)
            at = min((i for i, ch in enumerate(whole) if i and ch in '.,$€£'), key=lambda i: abs(i - seam), default=None)
            if at is None or abs(at - seam) > 1.5 or not re.search(r'\d', whole[at:]):
                doubts.append(whole)
                continue
            a, b = whole[:at], whole[at:]
            confs[k + i] = float(data['conf'][n])
            doubts.append(f'{a} {b}')
        data['text'][n], data['width'][n] = a, x0 - 1 - data['left'][n]
        add(n, b, confs[k + i], x0, x1)
    for (n, x0, y0, x1, y1), text, conf in zip(missed, texts[2 * k:], confs[2 * k:]):
        if re.search(r'\w', text) and conf >= 50:
            add(n, text, conf, x0, x1)
            doubts += [text] if conf < SURE and re.search(r'\d', text) else []
    if 'word_num' in data:
        order = sorted(range(len(data['text'])), key=lambda i: tuple(data[key][i] for key in (*LINE, 'word_num')))
        for v in data.values():
            v[:] = [v[i] for i in order]
    return doubts


def without_leaders(page: Image.Image, data: dict, read: Callable[[Image.Image, bool], dict]) -> tuple[Image.Image, dict, list[tuple], list[str]]:
    """A page of contents read once more without the dots between titles and page numbers: with them Tesseract loses titles and
    makes up words. Taken when it is better than `data`; any other page costs nothing, its marks are needed later too.
    `read` gets the page and whether it is one column: titles without dots look like columns of their own.
    Also returns the places of the dots (x0, y0, x1, y1) and the numbers beside them to be checked by eye."""
    seen = _marks(page)
    if seen is None:
        return page, data, [], []
    raw, m, k, level = seen
    rows, starts = [], []
    for top, bottom, left, right, _, dots in _strips(m, raw, _inside(m.shape[0] // STEP, m.shape[1] // STEP), level):
        for a, b in dots:
            end = 0
            if (a, b) == dots[-1]:      # thin 'ii' or '1' after the dots fill no square: their marks are looked for
                beyond = np.flatnonzero((m[top * STEP:bottom * STEP, b:b + 6 * (bottom - top + 2) * STEP] > level).sum(axis=0) >= 3)
                end = min((max(right * STEP, b + int(beyond[-1]) if len(beyond) else 0) + 6) / k, page.width)
            starts.append(left * STEP / k)
            rows.append((int(np.ceil(a / k)), int((top - 1) * STEP / k), int(b / k), int((bottom + 1) * STEP / k), int(end)))
    if len(rows) < 5:
        return page, data, [], []
    clean, near_page, moves = page.copy(), page.copy(), []     # without dots; the same with the figures next to the titles
    for x0, y0, x1, y1, end in rows:
        box = (max(x0, 0), max(y0, 0), min(x1, page.width), min(y1, page.height))
        dots = page.crop(box)
        pixels, grey = np.asarray(dots), np.asarray(dots.convert('L'))
        paper = np.median(pixels[grey >= np.median(grey)], axis=0)
        paper = tuple(int(v) for v in paper) if pixels.ndim > 2 else int(paper)
        clean.paste(paper, box)
        near_page.paste(paper, box)
        near = x0 + (y1 - y0) // 2
        if x1 > near and 0 < end - x1 < 6 * (y1 - y0):     # a lone figure far from the title is not read: it is put next to it
            number = page.crop((x1, box[1], end, box[3]))
            near_page.paste(paper, (x1, box[1], end, box[3]))
            near_page.paste(number, (near, box[1]))
            moves.append((near, y0, near + end - x1, y1, x1 - near))
    # one column: no text to the left of the titles or to the right of the values, no line has two rows of dots
    first, last = min(starts), max(r[2] + 6 * (r[3] - r[1]) for r in rows)
    beside = sum(float(c) >= 50 and len((t or '').strip()) > 1 and (x + w < first or x > last)
                 for t, c, x, w in zip(data['text'], data['conf'], data['left'], data['width']))
    one = beside < 5 and all(a[1] >= b[3] or b[1] >= a[3] or min(a[3], b[3]) - max(a[1], b[1]) < 0.5 * (a[3] - a[1]) for n, a in enumerate(rows) for b in rows[:n])
    again = read(near_page, one)
    # made-up words can be sure too: as many words with a clearly higher confidence are better as well
    if sure_words(again) <= sure_words(data) and not (
            sure_words(again) >= 0.95 * sure_words(data) and (mean(again) or 0) >= (mean(data) or 0) + 2):
        # the first reading stays, only the values it left out are read
        return page, data, [], _apart(clean, data, [(x1, y0, x1 + end - near, y1, 0) for near, y0, end, y1, by in moves for x1 in [near + by]], read, False)
    doubts, pointless, taken = _apart(near_page, again, moves, read), [], []
    for n, (x, y, w, h) in enumerate(zip(again['left'], again['top'], again['width'], again['height'])):
        for x0, y0, x1, y1, by in moves:
            if (again['text'][n] or '').strip() and x0 <= x + w / 2 <= x1 and y0 <= y + h / 2 <= y1:
                again['left'][n] = x + by       # back to its place
                taken.append(n)
                if re.match(r'\d', again['text'][n].strip()) and x - x0 < y1 - y0 and _dot_first(near_page.crop((x0, max(y0, 0), x1, y1))):
                    pointless.append(n)
                break
    for n, word in enumerate(again['text']):        # what is left of the dots
        x, y = again['left'][n] + again['width'][n], again['top'][n] + again['height'][n] / 2
        if (word or '').strip() and any(y0 <= y <= y1 for x0, y0, x1, y1, _ in rows):
            again['text'][n] = '' if re.fullmatch(r'[.,·…_]+|[-_]{2,}', word.strip()) else re.sub(r'^[.·…_]{2,}|(?:[.·_]{2,}|…+)$', '', word)
    # '.5' among page numbers is a dot and 5; among prices it stays as it is
    values = [n for n, word in enumerate(again['text']) if re.fullmatch(r'\W*\d[\d.,]*\W*', word or '') and any(
        y0 <= again['top'][n] + again['height'][n] / 2 <= y1 and again['left'][n] + again['width'][n] / 2 >= x1 for x0, y0, x1, y1, _ in rows)]
    values.sort(key=lambda n: again['top'][n])
    whole = sum(again['text'][n].strip().isdigit() for n in values)
    if one and whole >= 0.5 * len(values) and all(re.fullmatch(r'\.?\d{1,4}', again['text'][n].strip()) for n in values) \
            and all(a <= b for a, b in pairwise(int(again['text'][n].strip().lstrip('.')) for n in values)):       # pages only grow
        for n in values:
            again['text'][n] = again['text'][n].strip().lstrip('.')
        pointless = []          # a dot of the row, not a point
    doubts += [again['text'][n].strip() for n in pointless]
    # 'DS' among prices is a price read wrong
    if sum(bool(re.search(r'\d', again['text'][n])) for n in taken) >= 0.6 * len(taken):
        doubts += [again['text'][n].strip() for n in taken if re.search(r'[^\W\d]', again['text'][n])
                   and (float(again['conf'][n]) < SURE or re.search(r'\d', again['text'][n]))]
    # '295.10' in a column of '12,30' is a comma read as a point
    marks = [re.sub(r'\d', '', again['text'][n].strip()) if re.fullmatch(r'\d+[.,]\d\d', again['text'][n].strip()) else '' for n in values]
    usual = max('.,', key=marks.count)
    if marks.count(usual) >= max(5, 0.8 * len(values)):
        for n, mark in zip(values, marks):
            if mark and mark != usual:
                again['text'][n] = again['text'][n].replace(mark, usual)
    # a whole number among prices with cents may have lost its point
    cents = [bool(re.search(r'[.,]\d', again['text'][n])) for n in values]
    if len(values) >= 4 and 0.6 * len(values) <= sum(cents) < len(values):
        doubts += [again['text'][n].strip() for n, c in zip(values, cents) if not c]
    return clean, again, [r[:4] for r in rows], doubts


def find_missed(page: Image.Image, boxes: list[tuple[float, float, float, float]]) -> list[Area]:
    """Places of the page with lines of text outside of `boxes` (x0, y0, x1, y1: words and tables that were read)."""
    seen = _marks(page)
    if seen is None:
        return []
    raw, m, k, level = seen
    h, w = m.shape[0] // STEP, m.shape[1] // STEP
    free = _inside(h, w)
    for x0, y0, x1, y1 in boxes:
        pad = 0.35 * (y1 - y0) * k / STEP + 1
        free[max(int(y0 * k / STEP - pad), 0):int(y1 * k / STEP + pad) + 1,
             max(int(x0 * k / STEP - pad), 0):int(x1 * k / STEP + pad) + 1] = False
    groups: list[list[tuple]] = []
    for strip in _strips(m, raw, free, level):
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
                        [(int(np.ceil(a / k)), int((x[0] - 1) * STEP / k), int(b / k), int((x[1] + 1) * STEP / k)) for x in g for a, b in x[5]]))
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
    high = 0
    for n, v in enumerate(views):       # Tesseract takes no picture higher than 32767 pixels
        high += v.height + GAP
        if n and high > 30_000:
            return _read_together(views[:n], read) + _read_together(views[n:], read)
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
                read: Callable[[Image.Image], dict], doubts: list[str] | None = None, dots: list[tuple] | None = None) -> list[tuple[int, int, int, int]]:
    """Lines of text the first reading left out are read by `read` with their own contrast and put into `data` (and `moved`, the
    same words with other places) where they belong. Returns the areas (x, y, width, height) that were not read or were read with doubt.
    `doubts` gets the numbers to be checked by eye: a wrong number without a mark is worse than a lost one,
    `dots` the places of rows of dots."""
    known = [(x, y, x + w, y + h) for t, c, x, y, w, h in zip(data['text'], data['conf'], data['left'], data['top'],
                                                              data['width'], data['height']) if (t or '').strip() and float(c) >= 0]
    lost, added = [], False
    areas = find_missed(page, known + [tuple(b) for b in boxes])
    views = [_view(page, a) for a in areas[:MAX_AREAS]]
    readings = _read_together(views, read)
    for f in readings:              # what stands beside babble is chance too, but for a line of sure words
        lines = list(zip(f['block_num'], f['par_num'], f['line_num']))
        bad = {ln for ln, t in zip(lines, f['text']) if _babble(t)}
        sure = {ln for ln in bad if sum(float(c) >= 85 and len(t.strip()) >= 3 for c, t, other in zip(f['conf'], f['text'], lines) if other == ln) >= 3}
        size = float(np.median(f['height'])) if f['height'] else 0      # letters as low as dots are dots
        keep = [(ln not in bad or ln in sure and float(c) >= 60 and not _babble(t)) and not (
            h < 0.45 * size and float(c) < 60 and re.search(r'\w', t)) for ln, c, t, h in zip(lines, f['conf'], f['text'], f['height'])]
        for v in f.values():
            v[:] = [x for x, stays in zip(v, keep) if stays]
    # a place read well is taken as it is, from any other only the lines read well
    wells = [sure_words(f) >= 3 and (mean(f) or 0) >= 60 for f in readings]
    goods = [set() if well else _good_lines(f) for f, well in zip(readings, wells)]
    # the other side of thin paper is text seen in a mirror
    doubt = [n for n, a in enumerate(areas[:MAX_AREAS]) if not wells[n] and (goods[n] or len(a.strips) >= 4)]
    turned = dict(zip(doubt, _read_together([ImageOps.mirror(views[n]) for n in doubt], read)))
    for n, (area, strips, behind, pattern, leaders) in enumerate(areas):
        if dots is not None:
            dots += leaders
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
