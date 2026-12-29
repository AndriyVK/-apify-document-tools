"""Long subtitle lines cut into short ones: at the end of a sentence or a part of it, else between words, never inside one. The time of a
cut is taken from the times of the words, or in proportion to the letters when there are none (captions, translations)."""
from __future__ import annotations

import math
import re

_ENDS = '.!?\u2026\u3002\uff01\uff1f'
_PAUSES = ',;:\uff0c\u3001\uff1b\uff1a'


def _cuts(text: str) -> list[tuple[int, float]]:
    """(place, how bad it is to cut there: 0 after a sentence, 1 between any words, more after a short one: "and", "the", "в")."""
    out = []
    for m in re.finditer(r'\s+', text):
        before = text[:m.start()].rstrip('"\'\u00bb\u201d)')[-1:]
        dash = text[m.end():m.end() + 1] in '-\u2013\u2014'
        short = len(re.search(r'\w*$', text[:m.start()])[0]) in (1, 2, 3)
        out.append((m.end(), 0.0 if before in _ENDS and before else 0.35 if before in _PAUSES and before or dash else 1.5 if short else 1.0))
    if len(out) < len(text) / 25:           # a language without spaces
        out += [(i + 1, 0.0 if ch in _ENDS else 0.35 if ch in _PAUSES else 1.0) for i, ch in enumerate(text[:-1])
                if ord(ch) > 0x2e80 and text[i + 1] not in _ENDS + _PAUSES]
    return sorted(set(out))


def split_text(text: str, limit: int) -> list[str]:
    """Parts of at most `limit` characters (a longer word stays whole), about equal in length."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    target = len(text) / math.ceil(len(text) / limit)
    places = [(p, bad) for p, bad in _cuts(text) if len(text[:p].rstrip()) <= limit]
    if not places:
        after = [p for p, _ in _cuts(text)]
        if not after:
            return [text]
        cut = after[0]
    else:
        cut = min(places, key=lambda x: abs(x[0] - target) / limit + 0.45 * x[1] + (0.6 if x[0] < 0.25 * limit else 0))[0]
    return [text[:cut].rstrip(), *split_text(text[cut:], limit)]


def _bounds(segment: dict, parts: list[str], words: list[dict] | None) -> list[float]:
    """Times where the parts begin, except the first."""
    start, end = float(segment['start']), float(segment['end'])
    counts = [len(p.split()) for p in parts]
    inside = [w for w in words or [] if start - 0.3 <= float(w['start']) and float(w['end']) <= end + 0.3]
    if len(inside) == sum(counts):
        out, n = [], 0
        for c in counts[:-1]:
            n += c
            out.append(min(max(float(inside[n]['start']), start), end))
        return out
    total, gone, out = sum(map(len, parts)), 0, []
    for p in parts[:-1]:
        gone += len(p)
        out.append(start + (end - start) * gone / total)
    return out


def short_cues(segments: list[dict], limit: int, words: list[dict] | None = None) -> list[dict]:
    """The segments as subtitle lines of at most `limit` characters; 0 leaves them as they are."""
    if limit <= 0:
        return segments
    out = []
    for s in segments:
        parts = split_text(s['text'], limit)
        if len(parts) < 2:
            out.append(s)
            continue
        times = [float(s['start']), *_bounds(s, parts, words), float(s['end'])]
        times = [max(times[:i + 1]) for i in range(len(times))]
        out += [{'start': round(a, 2), 'end': round(b, 2), 'text': p} for a, b, p in zip(times, times[1:], parts)]
    return out
