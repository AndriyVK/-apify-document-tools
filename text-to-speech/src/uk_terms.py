"""Ukrainian text for the voice (terms). Copied by tools/sync_uk_text.py; edit the original."""
from __future__ import annotations

import re

from num2words import num2words

_BATTERY = (r'batter|lipo|li-?po|li-?ion|lifepo|\bpack|\bcells?\b|mah|milliamp|volt|аккум|акум|батаре|банк|'
            r'ли-?по|липо|лі-?по|ліпо|мач|ма·?ч|маг|ма·?год|вольт')
_MOTOR = r'motor|stator|мотор|двигун|двигател|статор'
_INVERTER = r'inverter|инвертор|інвертор|гибрид|гібрид|солнечн|сонячн|panel|панел'


def _near(text: str, pos: int, words: str, span: int = 60) -> bool:
    return re.search(words, text[max(0, pos - span):pos + span], re.IGNORECASE) is not None


def fix_heard(text: str) -> str:
    """The recognized text with misheard designations set right (only where the words around say what they are)."""
    if not text:
        return text

    def cells(m):
        if not _near(m.string, m.start(), _BATTERY):
            return m.group(0)
        return f'{m.group(1)}S' + (f'{m.group(2)}P' if m.group(2) else '') + (' ' if m.group(3) else '')
    text = re.sub(r'(?<![\w.,])(\d{1,2})[ -]?(?:L|ass|S\'s|[СSs]|эс|ес)(?:(\d)[ -]?P)?(?:(?=(\d{3,5}))|(?![\w]))', cells, text)
    text = re.sub(r'(?<![\w.,])(\d{1,2})S(?:(\d)P)?-(?=\d{3,5})', lambda m: m.group(0)[:-1] + ' ', text)

    def kv(m):
        return f'{m.group(1)}KV' if _near(m.string, m.start(), _MOTOR) else m.group(0)
    text = re.sub(r'(?<![\w.,])(\d{3,4}) ?(?:[kK][vV]|кВ|KB)(?![\w])', kv, text)

    def deye(m):
        return 'Deye' if _near(m.string, m.start(), _INVERTER) else m.group(0)
    text = re.sub(r'(?<!\w)(?:ДЕЯ|Дея|ДЕЄ|Деє|Дейє|Дейе|Дэй|Деи|Dei|Day)(?!\w)', deye, text)
    return text


TERMS_RULE = ('Technical designations stay exactly as written, in Latin letters and digits - do not translate them, do '
              'not write them in words, do not expand them: battery cells in series and parallel like 6S, 4S2P '
              '(cells, never liters or seconds), motor KV (rpm per volt, not kilovolts), motor and propeller sizes like '
              '2207, 5x4.3, capacity and discharge like 1300 mAh, 100C, connectors like XT60, chips and models like F7, '
              'ESP32, i7, RTX 4090, and abbreviations such as FPV, ESC, FC, VTX, ELRS, OSD, PID, GPS, BMS, MPPT, '
              'LiFePO4, PV, UPS, CPU, GPU, SSD, API, VPN; a brand stays a brand (Deye, DJI, EcoFlow). ')

_DOT = {'uk': 'крапка', 'ru': 'точка'}
_ON = {'uk': 'на', 'ru': 'на'}
_ZERO = {'uk': 'нуль', 'ru': 'ноль'}
_ES = {'uk': 'е́с', 'ru': 'э́с'}
_PI = {'uk': 'пі', 'ru': 'пи'}
_KV = {'uk': 'ка ве́', 'ru': 'ка вэ́'}


def _num(n: int, lang: str) -> str:
    """A number as said: «тисяча сімсот», not «одна тисяча сімсот»."""
    w = num2words(n, lang=lang)
    return re.sub(r'^(?:одна|один) (тисяча|тысяча|мільйон|миллион)', r'\1', w)


def _words(n: str, lang: str) -> str:
    if '.' in n or ',' in n:
        a, b = re.split(r'[.,]', n, maxsplit=1)
        return f'{_num(int(a), lang)} {_DOT[lang]} ' + ' '.join(num2words(int(d), lang=lang) for d in b)
    return _num(int(n), lang)


def _pair(two: str, lang: str) -> str:
    """«07» -> «нуль сім», «22» -> «двадцять два»."""
    return f'{_ZERO[lang]} {num2words(int(two[1]), lang=lang)}' if two[0] == '0' else num2words(int(two), lang=lang)


def designations(text: str, lang: str) -> str:
    """Designations the voice reads as the people who use them say them (before the numbers and abbreviations)."""
    if lang not in _DOT or not text:
        return text
    text = re.sub(r'(?<![\w.,])(\d+(?:[.,]\d+)?) ?А(?=[.,;:!?)]|\s*$)', r'\1 A', text)
    text = re.sub(r'(?<![\w.,])(\d+(?:[.,]\d+)?) ?В(?=[.,;:!?)]|\s*$)', r'\1 V', text)
    text = re.sub(r'(?<![\w.,])(\d{1,2})S(?:(\d{1,2})P)?(?![\w])',
                  lambda m: f'{num2words(int(m.group(1)), lang=lang)} {_ES[lang]}'
                  + (f' {num2words(int(m.group(2)), lang=lang)} {_PI[lang]}' if m.group(2) else ''), text)
    text = re.sub(r'(?<![\w.,])(\d{3,5}) ?KV(?![\w])', lambda m: f'{_num(int(m.group(1)), lang)} {_KV[lang]}', text)
    text = re.sub(r'(?<![\w.,])(\d{1,2}(?:[.,]\d)?) ?[xх×] ?(\d{1,2}(?:[.,]\d{1,2})?)(?![\w.,]\d)',
                  lambda m: f'{_words(m.group(1).rstrip(".,"), lang)} {_ON[lang]} {_words(m.group(2), lang)}', text)

    def motor(m):
        before, after = m.string[max(0, m.start() - 30):m.start()], m.string[m.end():m.end() + 15]
        if not (re.search(rf'(?:{_MOTOR})\w*\s+(?:\w+\s+)?$', before, re.IGNORECASE)
                or re.match(rf'\s*(?:{_MOTOR})', after, re.IGNORECASE)):
            return m.group(0)
        return f'{_pair(m.group(1)[:2], lang)} {_pair(m.group(1)[2:], lang)}'
    text = re.sub(r'(?<![\w.,])(\d{4})(?![\w.,]\d|\s?(?:року|році|рік|роком|года|году|год|годом|рр|гг)\b)', motor, text)
    return text
