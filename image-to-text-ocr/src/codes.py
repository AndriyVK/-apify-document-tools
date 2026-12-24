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


def _split(text: str):
    m = CODE.match(text.strip())
    if not m or not re.search(r'\d', m.group(3)):
        return None
    return m.group(1).upper(), m.group(2).strip().replace('\u2013', '-'), m.group(3).upper().translate(DIGITS)


def _in(letters: str, latin: bool) -> str | None:
    """The letters in the given alphabet, None when one of them does not exist there."""
    out = letters.translate(TO_LAT if latin else TO_CYR)
    ok = re.fullmatch(r'[A-Z]+' if latin else r'[\u0400-\u04ff]+', out)
    return out if ok else None


def fix_code_columns(table: list[list[str]], read) -> set[tuple[int, int]]:
    """Puts the codes of a column into one alphabet, in capitals. read(cells, latin) reads cells [(row, column)] again
    in one alphabet. Returns the cells that are settled and need no other correction."""
    done: set[tuple[int, int]] = set()
    if len(table) < 2:
        return done
    for c in range(len(table[0])):
        cells = [(r, c) for r in range(1, len(table)) if table[r][c].strip()]
        parts = {rc: _split(table[rc[0]][c]) for rc in cells}
        codes = [p for p in parts.values() if p]
        if not codes or len(codes) < max(1, len(cells) * 0.6):
            continue
        raw = ''.join(re.findall(r'[^\W\d_]', ''.join(table[r][k] for (r, k), p in parts.items() if p)))
        if sum(ch.islower() for ch in raw) * 2 > len(raw):      # "no 15", "see-20": words, not codes
            continue
        letters = ''.join(p[0] for p in codes)
        only_latin = len(re.findall(r'[A-Z]', re.sub(f'[{_LAT}]', '', letters))) + letters.count('Y')
        only_cyr = len(re.findall(r'[\u0400-\u04ff]', re.sub(f'[{_CYR}]', '', letters)))
        if only_latin != only_cyr:
            latin = only_latin > only_cyr
        else:       # nothing but look-alikes: "М500" is a grade, codes of several letters are Latin as a rule
            latin = sum(len(p[0]) > 1 for p in codes) * 2 > len(codes)
        again = []
        for rc in cells:
            p = parts[rc]
            word = _in(p[0], latin) if p else None
            if word:
                table[rc[0]][c] = word + p[1] + p[2]
                done.add(rc)
            else:
                again.append(rc)
        if again:
            for rc, text in zip(again, read(again, latin)):
                p = _split(text)
                word = _in(p[0], latin) if p else None
                if word:
                    table[rc[0]][c] = word + p[1] + p[2]
                    done.add(rc)
    return done
