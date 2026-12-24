"""Tables with horizontal rules only (the usual look in papers and reports) and tables of numbers without any rules:
rows from lines of text, columns from the empty strips between words."""
from __future__ import annotations

import re
import statistics

from .columns import CAPTION, HYPHEN

NUMBER = re.compile(r'^(?=.*\d)[\d.,:/%±+()$€£†‡*−-]+[KMB%)*†‡]?$|^[-–−]$')


class RuledTable:
    """Looks like a pdfplumber table: bbox and extract()."""

    def __init__(self, bbox, rows):
        self.bbox, self.rows = bbox, rows

    def extract(self, **_):
        return self.rows


def _rules(page):
    """Horizontal rules as (y, x0, x1), pieces of one rule joined."""
    out = []
    for o in list(page.lines) + list(page.rects):
        if o['bottom'] - o['top'] < 2.5 and o['x1'] - o['x0'] > 12:
            out.append([(o['top'] + o['bottom']) / 2, o['x0'], o['x1']])
    out.sort(key=lambda r: (round(r[0]), r[1]))
    joined = []
    for r in out:
        last = joined[-1] if joined else None
        if last and abs(last[0] - r[0]) < 1 and r[1] - last[2] < 1.5:
            last[2] = max(last[2], r[2])
        else:
            joined.append(r)
    return joined


def is_chart(page, box) -> bool:
    """A plot with a grid is not a table: curves run across it."""
    x0, top, x1, bottom = box
    wide = [c for c in page.curves if c['x0'] > x0 - 3 and c['x1'] < x1 + 3 and c['top'] > top - 3
            and c['bottom'] < bottom + 3 and c['x1'] - c['x0'] > (x1 - x0) * 0.2 and not c.get('fill')]
    return len(wide) >= 2


def _text_rows(words, size: float, gap: float = 0.52):
    """Lines of words cut into cells at gaps wider than a space: [[x0, x1, text, words], ...] for each line."""
    rows = []
    for w in sorted(words, key=lambda w: (w['top'] + w['bottom'], w['x0'])):
        mid = (w['top'] + w['bottom']) / 2
        if rows and abs(rows[-1][0] - mid) < size * 0.45:
            rows[-1][1].append(w)
        else:
            rows.append([mid, [w]])
    out = []
    for mid, ws in rows:
        cells, before = [], ''
        for w in sorted(ws, key=lambda w: w['x0']):
            # neighbouring numbers belong to different columns even when they stand close
            space = 0.36 if NUMBER.match(before) and NUMBER.match(w['text']) else gap
            before = w['text']
            if cells and w['x0'] - cells[-1][1] < size * space:
                cells[-1][1] = max(cells[-1][1], w['x1'])
                cells[-1][2] += ' ' + w['text']
                cells[-1][3] += 1
            else:
                cells.append([w['x0'], w['x1'], w['text'], 1])
        out.append((mid, cells))
    return out


def _tabular(rows) -> bool:
    """Most lines have several cells, and the cells are not lines of prose standing side by side."""
    if not rows or sum(1 for _, c in rows if len(c) >= 2) < len(rows) * 0.5:
        return False
    lengths = [c[3] for _, cells in rows for c in cells]
    most = max(len(c) for _, c in rows)
    return most >= 3 or statistics.median(lengths) < 4


def _under_headings(rows, head) -> bool:
    """Lines of text that begin where the headings of the table begin (the other cells have ended already)."""
    if len(head) < 2:
        return False
    return sum(1 for _, cells in rows if any(abs(cells[0][0] - h[0]) < 6 for h in head)) >= len(rows) * 0.8


def _wrapped(rows, cols) -> bool:
    """Text goes on from line to line inside the widest column: most of its lines are filled to the end."""
    a, b = max(cols, key=lambda c: c[1] - c[0])
    ends = [max(c[1] for c in cells if c[0] >= a - 3 and c[0] < b) for _, cells in rows
            if any(c[0] >= a - 3 and c[0] < b for c in cells)]
    return len(ends) >= 3 and sum(e - a > (max(ends) - a) * 0.85 for e in ends) >= len(ends) * 0.5


def _columns(rows):
    """x ranges of the columns: cells of the fullest lines, overlapping ones joined."""
    counts = [len(c) for _, c in rows]
    most = max(counts)
    if counts.count(most) < max(2, len(rows) * 0.2):      # one odd line does not decide
        most = max((n for n in set(counts) if counts.count(n) >= 2), default=most)
    cells = sorted((c[0], c[1]) for _, row in rows if len(row) == most for c in row)
    cols = []
    for a, b in cells:
        if cols and a < cols[-1][1] - 0.5:
            cols[-1][1] = max(cols[-1][1], b)
        else:
            cols.append([a, b])
    return cols


def _covered(cell, cols):
    hit = [i for i, (a, b) in enumerate(cols)
           if min(b, cell[1]) - max(a, cell[0]) > min(b - a, cell[1] - cell[0]) * 0.3]
    return hit or [min(range(len(cols)), key=lambda i: abs((cols[i][0] + cols[i][1]) - (cell[0] + cell[1])))]


def _under(cell, cells, cols):
    """Columns under a heading centred over several of them: next to it and nearer to it than to other headings."""
    center = (cell[0] + cell[1]) / 2
    out = set()
    for i, (a, b) in enumerate(cols[1:], 1):
        x = (a + b) / 2
        step = min(abs(x - (c[0] + c[1]) / 2) for j, c in enumerate(cols) if j != i)
        nearest = min(cells, key=lambda c: abs((c[0] + c[1]) / 2 - x))
        if nearest is cell and abs(center - x) < step * 0.8:
            out.add(i)
    return out


def _joined(lines):
    """Several lines of text in the cells of one table row."""
    out = []
    for parts in zip(*lines):
        text = ''
        for p in filter(None, parts):
            text += (HYPHEN if re.search(r'[^\W\d_]-$', text) else '') + (' ' if text else '') + p
        out.append(text)
    return out


def _build(rows, head_end, partial, spans):
    cols = _columns(rows)
    first = rows[0][1]
    text = [r for r in rows if r[0] >= head_end]
    words = [c[3] for _, cells in text for c in cells]
    prose = bool(words) and statistics.mean(words) >= 3.5
    # justified text has wide gaps: the headings tell the columns
    if prose and rows[0][0] < head_end and len(first) >= 2:
        right = max(c[1] for _, cells in rows for c in cells)
        starts = [c[0] - 2 for c in first] + [right + 2]
        cols = [[a, b - 2] for a, b in zip(starts, starts[1:])]
    if len(cols) < 2:
        return None
    head, body = [''] * len(cols), []
    last_head = max((mid for mid, _ in rows if mid < head_end), default=0)
    for mid, cells in rows:
        line = [''] * len(cols)
        for cell in cells:
            where = _covered(cell, cols)
            if mid < head_end:
                # a short rule under a common heading tells which columns it belongs to
                for y, a, b in partial:
                    if 0 < y - mid < 14 and a - 3 <= cell[0] and cell[1] <= b + 3:
                        under = {i for i, c in enumerate(cols) if a - 3 <= (c[0] + c[1]) / 2 <= b + 3}
                        where = sorted(set(where) | under)
                if mid != last_head and not partial:
                    where = sorted(set(where) | _under(cell, cells, cols))
                for i in where:
                    head[i] = f'{head[i]} {cell[2]}'.strip()
            else:
                line[where[0]] = f'{line[where[0]]} {cell[2]}'.strip()
        if mid >= head_end:
            body.append(line)
    # text in cells: a row is all that stands between two rules
    if prose and len(spans) >= 2 and _wrapped(text, cols):
        mids = [mid for mid, _ in rows if mid >= head_end]
        groups = [[ln for mid, ln in zip(mids, body) if top < mid < bottom] for top, bottom, _ in spans]
        body = [_joined(g) for g in groups if g]
    if not any(head):
        head, body = body[0], body[1:]
    return [head] + body if body else None


def ruled_tables(page, words, known):
    """Tables between horizontal rules of the same width. `known`: boxes of tables that have a full grid."""
    rules = _rules(page)
    if len(rules) < 2 or len(rules) > 400:
        return []
    out, used = [], set()
    for i, (y0, a, b) in enumerate(rules):
        if i in used or b - a < 60:
            continue
        same = [j for j in range(i, len(rules))
                if j not in used and abs(rules[j][1] - a) < 3 and abs(rules[j][2] - b) < 3]
        k = 0
        while k < len(same) - 1:
            # the longest run of neighbouring rules with table-like text between them
            spans, m = [], k
            while m < len(same) - 1:
                top, bottom = rules[same[m]][0], rules[same[m + 1]][0]
                inner = [w for w in words if top - 1 < (w['top'] + w['bottom']) / 2 < bottom + 1
                         and w['x1'] > a - 4 and w['x0'] < b + 4]
                if not inner:
                    if bottom - top > 6:
                        break
                    m += 1       # a double rule
                    continue
                size = statistics.median(w['bottom'] - w['top'] for w in inner)
                rows = _text_rows(inner, size)
                if any(CAPTION.match(' '.join(c[2] for c in cells)) for _, cells in rows):
                    break        # the next table of the same width begins
                section = len(rows) == 1 and spans and m + 1 < len(same) - 1      # the name of a part of the table
                if any(w['x0'] < a - 4 or w['x1'] > b + 4 for w in inner) \
                        or not (_tabular(rows) or section or spans and _under_headings(rows, spans[0][2][-1][1])):
                    break
                spans.append((top, bottom, rows))
                m += 1
            rows = [r for s in spans for r in s[2]]
            if rows and len(rows) >= 2 and (len(spans) >= 2 or len(rows) >= 3):
                top, bottom = spans[0][0], spans[-1][1]
                partial = [r for r in rules if top < r[0] < bottom and r[2] - r[1] < (b - a) - 6]
                first = spans[0]
                head_end = first[1] if len(spans) >= 2 and len(first[2]) <= 4 else 0
                for n, (mid, cells) in enumerate(first[2]):      # a line of numbers is data, not a heading
                    values = [c[2] for c in cells[1:]]
                    if n and head_end and values and sum(bool(NUMBER.match(v)) for v in values) > len(values) / 2:
                        head_end = mid
                        break
                table = _build(rows, head_end, partial, spans)
                big = [q for q in known if q[1] < bottom and q[3] > top and q[0] < b and q[2] > a
                       and (q[2] - q[0]) * (q[3] - q[1]) > 0.5 * (b - a) * (bottom - top)]
                filled = sum(1 for r in table for c in r if c) / (len(table) * len(table[0])) if table else 0
                if table and not big and filled > 0.35:
                    out.append(RuledTable((a, top - 0.5, b, bottom + 0.5), table))
                    used.update(same[k:m + 1])
            k = max(m, k + 1)
    return out


def plain_tables(words, known):
    """Tables without rules: at least three lines in a row with the same three or more columns, names in the first one
    and numbers in most of the others. Anything less regular stays text."""
    free = [w for w in words if not any(q[0] <= (w['x0'] + w['x1']) / 2 <= q[2]
                                        and q[1] <= (w['top'] + w['bottom']) / 2 <= q[3] for q in known)]
    if len(free) < 9:
        return []
    size = statistics.median(w['bottom'] - w['top'] for w in free)
    rows = _text_rows(free, size, 1.0)
    out, i = [], 0
    while i < len(rows):
        n, j = len(rows[i][1]), i + 1
        while n >= 3 and j < len(rows) and len(rows[j][1]) == n and rows[j][0] - rows[j - 1][0] < size * 3:
            j += 1
        run = rows[i:j]
        i = j
        if n < 3 or len(run) < 3:
            continue
        cols = _columns(run)
        body = run[1:]
        values = [c[2] for _, cells in body for c in cells[1:]]
        names = [cells[0][2] for _, cells in body]
        if (len(cols) != n or sum(bool(NUMBER.match(v)) for v in values) < len(values) * 0.6
                or sum(any(ch.isalpha() for ch in v) for v in names) < len(names) * 0.6
                or not any(ch.isalpha() for c in run[0][1] for ch in c[2])):
            continue
        box = (min(c[0] for c in cols), run[0][0] - size * 0.6, max(c[1] for c in cols), run[-1][0] + size * 0.6)
        out.append(RuledTable(box, [[c[2] for c in cells] for _, cells in run]))
    return out
