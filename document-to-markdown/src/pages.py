"""Pages of a PDF in the result: blank scans, a short report per page and the pages of every RAG chunk."""
from __future__ import annotations

import re

from .contrast import FEW_CHARS


def nearly_empty(pages: list[dict]) -> str | None:
    """A warning about pages with something on them but almost no text in the result."""
    lost = [str(p['page']) for p in pages if p.pop('content', False) and p['characters'] < FEW_CHARS]
    if not lost:
        return None
    return ('page(s) ' + ', '.join(lost[:50]) + (' and more' if len(lost) > 50 else '')
            + ' have pictures or marks (also very pale ones) but almost no text was read: look at them')


def page_status(text: str, confidence: float | None, blank: bool, content: bool, least: float) -> str:
    """'ok', 'blank', 'unread' (something is there, but no text came out) or 'low_confidence'."""
    if not text.strip():
        return 'unread' if content and not blank else 'blank'
    return 'low_confidence' if confidence is not None and confidence < least else 'ok'


def badly_read(pages: list[dict], least: float = 60) -> str | None:
    """A warning about scanned pages whose text is likely to have mistakes."""
    weak = [f"{p['page']} ({p['confidence']:g})" for p in pages if (p.get('confidence') or least) < least]
    if not weak:
        return None
    return ('page(s) ' + ', '.join(weak[:50]) + (' and more' if len(weak) > 50 else '')
            + f' were read with low confidence (below {least:g} of 100): check them by eye')


def _bare(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, with the place of each one in the text."""
    at = [i for i, ch in enumerate(text) if ch.isalnum()]
    return ''.join(text[i] for i in at).lower(), at


def page_starts(md: str, texts: list[tuple[int, str]]) -> list[tuple[int, int]]:
    """(place in the Markdown, page number) for every page whose text is found there. The text changes on the way
    (joined words, removed headers), so a page is looked for by several short samples from its beginning."""
    whole, at = _bare(md)
    if len(whole) != len(at):       # a letter that becomes two in lower case: places would shift
        whole = ''.join(md[i].lower()[:1] for i in at)
    out, pos, due = [], 0, 0        # `due`: where the page should begin, by the length of the pages before it
    for page, text in texts:
        bare = ''.join(ch.lower()[:1] for ch in text if ch.isalnum())
        if not bare:
            continue
        best = None
        for skip in range(0, min(len(bare), 600), 15):
            sample = bare[skip:skip + 40]
            if len(sample) < 12 and skip:
                break
            # a table header or a title can stand on every page: the place nearest to the due one
            found = whole.find(sample, pos)
            while found >= 0:
                away = abs(found - skip - due)
                if best is None or away < best[0]:
                    best = (away, found, skip, len(sample))
                if found - skip > due:
                    break
                found = whole.find(sample, found + 1)
            if best and best[0] <= max(60, len(bare) // 10):
                break
        if best is None:
            due += len(bare)
            continue
        _, found, skip, size = best
        start = max(pos, found - skip)
        out.append((at[start], page))
        pos, due = found + size, start + len(bare)
    return out


def add_pages(chunks: list[dict], md: str, starts: list[tuple[int, int]]) -> list[dict]:
    """Gives every chunk `page` and `pageEnd`: the pages where its text begins and ends."""
    if not starts:
        return chunks
    whole = ''.join(ch.lower()[:1] for ch in md if ch.isalnum())
    at = [i for i, ch in enumerate(md) if ch.isalnum()]
    pos = 0

    def page_at(place: int) -> int:
        return next((p for start, p in reversed(starts) if start <= place), starts[0][1])

    for chunk in chunks:
        bare = ''.join(ch.lower()[:1] for ch in chunk['text'] if ch.isalnum())
        if bare:
            # the header of a table may be given to rows that stand without it in the text: such lines are passed over
            begin, end = None, pos
            for line in chunk['text'].split('\n'):
                part = ''.join(ch.lower()[:1] for ch in line if ch.isalnum())
                if part and whole.startswith(part, end):
                    begin, end = end if begin is None else begin, end + len(part)
            if begin is None:
                found = whole.find(bare, pos)
                begin = found if found >= 0 else pos
                end = min(begin + len(bare), len(at))
            first, last = page_at(at[min(begin, len(at) - 1)]), page_at(at[max(end - 1, 0)])
            pos = end
        else:
            first = last = page_at(at[min(pos, len(at) - 1)]) if at else starts[0][1]
        chunk['page'], chunk['pageEnd'] = first, last
    return chunks
