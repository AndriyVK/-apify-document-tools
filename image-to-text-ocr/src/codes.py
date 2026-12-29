"""Article codes in scanned tables ("YA-1002", "АБ-124", "М500"). Latin and Cyrillic capitals look alike, so one cell
cannot tell its alphabet, but the whole column can. The same file is used by document-to-markdown and image-to-text-ocr.
"""
from __future__ import annotations

import re

_LAT = 'ABCEHIKMOPTXY'
_CYR = 'АВСЕНІКМОРТХУ'
TO_CYR, TO_LAT = str.maketrans(_LAT, _CYR), str.maketrans(_CYR, _LAT)
DIGITS = str.maketrans({'З': '3', 'O': '0', 'О': '0', 'I': '1', 'L': '1', 'І': '1', 'Б': '6'})
CODE = re.compile(r'^([^\W\d_]{1,5})((?:\s?[-\u2013/]\s?)?)([\dЗзOoОоIlІ]{2,}(?:[-/.]\d+)*)$')
# Any other code: letters and digits in any order ("B2B-0081", "SM-A515F")
LOOSE = re.compile(r'^(?=.*\d)(?=.*[^\W\d_])(?!\d+[^\W\d_]{1,3}$)(?!.*[^\W\d_]{6})[^\W_]+(?:[-/.,][^\W_]+)*$')
NUMBERS = re.compile(r'^\d+(?:[-/]\d+)+$')     # "50-5058" next to codes with letters may be "SO-5058"
SIZE = re.compile(r'(?<=\d)\s?[xх×]\s?(?=\d)')      # "M8x40", "NYM3x1.5"
# Trade marks and standards that a Latin reading spoils ('ГОСТ' -> 'TOCT', 'ПВС' -> 'TIBC'), and steel grades
KNOWN = re.compile(r'(?:ГОСТ|ДСТУ|ВВГ|АВВГ|ПВС|ШВВП|ПВХ|ПНД|СИП|СІП|ПУГВ|ПУГНП|ПЕ(?=\d))(нг)?'
                   r'(?!(?!АХ)[\u0404-\u042f]{2})')
ISO = re.compile(r'[1IІ]S[O0]+(?=[1-9]\d{2,4}(?:-\d+)?$)')
STEEL = re.compile(r'Ст\d(?:сп|пс|кп)$')
_QUOTES = ' \'"`\u2018\u2019\u201c\u201d'


def _loose(text: str) -> str:
    """A code of an unusual form, '' for other texts. Small letters mean words; only x in sizes is one ("M8x40")."""
    text = SIZE.sub('x', re.sub(r'\s?[-\u2013]\s?', '-', text.strip(_QUOTES)))
    probe = SIZE.sub('0', text)
    return text if len(text) <= 24 and LOOSE.match(probe) and probe == probe.upper() else ''


def _letters(text: str) -> str:
    """The letters that tell the alphabet of a code, '' when the text is not a code."""
    p = _split(text)
    return p[0] if p else re.sub(r'[\W\d_]', '', SIZE.sub('', _loose(text)))


def _vague(text: str) -> bool:
    """A letter next to digits can be a digit and the other way round (O and 0, I and 1, З and 3), and small parts
    of a letter are lost on a scan (Й and И, Ї and І, Щ and Ц)."""
    p = _split(text)
    return not p or bool(re.search('[ИЙІЇЦЩҐ]', p[0])) or not p[1] and (p[0][-1] in 'OОIЗSBБZ' or p[2][0] in '013568')


def _split(text: str):
    m = CODE.match(text.strip(_QUOTES))      # a speck before a code is read as a quote
    if not m or not re.search(r'\d', m.group(3)):
        return None
    # One letter read twice, as a capital and a small one: 'ПпЛл' and 'ПЛл' are 'ПЛ'
    raw = m.group(1)
    word = ''.join(ch for k, ch in enumerate(raw) if not (k and ch.islower() and raw[k - 1] == ch.upper()))
    return word.upper(), m.group(2).strip().replace('\u2013', '-'), m.group(3).upper().translate(DIGITS)


def _in(letters: str, latin: bool) -> str | None:
    """The letters in the given alphabet, None when one of them does not exist there."""
    out = letters.translate(TO_LAT if latin else TO_CYR)
    ok = re.fullmatch(r'[A-Z]+' if latin else r'[\u0400-\u04ff]+', out)
    return out if ok else None


def _twin(letters: str, strict: bool = True) -> bool:
    """All letters look the same in the other alphabet. Y and У differ a little: twins only when not `strict`."""
    return all(ch in _LAT + _CYR and not (strict and ch in 'YУ') for ch in letters)


def _settle(text: str, latin: bool) -> str:
    """The code in capitals of one alphabet, '' when the text is not a code or does not fit the alphabet."""
    p = _split(text)
    if not p:
        text = _loose(text)
        text = text.translate(TO_LAT if latin else TO_CYR) if text and _in(_letters(text), latin) else ''
        return SIZE.sub('x' if latin else 'х', text)
    word = _in(p[0], latin)
    return word + p[1] + p[2] if word else ''


def _only_cyrillic(text: str) -> bool:
    return bool(re.search(r'[\u0400-\u04ff]', re.sub(f'[{_CYR}]', '', text)))


def _stray(cells: dict) -> list:
    """A column that is not a code column as a whole, but has a code: its cells of one word with digits or hyphens."""
    if not any(map(_loose, cells.values())):
        return []
    found = [rc for rc, t in cells.items() if re.search(r'[^\W\d_]', t) and re.fullmatch(r'\S*[\d-]\S*', t)]
    if len(found) * 2 < len(cells):
        return found
    return [rc for rc, t in cells.items() if re.search(r'[^\W\d_]', t) and ' ' not in t]


def capitals(text: str) -> str:
    """A doubtful code after all corrections, in capitals like the others."""
    p = _split(text)
    return ''.join(p) if p else text


def _known(first: str, latin: str, cyr: str) -> str:
    """'TOCT8732' read as 'ГОСТ8732' in Cyrillic is a standard. Its digits come from the reading that has most of them:
    a lost digit is worse than a wrong one, the code still looks right."""
    if STEEL.match(cyr):
        return cyr
    if ISO.match(latin):
        return ISO.sub('ISO', latin)
    m = KNOWN.match(cyr)
    if not m or m.group() == 'ПЕ' and not re.match('П|TI|II|NI|N', first.upper()):
        return ''
    tails = [t.group() for text in (first, latin, cyr) if (t := re.search(r'[\s-]?\d.*', text))]
    if not tails:
        return ''
    tail = max(tails, key=lambda t: len(re.findall(r'\d', t)))
    return m.group() + SIZE.sub('х', tail if ' ' in first + cyr else tail.strip())


def _fuller(a: str, b: str) -> str:
    """The second reading unless it only lost a dot or a hyphen."""
    return a if len(a) > len(b) and re.sub(r'\W', '', a) == re.sub(r'\W', '', b) else b


def _odd_ones(table: list[list[str]]) -> list[tuple[int, int]]:
    """'KxX002' among 'KX001', 'KX003': a letter read twice or lost, while the rest of the column has the same letters."""
    out = []
    for c in range(len(table[0]) if table else 0):
        cells = {r: m for r in range(1, len(table)) if (m := re.fullmatch(r'([^\W\d_]{1,6})(\W?\d+)', table[r][c].strip()))}
        if len(cells) < 6:
            continue
        letters = [m[1].upper() for m in cells.values()]
        usual = max(set(letters), key=letters.count)
        size = len(next(m[2] for m in cells.values() if m[1].upper() == usual))
        strange = [r for r, m in cells.items() if m[1].upper() != usual and abs(len(m[1]) - len(usual)) == 1 and len(m[2]) == size
                   and any(m[1].upper()[:i] + m[1].upper()[i + 1:] == usual or usual[:i] + usual[i + 1:] == m[1].upper()
                           for i in range(max(len(m[1]), len(usual))))]
        if letters.count(usual) >= 0.75 * len(cells) and strange:
            out += [(r, c) for r in strange]
    return out


class CodeCheck:
    """What a person should check in the scanned tables of a file: article codes, numbers, rows that may be missing.
    `alphabet` of the codes: auto, latin or cyrillic."""

    def __init__(self, alphabet: str = 'auto'):
        self.alphabet = alphabet
        self.likely: list[str] = []      # read differently twice: probably wrong
        self.other: list[str] = []
        self.columns: list[str] = []     # nearly every code of the column is doubtful
        self.numbers: list[str] = []     # "Кількість 72 or 12": two readings of a number
        self.lost_rows = 0
        self.unread_tables = 0
        self.cells = self.unsure = 0     # filled cells of the tables, numbers among them to be checked
        self.cell_confs: list[float] = []       # words of the tables, cell by cell: the first reading of a page loses big tables

    def odd_numbers(self, table: list[list[str]], has_text) -> None:
        """Cells of a column of numbers that are no numbers, are shorter or longer than all the others or were not read at all.
        `has_text(row, column)`: whether there is ink in a cell."""
        for c in range(len(table[0]) if len(table) >= 10 else 0):
            column = {r: row[c] for r, row in enumerate(table) if row[c] != '-'}
            digits = {r: re.sub(r'\D', '', t) for r, t in column.items() if re.fullmatch(r'[-+]?\d[\d\s.,]*%?', t)}
            filled = [r for r, t in column.items() if t and (r or r in digits)]
            if len(digits) < 8 or len(digits) < 0.8 * len(filled):
                continue
            head = table[0][c]
            named = {n.split(' or ')[0] for n in self.numbers}
            whole = [len(digits[r]) for r in digits if not re.search(r'[.,%]', column[r])]
            usual = max(set(whole), key=whole.count) if whole else 0
            marks = [re.sub(r'[\d\s]', '', column[r])[-1:] for r in digits if re.search(r'[.,]\d\d$', column[r])]
            comma = max(',.', key=marks.count)
            other = '.,'.replace(comma, '') if marks.count(comma) >= max(5, 0.8 * len(digits)) else None
            for r, text in column.items():
                strange = text and r and r not in digits or r in digits and usual >= 3 and whole.count(usual) >= 0.85 * len(digits) \
                    and not re.search(r'[.,%]', text) and len(digits[r]) != usual \
                    or r in digits and other and re.search(re.escape(other) + r'\d\d$', text)
                if strange and f'{head} {text}'.strip() not in named:
                    self.numbers.append(f'{head} {text}'.strip())
                elif not text and has_text(r, c):
                    self.numbers.append(f'{head} row {r + 1} not read'.strip())

    @property
    def shaky(self) -> bool:
        """So many cells were read differently twice that the others are not to be trusted either."""
        return self.unsure >= 5 and self.unsure > 0.08 * self.cells

    def add(self, table: list[list[str]], doubts: list[tuple[int, int]], likely: set[tuple[int, int]]) -> None:
        """Takes the doubtful cells of one table and puts their codes in capitals like the others."""
        odd = _odd_ones(table)
        doubts, likely = [*doubts, *odd], {*likely, *odd}
        by_column: dict[int, list[int]] = {}
        for r, c in sorted(set(doubts)):
            table[r][c] = capitals(table[r][c])
            if table[r][c]:
                by_column.setdefault(c, []).append(r)
        for c, rows in by_column.items():
            self.likely += [table[r][c] for r in rows if (r, c) in likely]
            if len(rows) >= 5 and len(rows) >= 0.8 * sum(bool(row[c]) for row in table[1:]):
                self.columns.append(table[0][c] or f'number {c + 1}')
            else:
                self.other += [table[r][c] for r in rows if (r, c) not in likely]

    def warnings(self) -> list[str]:
        def names(codes, most=100):
            codes = list(dict.fromkeys(codes))
            return ', '.join(codes[:most]) + (' and more' if len(codes) > most else '')

        twins = [v for v in self.other if (w := _letters(v)) and _twin(w) and not (_vague(v) and 'І' not in w)]
        out = []
        if self.unread_tables:
            out.append(f'{self.unread_tables} table(s) could not be read cell by cell: their words are in the text, without rows and columns')
        if self.lost_rows:
            out.append(f'{self.lost_rows} table(s) in the scan have more lines of text than rows found, rows may be '
                       'merged or missing: compare them with the scan')
        if self.numbers:
            out.append('check these table cells, two readings of the scan differ or a number stands among words: '
                       + names(self.numbers, 300))
        if self.likely:
            out.append('check these article codes first, two readings of the scan differ or the form is unusual: '
                       + names(self.likely))
        if self.columns:
            out.append('compare the whole column with the scan or your catalogue, most of its codes have characters '
                       'that look alike (Latin and Cyrillic letters, O and 0): ' + names(self.columns))
        if unclear := [v for v in self.other if v not in twins]:
            out.append('these article codes have characters that are easy to confuse, check them against the scan: '
                       + names(unclear))
        if twins:
            out.append('the letters of these article codes look the same in Latin and Cyrillic, a scan does not show '
                       'which they are; compare them with your catalogue: ' + names(twins))
        return out


def fix_code_columns(table: list[list[str]], read, cyrillic: bool = True,
                     doubts: list[tuple[int, int]] | None = None, likely: set[tuple[int, int]] | None = None,
                     alphabet: str = 'auto') -> set[tuple[int, int]]:
    """Puts the codes of a column into one alphabet, in capitals. read(cells, latin) reads cells [(row, column)] again
    in one alphabet. `cyrillic`: the table is mostly Cyrillic. Cells that a person should check go to `doubts`,
    those that are probably wrong also to `likely`. `alphabet`: latin or cyrillic when the user knows it.
    Returns the cells that are settled and need no other correction."""
    done: set[tuple[int, int]] = set()
    doubts, likely = [] if doubts is None else doubts, set() if likely is None else likely
    forced = alphabet in ('latin', 'cyrillic')
    if len(table) < 2:
        return done
    for c in range(len(table[0])):
        cells = [(r, c) for r in range(1, len(table)) if table[r][c].strip()]
        first = {rc: table[rc[0]][c].strip() for rc in cells}
        codes = [w for w in map(_letters, first.values()) if w]
        numbers = sum(bool(NUMBERS.match(t)) for t in first.values())
        # "BBIur3x2,5" is no code, but it may be 'ВВГнг3х2,5': such cells are worth the second reading
        spoiled = [t for t in first.values() if re.fullmatch(r'(?=.*[^\W\d_])(?=.*\d)\S+', t) and t != t.lower()]
        few = not codes or len(codes) < max(1, len(cells) * 0.3)
        if few and len(spoiled) < max(1, len(cells) * 0.6):
            doubts += _stray(first)
            continue
        # At least one code in capitals: "see-20", "p-15" in small letters are words
        if not few and not any(_letters(t) and re.sub(r'[^\W\d_]', '', t) != t
                               and not re.search(r'[a-z\u0430-\u045f\u0491]', t) for t in first.values()):
            continue
        readings = {latin: dict(zip(cells, read(cells, latin))) for latin in (True, False)}
        known = {rc: v for rc in cells if (v := _known(first[rc], readings[True].get(rc, ''),
                                                       '' if alphabet == 'latin' else readings[False].get(rc, '')))}
        for rc, v in known.items():
            table[rc[0]][c] = v
            done.add(rc)
            doubts.append(rc)
            if v != first[rc]:
                likely.add(rc)
        if few:
            doubts += [rc for rc, t in first.items() if t in spoiled] if known else _stray(first)
            continue
        letters = ''.join(codes).replace('JI', 'Л')       # Latin reading of 'Л', no real code has it
        only_latin = len(re.findall(r'[A-Z]', re.sub(f'[{_LAT}]', '', letters))) + letters.count('Y')
        only_cyr = len(re.findall(r'[\u0400-\u04ff]', re.sub(f'[{_CYR}]', '', letters)))
        # The wrong alphabet reads letters as digits ("SKU-120" -> "5ку-120"), such text is not a code
        clean = {latin: sum(bool(_settle(t, latin)) for t in got.values()) for latin, got in readings.items()}
        if max(len(codes), *clean.values()) + numbers < len(cells) * 0.6:
            doubts += _stray(first)
            continue
        seen, read_as = (only_latin - only_cyr) / len(letters), (clean[True] - clean[False]) / len(cells)
        lead = 2 * seen + read_as
        if only_latin or only_cyr or clean[True] != clean[False] and not all(map(_twin, codes)):
            latin = lead > 0
        else:       # nothing but look-alikes: "М500" is a grade, codes of several letters are Latin as a rule
            latin = not cyrillic or sum(len(w) > 1 for w in codes) * 2 > len(codes)
        if forced:
            latin = alphabet == 'latin'
        result, mixed = {}, bool(only_latin and only_cyr) and not forced
        for rc in cells:
            a, b = _settle(first[rc], latin), _settle(readings[latin].get(rc, ''), latin)
            other = _settle(first[rc], not latin)
            if rc in known:
                continue
            if not forced and not a and other and 'JI' not in other and other == _settle(
                    readings[not latin].get(rc, ''), not latin):
                # Suppliers mix alphabets in one column: this code has letters that only the other one has
                table[rc[0]][c] = other
                done.add(rc)
                doubts.append(rc)
                mixed = True
                continue
            if a or b:
                table[rc[0]][c] = result[rc] = (_fuller(a, b) if forced else a) if a and b else a or b
                done.add(rc)
            elif forced or first[rc] in (readings[True].get(rc), readings[False].get(rc)):
                done.add(rc)        # "Cr3nc": not a usual code, but both readings agree
            if not (a or b) or a and b and a != b or not _letters(first[rc]) or 'JI' in (other or ''):
                doubts.append(rc)
                if (a or b) or rc not in done or forced:
                    likely.add(rc)
        # Letters after digits ("B2B-0081") in one code: 0, 1, 5 and 8 of the others may be letters too
        inner = any(re.search(r'\d.*[^\W\d_]', v) for v in result.values())
        # Y and У differ a little, but next to codes that fit both alphabets this is no proof
        strict = latin and not only_cyr and not any(_twin(_letters(v)) for v in result.values())
        # The alphabet of a look-alike code comes from its neighbours, which may be wrong in a mixed column
        for rc, v in result.items():
            if _vague(v) or inner and re.search('[01358OОIЗSBZБ]', v):
                doubts.append(rc)
            elif not forced and (
                    seen * read_as < 0 or _twin(_letters(v), strict) or latin and 'У' in first[rc].upper()
                    or latin and _only_cyrillic(_settle(readings[False].get(rc, ''), False))
                    or mixed and _settle(readings[not latin].get(rc, ''), not latin)):
                doubts.append(rc)
    return done
