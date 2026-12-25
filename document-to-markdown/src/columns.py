"""Reading order of PDF pages with two text columns, section headings of the body text size, characters without
a readable code, words broken at line ends."""
from __future__ import annotations

import re
import statistics

HYPHEN = '\ue000'          # marks a hyphen at a line end until the whole document is known
MIN_LINES = 6              # text lines on each side that make a page two-column
KEEP_HYPHEN = {'self', 'non', 'well', 'high', 'low', 'long', 'short', 'multi', 'cross', 'pre', 'semi', 'state', 'real',
               'two', 'three', 'one', 'end', 'open', 'zero', 'few', 'large', 'small', 'fine'}


CAPTION = re.compile(r'^(?:figure|fig\.|table|algorithm|'
                     r'рис\.|рисунок|таблиця|таблица|табл\.)\s*\d+\s*[.:]', re.I)
BOLD = re.compile(r'bold|black|heavy|demi|medi(?!um)|cmbx|cmssbx', re.I)
SECTION = re.compile(r'^(\d{1,2}(?:\.\d{1,2}){0,3}|[A-H](?:\.\d{1,2}){0,2})\.?\s+([^\W\d_].*)$')
NAMED = re.compile(
    r'^(?:abstract|introduction|related work|conclusions?|discussion|limitations|references|bibliography|'
    r'acknowledge?ments?|appendix|анотація|вступ|висновки|література|список літератури|додаток|додатки|'
    r'аннотация|введение|выводы|заключение|литература|список литературы|приложение|приложения)$', re.I)


def is_bold(line) -> bool:
    letters = [c for c in line['chars'] if c['text'].strip()]
    bold = [bool(BOLD.search(c['fontname'])) for c in letters]
    return bool(bold) and bold[-1] and sum(bold) >= len(bold) * 0.9


def looks_like_heading(line) -> bool:
    """Large letters of a formula or a diagram ("C T1 ... TN") and numbered sentences are not headings."""
    text = line['text'].strip()
    if SECTION.match(text) and text.endswith('.') and len(text.split()) > 6:
        return False
    parts = text.split()
    if len(parts) < 4:
        return True
    return sum(1 for p in parts if re.search(r'[^\W\d_]{3}', p)) * 3 >= len(parts)


def heading_level(line, bold_body: bool) -> int:
    """2-5 for a section heading that is not larger than the text around it, 0 for other lines. Such headings are bold
    ("3.1 Encoder") or in small capitals ("3 METHOD"); a line that is only partly bold opens a paragraph."""
    text = line['text'].strip()
    if len(text) > 100 or bold_body:
        return 0
    if NAMED.match(text):
        return 2 if is_bold(line) or text.isupper() else 0
    m = SECTION.match(text)
    if not m or text[-1] in '.,;' or len(re.findall(r'[^\W\d_]', m.group(2))) < 3 or not m.group(2)[0].isupper():
        return 0
    sizes = [c['size'] for c in line['chars'] if c['text'].isalpha()]
    small_caps = m.group(2).isupper() and min(sizes) < max(sizes) * 0.9
    if not (small_caps or is_bold(line)):
        return 0
    return 2 + m.group(1).count('.')


def clean_chars(page):
    """Returns (page, sideways text, number of characters without a code). Fonts without a character map give
    "(cid:11)" instead of letters; code 127 is the usual bullet. Sideways text (the arXiv stamp) breaks every line it
    stands next to and comes out backwards, so it is read separately."""
    chars = page.chars
    unknown = side = 0
    for c in chars:
        if c['text'].startswith('(cid:'):
            if c['text'] == '(cid:127)':
                c['text'] = '•'
            else:
                unknown += 1
        if not c.get('upright', True):
            side += 1
    _inline_fractions(page, chars)
    align_scripts(chars)
    if not side or side * 5 > len(chars):   # a page turned on its side stays as it is
        side = 0
    if not unknown and not side:
        return page, '', 0
    text = ''
    if side:
        turned = [c for c in chars if not c.get('upright', True)]
        text = _sideways(turned, page)
        for c in turned:
            c['drop'] = True
        if not text:
            _name_runs(turned)
    page = page.filter(lambda o: o.get('object_type') != 'char' or not (
        o['text'].startswith('(cid:') or o.get('drop')))
    return page, text, unknown


def _inline_fractions(page, chars) -> None:
    """A small fraction inside a line, "F = |V| over |S|", becomes "|V|/|S|": otherwise its lower part lands in another
    line. Only short ones in small type with larger text beside them; formulas on their own line stay as they are."""
    for bar in page.rects + page.lines:
        x0, x1, y = bar['x0'], bar['x1'], (bar['top'] + bar['bottom']) / 2
        if not 2 < x1 - x0 < 60 or bar['bottom'] - bar['top'] > 1.5:
            continue
        near = [c for c in chars if abs((c['top'] + c['bottom']) / 2 - y) < 12 and c['text'].strip()]
        inside = [c for c in near if c['x0'] >= x0 - 1.5 and c['x1'] <= x1 + 1.5]
        up = [c for c in inside if (c['top'] + c['bottom']) / 2 < y - 1]
        down = [c for c in inside if (c['top'] + c['bottom']) / 2 > y + 1]
        if not (0 < len(up) <= 8 and 0 < len(down) <= 8) or any(
                c['text'] in '\u221a\u2211\u220f[]' for c in inside):     # roots, sums; [3] is an underlined footnote link
            continue
        size = max(c['size'] for c in inside)
        if any(abs((c['top'] + c['bottom']) / 2 - y) > 1.1 * size for c in up + down):     # the next line of text
            continue
        beside = [c for c in near if c['size'] > 1.15 * size and abs((c['top'] + c['bottom']) / 2 - y) < 0.4 * c['size']
                  and (0 <= x0 - c['x1'] < 2 * c['size'] or 0 <= c['x0'] - x1 < 2 * c['size'])]
        if not beside:
            continue
        line, middle = beside[0], (x0 + x1) / 2
        up.sort(key=lambda c: c['x0'])
        up[-1]['text'] += '/'
        for part, left in ((up, x0), (down, middle)):
            for c in part:
                c['x0'], c['x1'] = left + (c['x0'] - x0) / 2, left + (c['x1'] - x0) / 2
                for key in ('top', 'bottom', 'doctop', 'size', 'height'):
                    if key in c and key in line:
                        c[key] = line[key]
        down.sort(key=lambda c: c['x0'])
        up[-1]['x1'], down[-1]['x1'] = down[0]['x0'], x1      # no space around the slash


def _name_runs(chars) -> None:
    """Labels of chart axes and turned table headings, scattered over the page: the first letter carries the whole
    label, the other letters are dropped, so that it is read in its place and not backwards."""
    runs = []
    for c in chars:
        size = c['x1'] - c['x0'] or 1
        last = runs[-1][-1] if runs else None
        if (last and abs(last['x0'] - c['x0']) < size * 0.6
                and max(last['top'] - c['bottom'], c['top'] - last['bottom']) < size):
            runs[-1].append(c)
        else:
            runs.append([c])
    for run in runs:
        first = min(run, key=lambda c: c['top'])
        first['text'], first['drop'] = _in_order(run), False


def align_scripts(chars) -> None:
    """Indices ("BERT" + "base", "s" + "i") and letters of math fonts sit higher or lower than their line, so they were
    taken for another line and came out in a wrong place. They get the height of the letter they follow."""
    host = prev = None
    for c in chars:
        if not c.get('upright', True) or not c['text'].strip():
            continue
        if host is not None:
            shift = abs(c['matrix'][5] - host['matrix'][5])
            near = -0.3 * host['size'] < c['x0'] - prev['x1'] < 0.6 * host['size']
            ratio = c['size'] / (host['size'] or 1)
            if near and (ratio < 0.85 and 0.5 < shift < host['size'] * 0.6 or 0.85 <= ratio <= 1.18 and shift < 0.5):
                c['top'], c['bottom'], c['doctop'] = host['top'], host['bottom'], host['doctop']
                prev = c
                if ratio >= 0.85:
                    host = {**c, 'top': host['top'], 'bottom': host['bottom'], 'doctop': host['doctop']}
                continue
        host = prev = c


def _sideways(chars, page) -> str:
    """One line of text that runs up or down the page margin, in its own reading order; '' for anything else."""
    x0, x1 = min(c['x0'] for c in chars), max(c['x1'] for c in chars)
    size = statistics.median(c['x1'] - c['x0'] for c in chars)   # letters lie on their side
    if x1 - x0 > size * 2 or not (x1 < page.width * 0.12 or x0 > page.width * 0.88):
        return ''
    return _in_order(chars)


def _in_order(chars) -> str:
    size = statistics.median(c['x1'] - c['x0'] for c in chars)
    up = chars[0]['matrix'][1] > 0
    chars = sorted(chars, key=lambda c: -c['bottom'] if up else c['top'])
    out, prev = '', None
    for c in chars:
        if prev is not None:
            gap = (prev['top'] - c['bottom']) if up else (c['top'] - prev['bottom'])
            if gap > size * 0.15 and not out.endswith(' '):
                out += ' '
        out += c['text']
        prev = c
    return re.sub(r'\s+', ' ', out).strip()


def _segments(words, gap: float):
    """Words of one visual line joined while the space between them is under `gap`: [x0, x1, top, bottom, words]."""
    segs = []
    for w in sorted(words, key=lambda w: (round(w['bottom'] / 2), w['x0'])):
        s = next((s for s in reversed(segs[-6:]) if abs(s[3] - w['bottom']) < (w['bottom'] - w['top']) * 0.4
                  and -1 < w['x0'] - s[1] < gap), None)
        if s:
            s[1], s[2], s[3], s[4] = max(s[1], w['x1']), min(s[2], w['top']), max(s[3], w['bottom']), s[4] + 1
        else:
            segs.append([w['x0'], w['x1'], w['top'], w['bottom'], 1])
    return segs


def _gutter(segs, width: float):
    """The x of an empty vertical strip near the middle with lines of prose on both sides, or None."""
    best = None
    left_edge, right_edge = min(s[0] for s in segs), max(s[1] for s in segs)
    span = right_edge - left_edge
    if span < width * 0.4:
        return None
    x = left_edge + span * 0.35
    while x <= left_edge + span * 0.65:
        crossing = sum(1 for s in segs if s[0] < x < s[1])
        left = [s for s in segs if s[1] <= x]
        right = [s for s in segs if s[0] >= x]
        if len(left) >= MIN_LINES and len(right) >= MIN_LINES:
            key = (crossing, abs(x - (left_edge + right_edge) / 2))
            if best is None or key < best[0]:
                best = (key, x, left, right)
        x += 2
    if best is None:
        return None
    (crossing, _), x, left, right = best
    if crossing > (len(left) + len(right)) * 0.5:
        return None
    # Prose fills its column and has several words in a line; labels with values, forms and price lists do not.
    # One column may be mostly a figure or a table, then the other one has to be clearly prose
    a, b = min(s[0] for s in right), max(s[1] for s in left)
    full = sorted((sum(1 for s in left if s[1] - s[0] > (b - left_edge) * 0.75 and s[4] >= 4),
                   sum(1 for s in right if s[1] - s[0] > (right_edge - a) * 0.75 and s[4] >= 4)))
    if full[0] < 3 or full[1] < MIN_LINES or full[0] < MIN_LINES and full[1] < MIN_LINES * 2:
        return None
    return x


def regions(page, tables, words):
    """Boxes (x0, top, x1, bottom, column?) of the page in reading order; one box for an ordinary page."""
    whole = [(0, 0, page.width, page.height, False)]
    inside = [t.bbox for t in tables]
    free = [w for w in words if not any(b[0] <= (w['x0'] + w['x1']) / 2 <= b[2]
                                        and b[1] <= (w['top'] + w['bottom']) / 2 <= b[3] for b in inside)]
    if len(free) < MIN_LINES * 8:
        return whole
    size = statistics.median(w['bottom'] - w['top'] for w in free)
    segs = _segments(free, size * 0.9)
    x = _gutter(segs, float(page.width))
    if x is None:
        return whole
    # Lines and tables over both columns cut the page into bands; inside a band the left column goes first
    wide = sorted([(s[2], s[3]) for s in segs if s[0] < x < s[1]] +
                  [(b[1], b[3]) for b in inside if b[0] < x - 5 and b[2] > x + 5])
    blocks = []
    for top, bottom in wide:
        # neighbours with nothing column-like between them are one block (a title with its authors, a wide table)
        if blocks and not _prose_between(segs, x, blocks[-1][1], top):
            blocks[-1][1] = max(blocks[-1][1], bottom)
        else:
            blocks.append([top, bottom])
    if blocks and not _prose_between(segs, x, 0, blocks[0][0]):
        blocks[0][0] = 0
    if blocks and not _prose_between(segs, x, blocks[-1][1], page.height):
        blocks[-1][1] = page.height
    out, y = [], 0
    for top, bottom in blocks + [[page.height, page.height]]:
        cut = _cut(segs, y, top) if 0 < top < page.height else top
        if cut - y > 1:
            out += [(0, y, x, cut, True), (x, y, page.width, cut, True)]
            y = cut
        if bottom > y:
            end = _cut(segs, bottom, None) if bottom < page.height else bottom
            out.append((0, y, page.width, end, False))
            y = end
    return out


def _prose_between(segs, x, top, bottom) -> bool:
    """At least three lines of a column between two heights."""
    inner = [s for s in segs if s[2] >= top - 1 and s[3] <= bottom + 1]
    return max(sum(1 for s in inner if s[1] <= x and s[4] >= 3), sum(1 for s in inner if s[0] >= x and s[4] >= 3)) >= 3


def _cut(segs, y, before) -> float:
    """A height between two lines near y, so that no line is cut in halves."""
    if before is None:
        nxt = min((s[2] for s in segs if s[2] > y - 1), default=y + 2)
        return (y + max(nxt, y)) / 2
    prev = max((s[3] for s in segs if s[3] < before + 1), default=before - 2)
    return max(y, (min(prev, before) + before) / 2)


def drop_stray_sections(md: str) -> str:
    """Sections are numbered in a row, so "9 Tasks" between "1 Introduction" and "2 Related Work" is a label of a
    diagram: it becomes text. Needs a chain of at least three sections; headings outside of it are not touched."""
    lines = md.split('\n')
    found = [(i, int(m.group(1))) for i, ln in enumerate(lines) if (m := re.match(r'##? (\d{1,2})\.?\s', ln))]
    chains: list[list[int]] = []        # chains[k]: the longest row of numbers n, n + 1, ... that ends in found[k]
    for k, (_, n) in enumerate(found):
        before = max((chains[j] for j in range(k) if found[j][1] == n - 1), key=len, default=[])
        chains.append(before + [k])
    best = max(chains, key=len, default=[])
    if len(best) >= 3:
        for k in set(range(best[0], best[-1])) - set(best):
            i = found[k][0]
            lines[i] = lines[i].lstrip('#').strip()
    return '\n'.join(lines)


def join_words(md: str) -> str:
    """Words broken at line ends: "trans-" + "lation" -> "translation", "state-" + "of" -> "state-of"."""
    if HYPHEN not in md:
        return md
    md = md.replace(f'/-{HYPHEN} ', '/')        # "answer/-" + "context"
    vocabulary = set(re.findall(r'[^\W\d_]+(?:-[^\W\d_]+)*', md.lower()))

    def one(m):
        a, b = m.group(1), m.group(2)
        last, first = re.split(r'\W', a)[-1].lower(), re.split(r'\W', b)[0].lower()
        if last + first in vocabulary:
            return a + b
        if f'{last}-{first}' in vocabulary or last in KEEP_HYPHEN or not first[:1].islower() and not b[:1].islower():
            return f'{a}-{b}'
        return a + b
    return re.sub(r'(\S*[^\W_])-' + HYPHEN + r' (\S+)', one, md).replace(HYPHEN, '')
