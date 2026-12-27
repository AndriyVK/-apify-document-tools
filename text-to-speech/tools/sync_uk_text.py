"""Copies the Ukrainian text preparation of the video translator (video-dub/server) into src/uk_*.py, without its
working comments. Run after changes there: python tools/sync_uk_text.py"""
import io
import os
import re
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FROM = os.path.join(ROOT, '..', '..', 'video-dub', 'server')
NAMES = {'speech_text': 'uk_speech', 'numerals': 'uk_numerals', 'terms': 'uk_terms', 'uk_stress': 'uk_letters'}


def strip_comments(src: str) -> str:
    lines = src.split('\n')
    for t in reversed(list(tokenize.generate_tokens(io.StringIO(src).readline))):
        if t.type == tokenize.COMMENT:
            row, col = t.start
            left = lines[row - 1][:col].rstrip()
            if left:
                lines[row - 1] = left
            else:
                del lines[row - 1]
    return '\n'.join(lines)


for name, new in NAMES.items():
    s = strip_comments(open(os.path.join(FROM, name + '.py'), encoding='utf-8').read())
    # working notes in the docstrings stay in the original too
    title = f'"""Ukrainian text for the voice ({name}). Copied by tools/sync_uk_text.py; edit the original."""'
    s = title + s[s.index('"""', 3) + 3:]
    s = re.sub(r'\n +"""(?:(?!""").)*?owner(?:(?!""").)*?"""', '', s, flags=re.S)
    for a, b in NAMES.items():
        s = re.sub(rf'^import {a}$', f'from . import {b} as {a}', s, flags=re.M)
        s = re.sub(rf'^from {a} import', f'from .{b} import', s, flags=re.M)
    # dictionary stress without the grammar model: loads in a moment and needs no torch
    s = s.replace("os.environ.get('UK_STRESS_MODE') == 'lite'", 'True')
    open(os.path.join(ROOT, 'src', new + '.py'), 'w', encoding='utf-8').write(s)
