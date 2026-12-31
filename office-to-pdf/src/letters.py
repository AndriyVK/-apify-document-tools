"""Arabic letters and marks that DejaVu Sans does not have: marks of the Quran, U+FDFA, letters of Urdu, Sindhi and others.

LibreOffice prints Arabic text in DejaVu Sans when the font of the document has no Arabic letters. A letter that DejaVu Sans lacks comes
from another font, the word is put together from two fonts, and its letters lie on each other (31.12.2026). Files with such letters are
printed with the font settings of fonts/arabic.conf, where one font has them all. A needless hit does no harm: only Arabic text differs."""
from __future__ import annotations

import mmap
import re
import zipfile

FONTS = '/etc/fonts/arabic.conf'
# In Noto Naskh Arabic, not in DejaVu Sans
RARE = ('\u0610-\u0614\u0616-\u061a\u0656\u0658\u0659\u065b-\u065f\u0671-\u0673\u0675-\u0678\u06c0-\u06c5\u06c9\u06ca\u06cd\u06cf'
        '\u06d1-\u06d4\u06d6-\u06ef\u06fa-\u06ff\u0750-\u077f\u08a0-\u08ac\u08e4-\u08fe'
        '\ufb50\ufb51\ufba4-\ufba9\ufbae-\ufbc1\ufbdd\ufbe0-\ufbe3\ufbea-\ufbfb\ufc00-\ufd3f\ufd50-\ufdc7\ufdf0-\ufdfd')
TEXT = re.compile(f'[{RARE}]')
NUMBER = re.compile(rb'\\u(-?\d{3,5})|&#(\d{4,5});|&#[xX]([0-9a-fA-F]{3,4});')
# UTF-16 in binary files: such a letter between Arabic letters, spaces or ends of lines
_BESIDE = rb'(?:[\x21-\xff]\x06|[\x0d\x20]\x00)'
WIDE = re.compile(_BESIDE + rb'(?:[\x10-\x14\x16-\x1a\x56\x58\x59\x5b-\x5f\x71-\x73\x75-\x78\xc0-\xc5\xc9\xca\xcd\xcf\xd1-\xd4\xd6-\xef'
                  rb'\xfa-\xff]\x06|[\x50-\x7f]\x07|[\xa0-\xac\xe4-\xfe]\x08|[\x00-\xff]\xfc|[\x00-\x3f\x50-\xc7\xf0-\xfd]\xfd)' + _BESIDE, re.S)
PICTURES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp'}
BLOCK = 1 << 20
MAX_PART = 200_000_000      # bytes of one unpacked part that are looked through


def _in_text(data: bytes) -> bool:
    return (TEXT.search(data.decode('utf-8', 'ignore')) is not None
            or any(TEXT.match(chr(n)) for m in NUMBER.finditer(data) for n in [int(m[3], 16) if m[3] else int(m[1] or m[2]) % 65536]))


def _in_stream(f, wide: bool) -> bool:
    tail, seen = b'', 0
    while seen < MAX_PART and (block := f.read(BLOCK)):
        data = tail + block
        if WIDE.search(data) if wide else _in_text(data):
            return True
        tail, seen = data[-16:], seen + len(block)
    return False


def rare_arabic(path: str, ext: str) -> bool:
    """True when the file has Arabic letters or marks that DejaVu Sans lacks."""
    if ext in PICTURES:
        return False
    with open(path, 'rb') as f:
        head = f.read(4)
        if head.startswith(b'PK'):
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    kind = info.filename.lower().rpartition('.')[2]
                    if kind in ('xml', 'bin'):
                        with z.open(info) as part:
                            if _in_stream(part, kind == 'bin'):
                                return True
            return False
        f.seek(0)
        if head == b'\xd0\xcf\x11\xe0' or head[:2] in (b'\xff\xfe', b'\xfe\xff'):
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                if head[:2] == b'\xfe\xff':
                    return TEXT.search(data[:MAX_PART].decode('utf-16', 'ignore')) is not None
                return WIDE.search(data) is not None
        return _in_stream(f, False)
