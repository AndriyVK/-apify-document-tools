"""Words the author has typed in place of the line above the footnotes. Word prints them, LibreOffice always draws a line, so they are named."""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
MAX_PART = 80_000_000       # bytes of one unpacked part
LOST = 'text in place of the line above the {}s is not in the PDF, a plain line is there: "{}"'
LOST_NEXT = 'text that Word prints when {}s go on to the next page is not in the PDF: "{}"'
KINDS = {'separator': LOST, 'continuationSeparator': LOST_NEXT, 'continuationNotice': LOST_NEXT}


def lost_separators(path: str) -> list[str]:
    out = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        main = next((n for n in names if re.fullmatch(r'word/document\d*\.xml', n)), None)
        for kind in ('footnote', 'endnote'):
            part = f'word/{kind}s.xml'
            if not main or part not in names or max(z.getinfo(part).file_size, z.getinfo(main).file_size) > MAX_PART:
                continue
            data = z.read(part)
            if b'eparator"' not in data and b'continuationNotice"' not in data or b'<!DOCTYPE' in data[:2000]:
                continue
            texts: dict[str, str] = {}
            for note in ElementTree.fromstring(data).iter(W + kind):
                text = re.sub(r'\s+', ' ', ''.join(t.text or '' for t in note.iter(W + 't'))).strip()
                if note.get(W + 'type') in KINDS and re.search(r'\w', text.replace('_', '')):        # "______" is a line too
                    texts.setdefault(text, KINDS[note.get(W + 'type')])
            if texts and f'<w:{kind}Reference '.encode() in z.read(main):       # without notes Word prints no line
                out += [lost.format(kind, t if len(t) <= 100 else t[:100].rstrip() + '...') for t, lost in texts.items()]
    return out
