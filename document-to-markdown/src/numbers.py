"""Numbers of table cells next to their text: the value, how it is written and whether that is certain. 1,234 is a thousand in one
country and one point two in another: other cells of the column, the table and the document decide, and when they do not, no value is
given. The text of the cells is never changed."""
from __future__ import annotations

import re
from decimal import Decimal

_MONEY = r'(?:[$€£¥₴₽₸₹₺₪₩]|(?:USD|EUR|GBP|UAH|RUB|PLN|CHF|CZK|HUF|RON|TRY|KZT|CAD|AUD|JPY|CNY|INR|Kč|zł|lei|Ft|kr|TL|Rs|грн|руб|р|тг)\.?)'
_CELL = re.compile(rf'(?P<open>\()?\s*(?P<sign>[-+\u2212])?\s*{_MONEY}?\s*(?P<sign2>[-+\u2212])?\s*(?P<body>\d(?:[\d.,\' \u00a0\u202f\u2019]*\d)?)\s*'
                   rf'(?P<percent>%)?\s*{_MONEY}?\s*(?P<close>\))?', re.IGNORECASE)
_SPACES = re.compile(r"[ '\u00a0\u202f\u2019]")
COMMA, POINT = '1.234,56', '1,234.56'       # names of the two ways of writing


def _read(text: str):
    """(sign, digits with separators, percent) or None when the cell is not one number."""
    m = _CELL.fullmatch(text.strip())
    if not m or bool(m['open']) != bool(m['close']):
        return None
    body = m['body']
    if _SPACES.search(body):            # spaces only between groups of three
        head = re.split(r'[.,](?=[^.,]*$)', body)[0] if re.search(r'[.,]\d*$', body) else body
        if not re.fullmatch(r"\d{1,3}(?:[ '\u00a0\u202f\u2019]\d{3})+", head):
            return None
        body = _SPACES.sub('', body)
        grouped = True
    else:
        grouped = False
    if re.fullmatch(r'0\d+', re.split(r'[.,]', body)[0]) or len(re.sub(r'\D', '', body)) > 15:
        return None                     # a code, a phone, an account
    negative = bool(m['open']) or '-' in (m['sign'], m['sign2']) or '\u2212' in (m['sign'], m['sign2'])
    return negative, body, bool(m['percent']), grouped


def _style(body: str, grouped: bool) -> str | None | bool:
    """COMMA or POINT when the number itself tells, None when both readings are possible, False when it is no number, '' when
    there is no separator."""
    marks = re.findall(r'[.,]', body)
    if not marks:
        return ''
    parts = re.split(r'[.,]', body)
    if len(set(marks)) == 2:
        if marks.count(marks[-1]) > 1 or len(parts[0]) > 3 or any(len(p) != 3 for p in parts[1:-1]):
            return False
        return COMMA if marks[-1] == ',' else POINT
    if len(marks) > 1:                  # 1.234.567; dates and versions have other groups
        if len(parts[0]) > 3 or parts[0] == '0' or any(len(p) != 3 for p in parts[1:]):
            return False
        return POINT if marks[0] == ',' else COMMA
    if len(parts[1]) != 3 or len(parts[0]) > 3 or parts[0] == '0' or grouped:
        return COMMA if marks[0] == ',' else POINT
    return None


def _value(body: str, style: str, negative: bool) -> int | float:
    plain = body.replace('.', '').replace(',', '.') if style == COMMA else body.replace(',', '')
    number = Decimal(plain)
    number = -number if negative else number
    return int(number) if number == number.to_integral_value() else float(number)


def _only(styles: list[str]) -> str | None:
    found = {s for s in styles if s}
    return found.pop() if len(found) == 1 else None


def _no_header(table: list[list[str]]) -> bool:
    """Whether the first row is a row like the others: a list without a heading has its first price there. Years are a heading."""
    columns = []
    for c in range(len(table[0])):
        below = [row[c] for row in table[1:] if c < len(row) and row[c].strip()]
        if len(below) >= 3 and sum(_read(t) is not None for t in below) >= 0.8 * len(below):
            columns.append(c)
    first = [table[0][c].strip() for c in columns]
    return any(_read(t) and re.search(r'\d[.,]\d', t) for t in first) and all(not t or _read(t) for t in first)


def read_numbers(tables: list[list[list[str]]]) -> list[dict]:
    """Numbers of all tables: {table, row, column, text, value, format, decidedBy}; an uncertain one has value None, ambiguous
    True and both `candidates`. Rows and columns are counted from 0, as in `tables`; the header row is left out,
    a first row that is no header is not."""
    cells = []
    for t, table in enumerate(tables):
        if not table:
            continue
        first = 0 if _no_header(table) else 1
        for r, row in enumerate(table[first:], first):
            for c, text in enumerate(row):
                got = _read(text)
                style = _style(got[1], got[3]) if got else False
                if style is not False:
                    cells.append((t, r, c, text, got, style))
    by_column: dict[tuple, list] = {}
    by_table: dict[int, list] = {}
    for t, _, c, _, _, style in cells:
        by_column.setdefault((t, c), []).append(style)
        by_table.setdefault(t, []).append(style)
    everywhere = _only([s for *_, s in cells])
    out = []
    for t, r, c, text, (negative, body, percent, _), style in cells:
        item = {'table': t, 'row': r, 'column': c, 'text': text}
        by = 'cell'
        if style is None:
            column, table = {s for s in by_column[t, c] if s}, {s for s in by_table[t] if s}
            # two ways of writing in one column: the page itself is not consistent, nobody else may decide
            for by, found in (('column', column), ('table', table), ('document', {everywhere} if everywhere else set())):
                if found:
                    style = found.pop() if len(found) == 1 else None
                    break
        if style is None:
            item.update(value=None, ambiguous=True, candidates=[_value(body, s, negative) for s in (POINT, COMMA)])
        else:
            item.update(value=_value(body, style or POINT, negative))
            if style:
                item.update(format=style, decidedBy=by)
        if percent:
            item['percent'] = True
        out.append(item)
    return out
