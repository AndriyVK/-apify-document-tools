"""Ukrainian text for the voice (numerals). Copied by tools/sync_uk_text.py; edit the original."""
from __future__ import annotations

import re

from num2words import num2words

YEAR_WORDS = {
    'ru': {'году': 'loc', 'года': 'gen', 'год': 'nom', 'годом': 'ins'},
    'uk': {'році': 'loc', 'року': 'gen', 'рік': 'nom', 'роком': 'ins'},
}
DATIVE_PREPS = {'ru': {'к', 'ко', 'по'}, 'uk': {'к', 'до'}}
ENDINGS = {
    'ru': {'hard': {'nom': 'ый', 'gen': 'ого', 'dat': 'ому', 'loc': 'ом', 'ins': 'ым'},
           'soft': {'nom': 'ий', 'gen': 'его', 'dat': 'ему', 'loc': 'ем', 'ins': 'им'}},
    'uk': {'hard': {'nom': 'ий', 'gen': 'ого', 'dat': 'ому', 'loc': 'ому', 'ins': 'им'},
           'soft': {'nom': 'ій', 'gen': 'ього', 'dat': 'ьому', 'loc': 'ьому', 'ins': 'ім'}},
}
_RX = {lang: re.compile(r'(?:(\b\w+)\s+)?\b(\d{3,4})\s+(' + '|'.join(sorted(words, key=len, reverse=True)) + r')\b',
                        re.IGNORECASE)
       for lang, words in YEAR_WORDS.items()}


def _decline(word: str, case: str, lang: str) -> str:
    """Last word of an ordinal in the nominative masculine -> the given case."""
    low = word.lower()
    if lang == 'ru':
        if low.endswith('третий'):
            return word[:-2] + {'nom': 'ий', 'gen': 'ьего', 'dat': 'ьему', 'loc': 'ьем', 'ins': 'ьим'}[case]
        if low.endswith(('ый', 'ой')):
            e = ENDINGS['ru']['hard'][case]
            return word if case == 'nom' else word[:-2] + e
    else:
        if low.endswith('третій'):
            return word[:-2] + ENDINGS['uk']['soft'][case]
        if low.endswith('ий'):
            return word[:-2] + ENDINGS['uk']['hard'][case]
    return word


def year_words(year: int, case: str, lang: str) -> str:
    words = num2words(year, lang=lang, to='ordinal').split()
    if lang == 'uk' and words[:1] == ['одна'] and len(words) > 1:
        words = words[1:]
    words[-1] = _decline(words[-1], case, lang)
    return ' '.join(words)


def years_in_words(text: str, lang: str) -> str:
    if lang not in YEAR_WORDS:
        return text

    def repl(m):
        prep, year, noun = m.group(1), int(m.group(2)), m.group(3)
        case = YEAR_WORDS[lang][noun.lower()]
        if prep and prep.lower() in DATIVE_PREPS[lang] and case == 'loc':
            case = 'dat'
        if not 100 <= year <= 2999:
            return m.group(0)
        words = year_words(year, case, lang)
        if not prep and (m.start() == 0 or re.search(r'[.!?…]\s*$', text[:m.start()])):
            words = words[0].upper() + words[1:]
        return (prep + ' ' if prep else '') + words + ' ' + noun

    return _RX[lang].sub(repl, text)


MONTHS = {
    'uk': ('січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня',
           'листопада', 'грудня'),
    'ru': ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября',
           'декабря'),
}
DAY_ACC_PREPS = {'uk': {'на', 'по'}, 'ru': {'на', 'по'}}
DAY_DAT_PREPS = {'uk': set(), 'ru': {'к', 'ко'}}
DAY_PREPS = {'uk': {'на', 'по', 'до', 'з', 'із', 'зі', 'від', 'після', 'перед', 'за', 'о', 'об', 'у', 'в', 'між', 'близько'},
             'ru': {'на', 'по', 'до', 'с', 'со', 'от', 'после', 'перед', 'за', 'к', 'ко', 'в', 'во', 'между', 'около'}}
_SUF = r'(?:-?(?:го|ого|ге|те|е|є|ое|ье))?'
_DAY_RX = {lang: re.compile(r'(?:(\b\w+)\s+)?\b(\d{1,2})' + _SUF + r'(?:\s*[-–—]\s*(\d{1,2})' + _SUF + r')?\s+('
                            + '|'.join(months) + r')\b',
                            re.IGNORECASE)
           for lang, months in MONTHS.items()}


def _day_case(word: str, case: str, lang: str) -> str:
    """Last word of an ordinal in the nominative masculine -> neuter in the case («п'ятий» -> «п'ятого», «п'яте»)."""
    if case in ('gen', 'dat'):
        return _decline(word, case, lang)
    low = word.lower()
    if lang == 'uk':
        if low.endswith('ій'):
            return word[:-2] + 'є'
        if low.endswith('ий'):
            return word[:-2] + 'е'
    else:
        if low.endswith('третий'):
            return word[:-2] + 'ье'
        if low.endswith(('ый', 'ой')):
            return word[:-2] + 'ое'
    return word


def day_words(day: int, case: str, lang: str) -> str:
    words = num2words(day, lang=lang, to='ordinal').split()
    words[-1] = _day_case(words[-1], case, lang)
    return ' '.join(words)


def days_in_words(text: str, lang: str) -> str:
    if lang not in MONTHS:
        return text

    def repl(m):
        prep, a, b, month = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        if not 1 <= a <= 31 or (b and not 1 <= int(b) <= 31):
            return m.group(0)
        p = (prep or '').lower()
        case = 'acc' if p in DAY_ACC_PREPS[lang] else 'dat' if p in DAY_DAT_PREPS[lang] else 'gen'
        is_prep = p in DAY_PREPS[lang]
        words = day_words(a, case, lang)
        if b and not is_prep:
            words = ('з ' if lang == 'uk' else 'с ') + day_words(a, 'gen', lang) + ' по ' + day_words(int(b), 'acc', lang)
        elif b:
            words += ' - ' + day_words(int(b), case, lang)
        if prep is None and (m.start() == 0 or re.search(r'[.!?…]\s*$', text[:m.start()])):
            words = words[0].upper() + words[1:]
        return (prep + ' ' if prep else '') + words + ' ' + month

    def first(m):
        return m.group(1) + ' ' + day_words(int(m.group(2)), 'gen', lang) + m.group(3)
    months = '|'.join(MONTHS[lang])
    text = re.sub(r'(?i)\b(з|із|зі|від|с|со|от)\s+(\d{1,2})(\s+(?:по|до)\s+\d{1,2}\s+(?:' + months + r')\b)',
                  lambda m: first(m) if 1 <= int(m.group(2)) <= 31 else m.group(0), text)
    return _DAY_RX[lang].sub(repl, text)
