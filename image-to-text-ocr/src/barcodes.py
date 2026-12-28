"""QR codes and barcodes of a page, and what the payment and fiscal QR codes say."""
from __future__ import annotations

import base64
import re
from urllib.parse import parse_qs, urlsplit

import zxingcpp
from PIL import Image

from .bentqr import read_bent

LINEAR = ('EAN', 'UPC', 'Code', 'ITF', 'Codabar', 'DataBar')
NO_CHECK_DIGIT = ('ITF', 'Codabar', 'Code 39')      # these formats can be seen in ordinary print: short ones are noise
MIN_THICK = 0.04                                    # a "barcode" thinner than this part of its length is a line of text


def _box(position) -> tuple[list[int], float]:
    pts = [position.top_left, position.top_right, position.bottom_right, position.bottom_left]
    xs, ys = [p.x for p in pts], [p.y for p in pts]
    a, b, c = pts[0], pts[1], pts[3]
    length = ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5
    thick = ((a.x - c.x) ** 2 + (a.y - c.y) ** 2) ** 0.5
    return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)], thick / max(length, 1)


def _read(gray: Image.Image) -> list:
    try:
        return zxingcpp.read_barcodes(gray)
    except Exception:  # noqa: BLE001 - the library fails on some pictures: a page must not be lost for its codes
        return []


def read_codes(img: Image.Image) -> list[dict]:
    """[{type, text, bbox}] from the top of the page to the bottom."""
    if img.mode in ('RGBA', 'LA', 'P', 'PA'):
        rgba = img.convert('RGBA')
        flat = Image.new('RGB', img.size, 'white')
        flat.paste(rgba, mask=rgba.split()[-1])
        img = flat
    gray = img.convert('L')
    found, scale = _read(gray), 1
    if not found and max(gray.size) <= 2500:        # small codes of phone photos and screenshots
        scale = 2
        found = _read(gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS))
    raw = [(str(c.format), c.text, *_box(c.position)) for c in found]
    out = []
    for kind, text, box, thick in raw:
        if kind == 'EAN-13' and text.startswith('0'):       # the same bars: twelve digits are printed under them
            kind, text = 'UPC-A', text[1:]
        if kind.startswith(LINEAR) and thick < MIN_THICK:
            continue
        if kind.startswith(NO_CHECK_DIGIT) and len(text) < 6:
            continue
        if kind.startswith(('Micro QR', 'rMQR')) and len(text) < 6:       # seen in the middle of a crumpled QR code
            continue
        item = {'type': kind, 'text': text, 'bbox': [round(v / scale) for v in box]}
        if item not in out:
            out.append(item)
    try:
        out += [c for c in read_bent(img, [c['bbox'] for c in out]) if c['text'] not in [o['text'] for o in out]]
    except Exception:  # noqa: BLE001 - an odd picture: the codes that were read stay
        pass
    return sorted(out, key=lambda c: (c['bbox'][1], c['bbox'][0]))


def _amount(text: str | None) -> float | None:
    try:
        return round(float(str(text).strip().replace(',', '.')), 2) or None
    except ValueError:
        return None


def _day(text: str | None) -> str | None:
    m = re.match(r'(20\d\d)-?(\d\d)-?(\d\d)', str(text or ''))
    return '-'.join(m.groups()) if m and 1 <= int(m[2]) <= 12 and 1 <= int(m[3]) <= 31 else None


def _clock(text: str | None) -> str | None:
    m = re.match(r'(\d\d):?(\d\d)', str(text or ''))
    return f'{m[1]}:{m[2]}' if m and int(m[1]) < 24 and int(m[2]) < 60 else None


def _clean(**fields) -> dict:
    return {k: v for k, v in fields.items() if v}


def fields_of_code(text: str) -> dict:
    """Fields written in a fiscal or payment QR code: Ukrainian and Russian receipts, NBU and EPC (SEPA) payments,
    Swiss QR-bill, Czech SPAYD. An unknown code gives an empty dict."""
    text = text.strip()
    parts = urlsplit(text) if text.lower().startswith('http') else None
    if parts and parts.hostname == 'cabinet.tax.gov.ua' and 'cashregs/check' in parts.path:
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        return _clean(documentType='receipt', total=_amount(q.get('sm')), date=_day(q.get('date')),
                      time=_clock(q.get('time')), number=q.get('id'), currency='UAH', cashRegister=q.get('fn'))
    if parts and (parts.hostname or '').endswith('bank.gov.ua') and '/qr/' in parts.path:
        data = parts.path.rsplit('/', 1)[-1] or parts.query
        try:
            raw = base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))
        except ValueError:
            return {}
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            text = raw.decode('cp1251', 'replace')
    if re.match(r't=\d{8}T\d{4}', text) and '&s=' in text:
        q = {k: v[0] for k, v in parse_qs(text).items()}
        return _clean(documentType='receipt', total=_amount(q.get('s')), date=_day(q['t']), time=_clock(q['t'][9:]),
                      number=q.get('i'), currency='RUB', cashRegister=q.get('fn'))
    lines = [x.strip() for x in text.splitlines()]
    if lines[:1] == ['BCD'] and len(lines) >= 7:
        paid = re.fullmatch(r'([A-Z]{3})(\d+(?:[.,]\d{1,2})?)', lines[7]) if len(lines) > 7 else None
        out = _clean(seller=lines[5], iban=lines[6].replace(' ', ''), total=_amount(paid[2]) if paid else None,
                     currency=paid[1] if paid else None)
        if lines[3] == 'UCT' and len(lines) > 8 and re.fullmatch(r'\d{8,10}', lines[8]):
            out['sellerTaxId'] = lines[8]
        return out
    if lines[:1] == ['SPC'] and len(lines) >= 20:
        return _clean(seller=lines[5], iban=lines[3].replace(' ', ''), total=_amount(lines[18]), currency=lines[19])
    if text.startswith('SPD*'):
        q = dict(x.split(':', 1) for x in text.split('*')[2:] if ':' in x)
        return _clean(iban=q.get('ACC', '').split('+')[0], total=_amount(q.get('AM')), currency=q.get('CC'),
                      seller=q.get('RN'), number=q.get('X-VS'))
    return {}
