"""Rows of Word tables with a fixed height too small for their text. Word shows such text, LibreOffice leaves the row empty: the
height becomes the least one. Only the attribute is changed, every other byte of the file stays."""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
PARTS = re.compile(r'word/(?:document\d*|header\d*|footer\d*)\.xml')
HEIGHT = re.compile(rb'<w:trHeight\b[^>]*>')
MAX_PART = 80_000_000       # bytes of one unpacked part


def _twips(margins, side: str) -> int | None:
    e = margins.find(W + side) if margins is not None else None
    v = e.get(W + 'w') if e is not None else None
    return int(float(v)) if v and re.fullmatch(r'\d+(?:\.\d+)?', v) else None


def _number(value: str | None, default: int = 0) -> int:
    return int(float(value)) if value and re.fullmatch(r'\d+(?:\.\d+)?', value) else default


def _too_low(root) -> set[int]:
    """Numbers (in the order of the file) of the fixed heights that leave no place for the margins and one line of text."""
    order = {id(e): n for n, e in enumerate(root.iter(W + 'trHeight'))}
    out = set()
    for table in root.iter(W + 'tbl'):
        base = table.find(f'{W}tblPr/{W}tblCellMar')
        for row in table.findall(W + 'tr'):
            height = row.find(f'{W}trPr/{W}trHeight')
            if height is None or height.get(W + 'hRule') != 'exact':
                continue
            need = 0
            for cell in row.findall(W + 'tc'):
                if not any((t.text or '').strip() for t in cell.iter(W + 't')):
                    continue
                own = cell.find(f'{W}tcPr/{W}tcMar')
                pads = sum(next((v for v in (_twips(own, side), _twips(base, side)) if v is not None), 0) for side in ('top', 'bottom'))
                sizes = [n for n in (_number(s.get(W + 'val')) for s in cell.iter(W + 'sz')) if n]      # half-points
                need = max(need, pads + (min(sizes) if sizes else 20) * 10)
            if _number(height.get(W + 'val')) < need:
                out.add(order[id(height)])
    return out


def free_rows(path: str, dest: str) -> int:
    """Writes a copy of the document with such rows freed and returns how many there were; 0 and no copy when there are none."""
    changed, total = {}, 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not PARTS.fullmatch(info.filename) or info.file_size > MAX_PART:
                continue
            data = z.read(info)
            if b'"exact"' not in data or b'<!DOCTYPE' in data[:2000]:
                continue
            root = ElementTree.fromstring(data)
            low = _too_low(root)
            places = list(HEIGHT.finditer(data))
            if not low or len(places) != sum(1 for _ in root.iter(W + 'trHeight')):
                continue
            for n in sorted(low, reverse=True):
                a, b = places[n].span()
                data = data[:a] + data[a:b].replace(b'"exact"', b'"atLeast"') + data[b:]
            changed[info.filename], total = data, total + len(low)
        if total:
            with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as out:
                for info in z.infolist():
                    out.writestr(info, changed.get(info.filename) or z.read(info))
    return total
