"""Fields of receipts and invoices: seller, number, date, sums, tax, IBAN - from the words of the page and its QR codes.

A field that was not found is absent. The total is compared with other numbers of the same page (cash minus change,
net plus tax, the QR code): `totalConfirmed` tells whether one of them agrees."""
from __future__ import annotations

import re
from datetime import date as Day
from difflib import SequenceMatcher

from .barcodes import fields_of_code

# What a line with a sum is about. Longer names first: 'grand total' before 'total'
LABELS = {
    'subtotal': ('sub total', 'subtotal', 'net total', 'total net', 'net', 'net amount', 'net worth', 'amount before tax', 'total excl',
                 'total sales excl', 'zwischensumme', 'nettobetrag', 'netto', 'total ht', 'sous total', 'base imponible',
                 'imponibile', 'subtotale', 'wartosc netto', 'mezisoucet', 'сума без пдв', 'всього без пдв',
                 'разом без пдв', 'итого без ндс', 'сумма без ндс', 'без пдв', 'без ндс', 'проміжна сума', 'subtotaal'),
    'grand': ('grand total', 'total credit', 'credit total', 'amount credited', 'total rounded', 'rounded total', 'total amt rounded', 'total amount rounded', 'net total rounded',
              'total amount due', 'amount due', 'balance due', 'total due', 'total payable', 'amount payable', 'total incl',
              'total inclusive', 'nett total', 'total gross', 'gross total', 'total to pay', 'invoice total',
              'total sales incl', 'inclusive of gst', 'gesamtbetrag', 'gesamtsumme', 'rechnungsbetrag', 'zu zahlen', 'endbetrag', 'bruttobetrag',
              'total ttc', 'net a payer', 'montant total', 'total a pagar', 'importe total', 'totale da pagare',
              'totale complessivo', 'totale fattura', 'do zaplaty', 'suma pln', 'celkem k uhrade', 'te betalen', 'totaal incl',
              'до сплати', 'до оплати', 'всього до сплати', 'разом до сплати', 'всього з пдв', 'разом з пдв',
              'сума з пдв', 'сума до сплати', 'к оплате', 'итого к оплате', 'всего к оплате', 'итого с ндс', 'всего с ндс',
              'total bayar', 'total harga', 'jumlah total'),
    'tax': ('total vat', 'total gst', 'total tax', 'vat', 'gst', 'sales tax', 'service tax', 'tax', 'mwst', 'ust', 'umsatzsteuer', 'tva', 'iva',
            'ptu', 'kwota vat', 'dph', 'btw', 'ppn', 'pb1', 'пдв', 'у т ч пдв', 'в т ч ндс', 'ндс'),
    'charge': ('service charge', 'service chg', 'svc chg', 'svc charge', 'service', 'serv charge', 'pelayanan', 'servis', 'обслуговування', 'обслуживание'),
    'rounding': ('rounding adjustment', 'rounding adj', 'rounding', 'round off', 'заокруглення', 'округлення', 'округление', 'pembulatan'),
    'change': ('change due', 'change', 'ruckgeld', 'rendu', 'cambio', 'resto', 'reszta', 'vraceno', 'wisselgeld', 'решта', 'pewta', 'pешта',
               'сдача', 'kembalian', 'kembali', 'uang kembali'),
    'cash': ('cash received', 'cash tendered', 'cash', 'amount paid', 'payment', 'tendered', 'paid', 'visa', 'mastercard', 'credit card',
             'debit', 'bar', 'gegeben', 'especes', 'efectivo', 'contanti', 'gotowka', 'hotovost', 'contant', 'готівка',
             'картка', 'картою', 'безготівкова', 'наличные', 'наличными', 'картой', 'безналичными', 'tunai', 'bayar'),
    'skip': ('total qty', 'total quantity', 'total item', 'total items', 'total discount', 'discount', 'total saving', 'you saved', 'total pcs',
             'qty', 'item count', 'points', 'balance', 'знижка', 'скидка', 'кількість', 'количество', 'rabatt', 'remise', 'descuento',
             'sconto', 'rabat', 'sleva', 'korting', 'disc', 'diskon'),
    'total': ('total', 'total sales', 'total amount', 'total price', 'total sum', 'summe', 'gesamt', 'betrag', 'totale', 'importe', 'razem', 'suma', 'celkem', 'totaal',
              'сума', 'усього', 'всього', 'разом', 'итого', 'всего', 'итог', 'сумма', 'jumlah', 'valor total'),
}
_ORDER = [(name, kind) for kind, names in LABELS.items() for name in names]
_ORDER.sort(key=lambda x: -len(x[0]))

CURRENCY = (('UAH', r'грн\.?|₴|\bUAH\b|гривень|гривні'), ('RUB', r'₽|руб\.?|\bRUB\b|\bRUR\b'), ('EUR', r'€|\bEUR\b'),
            ('GBP', r'£|\bGBP\b'), ('PLN', r'\bz[łl]\b|\bPLN\b'), ('CZK', r'Kč|\bCZK\b'), ('CHF', r'\bCHF\b'),
            ('MYR', r'\bRM\b|\bMYR\b'), ('IDR', r'\bRp\.?(?=\W|\d)|\bIDR\b'), ('KZT', r'₸|\bKZT\b'), ('TRY', r'₺|\bTRY\b'),
            ('INR', r'₹|\bINR\b|\bRs\.?(?=\W|\d)'), ('JPY', r'¥|\bJPY\b'), ('CAD', r'\bCAD\b|C\$'), ('AUD', r'\bAUD\b|A\$'),
            ('SGD', r'\bSGD\b|S\$'), ('USD', r'\bUSD\b|\$'))

MONTHS = {}
for _i, _names in enumerate((
        'jan januar janvier janv enero ene gennaio gen stycznia sty ledna січня січ января янв january januari',
        'feb februar fevrier fevr febrero febbraio lutego lut unora лютого лют февраля фев february februari',
        'mar marz mars marzo marca brezna березня бер марта мар march maart maret mrz',
        'apr april avril avr abril abr aprile kwietnia kwi dubna квітня кві апреля апр',
        'may mai mayo maggio mag maja kvetna травня тра мая mei',
        'jun juni juin junio giugno giu czerwca cze cervna червня чер июня июн june',
        'jul juli juillet juil julio luglio lug lipca lip cervence липня лип июля июл july',
        'aug august aout agosto ago sierpnia sie srpna серпня сер августа авг augustus agustus',
        'sep sept september septembre septiembre settembre set wrzesnia wrz zari вересня вер сентября сен',
        'oct okt october oktober octobre octubre ottobre ott pazdziernika paz rijna жовтня жов октября окт',
        'nov november novembre noviembre listopada lis listopadu листопада лис ноября ноя nopember',
        'dec dez dezember december decembre diciembre dic dicembre grudnia gru prosince грудня гру декабря дек desember des'), 1):
    for _n in _names.split():
        MONTHS[_n] = _i

_ACCENTS = str.maketrans('áàâäãåąčçćďéèêëęěíìîïłľńňñóòôöõőřŕśšşťúùûüůűýžźżё', 'aaaaaaacccdeeeeeeiiiillnnnoooooorrsssтuuuuuuyzzzе'.replace('т', 't'))
_AMOUNT = re.compile(r'(?<![\d.,/:-])(?<![^\W\d_]{3})(?P<neg>-\s?)?(?P<n>\d{1,3}(?:(?:\s?[.,]\s?|[ \'’])\d{3})+(?:\s?[.,]\s?\d{2})?|\d+\s?[.,]\s?\d{2}|\d+)(?![\w/:%-]|[.,]\d)')
_DATE = re.compile(r'(?<!\d)(\d{1,2})\s?([./-])\s?(\d{1,2})\s?\2\s?((?:19|20)\d\d|\d\d)(?!\d)')
_ISO = re.compile(r'(?<!\d)((?:19|20)\d\d)([./-])(\d{1,2})\2(\d{1,2})(?!\d)')
_WORDY = re.compile(r'(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[ .,/-]{0,3}([^\W\d_]{3,12})[ .,/-]{0,3}((?:19|20)\d\d|\d\d)(?!\d)')
_WORDY_US = re.compile(r'([^\W\d_]{3,9})\.?\s?(\d{1,2})(?:st|nd|rd|th)?,?\s?((?:19|20)\d\d)(?!\d)')
_TIME = re.compile(r'(?<![\d:])([01]?\d|2[0-3])[:.]([0-5]\d)(?:[:.]([0-5]\d))?\s?([AaPp][Mm])?(?![\d:])')


def _plain(text: str) -> str:
    """Letters only, lower case, without accents."""
    text = re.sub(r"[^\w]+|_", ' ', text.lower().translate(_ACCENTS))
    return re.sub(r'\s+', ' ', text).strip()


def _letters(text: str) -> str:
    """As `_plain`, with digits that OCR writes instead of letters turned back."""
    return _plain(re.sub(r'(?<=[^\W\d])[015](?=[^\W\d]|\b)', lambda m: {'0': 'o', '1': 'l', '5': 's'}[m[0]],
                         text.replace('|', 'l').replace('!', 'l')))


def _label(text: str) -> str | None:
    """What the words before a sum say: a key of LABELS."""
    plain = ' ' + re.sub(r'\d+', ' ', _letters(text)) + ' '
    plain = re.sub(r'\bt[oa][tl]a[li]\b', 'total', re.sub(r'\s+', ' ', plain))
    best = None
    for name, kind in _ORDER:
        i = plain.find(' ' + name + ' ')
        if i >= 0 or (len(name) >= 10 and name.replace(' ', '') in plain.replace(' ', '')):
            best = kind
            break
    joined = plain.replace(' ', '')
    if re.search(r'suppl(?:y|ies)', joined):       # 'Total 6% supplies': a part of the sum, one tax rate
        return 'skip'
    if re.search(r'total(?:gst|tax|vat|sst)$|^(?:gst|tax|vat|sst)total', joined):
        return 'tax'
    if best in ('total', None, 'tax'):
        if re.search(r'total(?:qty|item|disc|saving)|(?:qty|items?)total', joined):
            return 'skip'
        if re.search(r'sub-?total', joined):
            return 'subtotal'
        if re.search(r'total(?:rounded|due|payable|incl)|grandtotal', joined):
            return 'grand'
        if re.search(r'excl|before', joined) and 'total' in joined:
            return 'subtotal'
    if best is None and re.search(r'\btotal|total\b', plain) and len(joined) < 24:
        return 'total'
    if best:
        return best
    for word in plain.split():      # a name with one or two letters misread
        if len(word) >= 5:
            for name, kind in _ORDER:
                if ' ' not in name and abs(len(name) - len(word)) <= 1 and len(name) >= 5 \
                        and SequenceMatcher(None, name, word).ratio() >= 0.8:
                    return kind
    return None


def _value(raw: str) -> tuple[float, bool]:
    """(number, whether it is written with cents)."""
    raw = re.sub(r"[\s'’]", '', raw)
    m = re.fullmatch(r'(.*?)[.,](\d{2})', raw)
    if m:
        return round(int(re.sub(r'\D', '', m[1]) or 0) + int(m[2]) / 100, 2), True
    return float(re.sub(r'\D', '', raw)), False


def _rows(words: list[dict]) -> list[dict]:
    """Words of the page as printed lines: {words, text, y, h}. A word is {text, confidence, bbox}."""
    rows: list[dict] = []
    for w in sorted((w for w in words if w['text'].strip()), key=lambda w: w['bbox'][1] + w['bbox'][3] / 2):
        x, y, bw, h = w['bbox']
        mid = y + h / 2
        for row in reversed(rows[-6:]):
            if abs(mid - row['mid']) <= 0.45 * max(min(h, row['h']), 6):
                row['words'].append(w)
                n = len(row['words'])
                row['mid'] += (mid - row['mid']) / n
                row['h'] += (h - row['h']) / n
                break
        else:
            rows.append({'words': [w], 'mid': mid, 'h': h})
    rows.sort(key=lambda r: r['mid'])
    for row in rows:
        row['words'].sort(key=lambda w: w['bbox'][0])
        row['text'] = ' '.join(w['text'] for w in row['words'])
    return rows


def _amounts(text: str) -> list[tuple[float, bool, int]]:
    """Sums of a line: (value, with cents, place in the line)."""
    text = _ISO.sub(lambda m: '#' * len(m[0]), _DATE.sub(lambda m: '#' * len(m[0]), text))
    text = re.sub(r'(?<![^\W\d_]{3})[oOоО](?=\s?[.,]\s?\d)', '0', text)
    text = re.sub(r'(?<=\d)[oOоО](?=[\d.,]|\b)|(?<=[.,])[oOоО]', '0', text)
    out = []
    for m in _AMOUNT.finditer(text):
        value, cents = _value(m['n'])
        out.append((-value if m['neg'] else value, cents, m.start()))
    return out


def _real_day(y: int, m: int, d: int) -> str | None:
    if y < 100:
        y += 2000
    try:
        day = Day(y, m, d)
    except ValueError:
        return None
    return day.isoformat() if 1990 <= y <= Day.today().year + 1 else None


def _dates(rows: list[dict], order: str) -> list[tuple[str, int, str, bool]]:
    """(ISO date, line, as printed, whether day and month could be the other way round)."""
    found, unsure = [], []
    votes = {'dmy': 0, 'mdy': 0}
    for i, row in enumerate(rows):
        text = row['text']
        for m in _ISO.finditer(text):
            if day := _real_day(int(m[1]), int(m[3]), int(m[4])):
                found.append((day, i, m[0], False))
        for m in _DATE.finditer(text):
            a, b, y = int(m[1]), int(m[3]), int(m[4])
            dmy, mdy = _real_day(y, b, a), _real_day(y, a, b)
            if dmy and mdy and dmy != mdy:
                unsure.append((dmy, mdy, i, m[0], m[2]))
            elif dmy or mdy:
                votes['dmy' if dmy else 'mdy'] += dmy != mdy
                found.append((dmy or mdy, i, m[0], False))
        low = text.lower().translate(_ACCENTS)
        for m in _WORDY.finditer(low):
            if m[2] in MONTHS and (day := _real_day(int(m[3]), MONTHS[m[2]], int(m[1]))):
                found.append((day, i, text[m.start():m.end()], False))
        for m in _WORDY_US.finditer(low):
            if m[1] in MONTHS and (day := _real_day(int(m[3]), MONTHS[m[1]], int(m[2]))):
                found.append((day, i, text[m.start():m.end()], False))
    page = ' '.join(r['text'] for r in rows)
    for dmy, mdy, i, raw, sep in unsure:
        sure = True
        if order in votes:
            pick = order
        elif votes['dmy'] != votes['mdy']:
            pick = max(votes, key=votes.get)
        elif sep == '.' or re.search(r'[а-яіїєґ]{3}', page.lower()):
            pick = 'dmy'                                    # nobody writes 12.31.2026
        else:
            pick, sure = 'dmy', False
            if re.search(r'\b[A-Z]{2} \d{5}(?:-\d{4})?\b', page) and '$' in page:
                pick = 'mdy'                                # an address in the United States
        found.append((dmy if pick == 'dmy' else mdy, i, raw, not sure))
    return sorted(found, key=lambda x: x[1])


_DUE = re.compile(r'due|fällig|zahlbar|échéance|vencimiento|scadenza|termin|splatnost|сплатити до|оплатити до|оплатить до|срок оплаты', re.I)
_ISSUED = re.compile(r'date|datum|fecha|data\b|tanggal|дата|від\b|от\b', re.I)


def _find_time(rows, line: int) -> str | None:
    for i in [line, line + 1, line - 1, *range(len(rows))]:
        if not 0 <= i < len(rows):
            continue
        text = _ISO.sub(' ', _DATE.sub(' ', rows[i]['text']))
        for m in _TIME.finditer(text):
            if ':' not in m[0] and i != line:
                continue
            if '.' in m[0] and ':' not in m[0]:
                continue                                    # 10.50 is a price
            h = int(m[1])
            if m[4]:
                h = h % 12 + (12 if m[4].lower() == 'pm' else 0) if h <= 12 else h
            return f'{h:02d}:{m[2]}'
    return None


_NUMBER = re.compile(
    r'(?P<what>credit note|credit memo|tax invoice|invoice|inv|receipt|bill|cash bill|cashbill|document|doc|check|cheque|order|slip|bon|beleg|stornorechnung|storno|gutschrift|avoir|nota de cr[eé]dito|nota di credito|rechnung\w*|facture|factura|fattura|faktura|'
    r'чек|рахунок[- ]фактура|рахунок|видаткова накладна|накладна|акт|счет[- ]фактура|счет|счёт|накладная)(?:\s+на\s+(?:сплату|оплату))?\s*'
    r'(?P<no>(?:number|nummer|num|nr|no|n°|№|#|номер|numero|número|id)\s?[.:#;,]*\s*|[:#№]\s*|(?=\S*\d))'
    r'[:.;#-]*\s*(?P<id>[A-ZА-ЯІЇЄҐ0-9][\w/.-]*(?:\s?[-/]\s?[\w/-]+)?)', re.I)


def _find_number(rows) -> str | None:
    best = None
    for i, row in enumerate(rows):
        for m in _NUMBER.finditer(row['text']):
            token = m['id'].strip('.,-/')
            if sum(c.isdigit() for c in token) < 2 or _DATE.fullmatch(token) or _ISO.fullmatch(token) \
                    or re.fullmatch(r'\d+[.,]\d\d', token):
                continue
            marked = bool(re.search(r'\w|№|#', m['no'] or ''))
            what = m['what'].lower()
            refers = bool(re.search(r'\b(?:refers?|reference|original|zu|до|к)\b', row['text'][:m.start()] + ' ' * (m.start() > 0), re.I))
            rank = (not refers, marked, not re.match(r'order|slip|check|акт', what), sum(c.isdigit() for c in token) >= 4, -i)
            if best is None or rank > best[0]:
                best = (rank, token)
    return best[1] if best else None


_IBAN_SIZE = {c: int(n) for n, names in (
    (15, 'NO'), (16, 'BE'), (18, 'DK FI NL FO GL SD'), (19, 'MK SI'), (20, 'AT BA EE KZ LT LU XK MN'), (21, 'CH HR LI LV'),
    (22, 'BG BH DE GB GE IE ME RS VA'), (23, 'AE GI IL IQ OM SO TL'), (24, 'AD CZ ES MD PK RO SA SE SK TN VG'), (25, 'LY PT ST'),
    (26, 'IS TR'), (27, 'BI DJ FR GR IT MC MR SM'), (28, 'AL AZ BY CY DO GT HU LB NI PL SV'), (29, 'BR EG PS QA UA'),
    (30, 'JO KW MU'), (31, 'MT SC'), (32, 'LC')) for c in names.split()}


def _iban_ok(text: str) -> bool:
    if not re.fullmatch(r'[A-Z]{2}\d{2}[A-Z0-9]{11,30}', text) or _IBAN_SIZE.get(text[:2]) != len(text):
        return False
    return int(''.join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


def _find_iban(rows) -> str | None:
    """Only a number whose check digits agree."""
    for row in rows:
        text = row['text'].upper()
        for m in re.finditer(r'(?<![A-Z0-9])([A-Z]{2}\s?[0-9OISB]{2}(?:\s?[A-Z0-9]){11,30})', text):
            whole = m[1].replace(' ', '')
            part = whole[:_IBAN_SIZE.get(whole[:2], 0)]
            for variant in (part, part[:2] + part[2:4].translate(str.maketrans('OISB', '0158')) + part[4:].replace('O', '0')):
                if _iban_ok(variant):
                    return variant
    return None


_TAX_ID = re.compile(
    r'(?:є?дрпоу|код\s+за\s+єдрпоу|рнокпп|іпн|\bпн\b|\bід\b|инн|\bгст\b|gst\s*(?:id|reg)?\s*(?:no)?|vat\s*(?:id|reg|no|number)+\s*(?:no)?|tax\s*id(?:\s*no)?|'
    r'ust-?\s?id\S*|steuer-?nr|siret|tva\s*intra\S*|nif|cif|p\.?\s?iva|partita iva|nip|dič|btw-?\s?(?:nr|nummer)|tin|npwp|abn|ein)'
    r'[\s.:#№()-]*(?P<id>[A-Z]{0,3}\s?[\d][\d .-]{5,17}\d)', re.I)


def _tax_id(text: str) -> str | None:
    m = _TAX_ID.search(text)
    if not m:
        return None
    token = re.sub(r'\s+', '', m['id'])
    return token if 7 <= sum(c.isdigit() for c in token) <= 16 else None


_SELLER = re.compile(r'\b(seller|sold by|vendor|supplier|from|issued by|verkäufer|vendeur|vendedor|venditore|sprzedawca|dodavatel|'
                     r'постачальник|продавець|одержувач|отримувач|получатель|виконавець|поставщик|продавец|исполнитель)\b\s*[:.]?', re.I)
_BUYER = re.compile(r'\b(client|buyer|bill to|sold to|customer|ship to|käufer|kunde|acheteur|cliente|nabywca|odběratel|'
                    r'покупець|замовник|абонент|споживач|платник|покупатель|заказчик)\b\s*[:.]?', re.I)
_FIRM = re.compile(r'\b(?:s[o0d]n\.?\s?b[hn][do]|bhd|ltd|limited|llc|l\.l\.c|inc|corp|plc|gmbh|ag|kg|ug|s\.?a\.?r\.?l|sas|s\.?l\.?|s\.?r\.?l|s\.?p\.?a|'
                   r'sp\.? z o\.?o|s\.?r\.?o|a\.?s|b\.?v|oy|ab|enterprise|trading|restaurant\w*|store|market|mart|shop|cafe|hotel|'
                   r'тов|фоп|пп|тзов|ат|ооо|ип|ао|зао|оао|магазин|кафе|ресторан|супермаркет|аптека)\b', re.I)
_NOT_NAME = re.compile(r'invoice|receipt|cash bill|\btel\b|\bfax\b|phone|www\.|http|@|\bdate\b|\btime\b|\bno\b\.?\s?\d|welcome|thank|tax id|\bgst\b|\bvat\b|'
                       r'\breg\b|cashier|^cash$|date of|\bqty\b|amount|price|description|total|чек|рахунок|накладна|счет|дата|адреса|адрес|вул\.|ул\.|\bм\. |jalan|\bjln\b|\d+\s+(?:\w+\s+){1,3}(?:st|ave|avenue|rd|road|blvd|lane|ln|drive|dr)\b|\blot\b|street|\bfloor\b|\blevel\b|'
                       r'єдрпоу|іпн|инн|\bпн\b|\bід\b|copy|table\s*(?:no|[\d#:])|order\s*(?:no|[\d#:])', re.I)


def _name_beside(rows, i: int, m) -> str | None:
    """The name after the word 'Seller:' in its line, or under it in the same column."""
    row = rows[i]
    text = row['text'][m.end():]
    if b := _BUYER.search(text):
        text = text[:b.start()]
    if len(re.findall(r'[^\W\d_]', text)) >= 3:
        return _ID_TAIL.sub('', text).strip(' :.,;-')
    pos, left = 0, None
    for w in row['words']:
        if pos + len(w['text']) > m.start():
            left = w['bbox'][0]
            break
        pos += len(w['text']) + 1
    right = min((w['bbox'][0] for w in row['words'] if left is not None and w['bbox'][0] > left and _BUYER.match(w['text'])),
                default=None)
    for below in rows[i + 1:i + 3]:
        part = [w for w in below['words'] if w['bbox'][0] >= (left or 0) - 2 * row['h']
                and (right is None or w['bbox'][0] < right - row['h'])]
        kept = []
        for w in part:      # a wide gap starts the next column
            if kept and w['bbox'][0] - (kept[-1]['bbox'][0] + kept[-1]['bbox'][2]) > 3 * below['h']:
                break
            kept.append(w)
        name = ' '.join(w['text'] for w in kept)
        if len(re.findall(r'[^\W\d_]', name)) >= 3:
            return _ID_TAIL.sub('', name).strip(' :.,;-')
    return None


def _find_seller(rows) -> tuple[str | None, int]:
    for i, row in enumerate(rows):
        if m := _SELLER.search(row['text']):
            starts = m.start() < 3 or (_BUYER.search(row['text']) is not None)
            if starts and (name := _name_beside(rows, i, m)):
                return name, i
    names = {i: _as_name(row) for i, row in enumerate(rows[:10])}
    usual = max(sorted(r['h'] for r in rows)[len(rows) // 2], 1) if rows else 1
    best = None
    for i, text in names.items():
        if not text:
            continue
        row = rows[i]
        conf = sum(w['confidence'] for w in row['words']) / len(row['words'])
        if conf < 45:
            continue
        score = 3 * bool(_FIRM.search(text)) + conf / 50 + min(row['h'] / usual, 2) - 0.35 * i - 2 * text.islower()
        if best is None or score > best[0]:
            best = (score, text, i)
    if not best:
        return None, -1
    _, name, i = best
    own = [w for w in re.findall(r'[^\W\d_]{3,}', _SUFFIX.sub(' ', name))]
    if _SUFFIX.search(name) and len(own) <= 1 and names.get(i - 1) and not names[i - 1].islower():       # 'WESTERN EASTERN / STATIONERY SDN. BHD'
        name = f'{names[i - 1]} {name}'
    elif i + 1 < len(rows) and not _FIRM.search(name):                    # 'HOME MASTER HARDWARE & / ELECTRICAL'
        nxt = rows[i + 1]['text'].strip()
        if name.endswith('&') or re.fullmatch(r'\W*' + _SUFFIX.pattern + r'\W*', nxt, re.I):
            name = f'{name} {nxt}'
    if name.count('"') == 1 and rows[i]['text'].rstrip().endswith('"'):
        name += '"'
    return name, i


_LEGAL = re.compile(r'\b(?:тов|фоп|пп|ат|тдв|ооо|ип|sdn|bhd|ltd|llc|gmbh|inc|s\.?r\.?l|sp\. z)\b', re.I)
_SUFFIX = re.compile(r'\b(?:s[o0d]n\.?\s?b[hn][do]\.?|bhd|ltd|llc|inc|gmbh|co\.?\s?\(\w\))', re.I)


_ID_TAIL = re.compile(r'[,;(\s]+(?:код\s+)?(?:єдрпоу|рнокпп|іпн|інн|инн|vat|gst|ust-?\s?id\w*|nip|tax id|reg\.?\s?no|company no)\b.*$', re.I)


def _as_name(row: dict) -> str | None:
    """The line as a name of a shop or a company, None when it is something else."""
    text = re.sub(r'\([\w\s:.-]*\d[\w\s.-]*\)?', ' ', row['text']).strip(' |:.,;*=-_~\'"‘’“”([{')
    text = re.sub(r'\s+', ' ', _ID_TAIL.sub('', text)).strip(' ,;')
    if _label(text) and not _FIRM.search(text):
        return None             # 'Paid', 'Change 0': the name of a sum
    if re.search(r'[a-z]', text, re.I) and re.search(r'[а-яіїєґ]', text, re.I) and not _LEGAL.search(text):
        return None             # two alphabets in one name: a badly read line
    if re.match(r'\d{1,2}\s?[xх]?\s\W?[^\W\d_]', text, re.I) and not _FIRM.search(text):
        return None             # '1 Pecel Komplit': goods with their quantity
    if re.search(r'\s\d+$', text) or re.search(r'\b(?=\w*[^\W\d_])\w*\d\w*\b', text) and not _FIRM.search(text):
        return None             # goods with a price, a scrap with digits inside words
    letters = len(re.findall(r'[^\W\d_]', text))
    long_words = [w for w in re.findall(r'[^\W\d_]+', text) if len(w) >= 3]
    if letters < 4 or not long_words or letters < 0.6 * len(text.replace(' ', '')) or _NOT_NAME.search(text) or _BUYER.match(text) \
            or _BACK.search(text) and not _FIRM.search(text) \
            or sum(map(len, long_words)) < 0.4 * letters or re.match(r'\d{5}\b', text) \
            or re.search(r'\d[.,]\d{2,3}\b', text):
        return None
    return text


def _parts(text: str, amounts: list) -> list[tuple[str, list]]:
    """'Total Saving 0.00 Total 81.00' names two sums: [(name, its sums)]."""
    parts: list[tuple[str, list]] = []
    start = 0
    for a in amounts:
        name = text[start:a[2]]
        if not parts or (re.search(r'[^\W\d_]{4}', name) and _label(name)):
            parts.append((name, [a]))
        else:
            parts[-1][1].append(a)
        start = a[2] + len(re.match(r'[-\s]*[\d.,\s]*', text[a[2]:])[0].rstrip())
    return parts


def _sums(rows, start: int = 0) -> list[dict]:
    """Lines that name a sum: {kind, value, line, cents, all}."""
    out = []
    for i, row in enumerate(rows):
        text = row['text']
        amounts = _amounts(text)
        parts = _parts(text, amounts)
        if len(parts) < 2:
            first = amounts[0][2] if amounts else len(text)
            label = _label(text[:first]) if first else None
            if label is None and amounts and len(text) < 40:
                label = _label(re.sub(r'[\d.,]+', ' ', text))
            if label and not amounts and label != 'skip' and i + 1 < len(rows):     # the sum stands under its name
                nxt = rows[i + 1]
                if nxt['mid'] - row['mid'] < 2.5 * max(row['h'], nxt['h']) and not re.search(r'[^\W\d_]{4}', nxt['text']):
                    amounts = _amounts(nxt['text'])
            named = [(label, amounts)]
        else:
            named = [(_label(name), its) for name, its in parts]
        for label, its in named:
            coins = [a for a in its if a[1]]
            use = coins or its
            if label == 'skip' or label and use:
                out.append({'kind': label, 'value': use[-1][0] if use else 0.0, 'cents': bool(coins), 'line': i,
                            'all': [a[0] for a in use]})
    return out


def _near(a: float, b: float, by: float = 0.011) -> bool:
    return abs(a - b) <= by


_GROUPED = re.compile(r'(?<![\d.,/-])\d{1,3}(?:\s?[.,]\s?\d{3})+(?!\s?[.,]?\d)')
_SUMMARY = re.compile(r'(?:gst|tax|vat|sst)\s*(?:summary|code|analysis)|summary', re.I)


def _pick_total(rows, back: bool = False) -> dict:
    """`back`: a refund, its sums may have a minus."""
    sign = abs if back else lambda v: v
    sums = [{**s, 'value': sign(s['value']), 'all': [sign(v) for v in s['all']]} for s in _sums(rows)]
    every = [(sign(v), cents, i) for i, r in enumerate(rows) for v, cents, _ in _amounts(r['text'])]
    coins = sum(cents for _, cents, _ in every)
    # sums without cents (rupiah, yen): written with thousands groups, else a bare number is a quantity
    whole = sum(len(_GROUPED.findall(r['text'])) for r in rows)
    with_cents = coins > 0 and coins >= whole
    ok = lambda s: s['cents'] == with_cents and (with_cents or s['value'] >= 100)      # noqa: E731
    by = lambda *kinds: [s for s in sums if s['kind'] in kinds and (ok(s) or not s['value'])]      # noqa: E731
    paid = [round(c['value'] - d['value'], 2) for c in by('cash') for d in by('change')
            if 0 <= d['line'] - c['line'] <= 3 and c['value'] > d['value'] > 0]
    taxes = [v for x in by('tax') for v in x['all'] if v > 0]
    charges = [0.0] + [v for x in by('charge') for v in x['all'] if v > 0]
    rounding = [0.0] + [k * s['value'] for s in by('rounding') for k in (1, -1) if abs(s['value']) < 1 or not with_cents]
    nets = [n['value'] for n in by('subtotal') if n['value'] > 0]
    top = max((g['value'] for g in by('grand')), default=0)
    nets += [t['value'] for t in by('total') if 0 < t['value'] < top]
    made = {round(n + t + c + r, 2) for n in nets for t in [0.0] + taxes for c in charges for r in rounding if t or c or r}
    # with every part that the page names: a net sum with the service charge and without the tax is not the total
    full = {round(n + t + c + r, 2) for n in nets for t in taxes or [0.0] for c in charges[1:] or [0.0] for r in rounding if t or c}
    table = [i for i, r in enumerate(rows) if _SUMMARY.search(r['text'])]       # sums of the tax table below the total
    for s in sums:
        if len(s['all']) == 2 and table and s['line'] > table[0] and min(s['all']) >= 0 and s['all'][1]:
            made.add(round(sum(s['all']), 2))
    # Ukrainian receipts print the tax of 20 or 7 % that is inside the total: a pair of such sums is no accident
    local = _CYRILLIC.search(' '.join(r['text'] for r in rows))
    of_tax = lambda v: local and v >= 20 and any(e >= 2 and any(_near(e, v * p / (100 + p), 0.006) for p in (20, 7))      # noqa: E731
                                                 for e, cents, _ in every if cents)
    options = []
    for s in by('grand', 'total'):
        v = s['value']
        if v <= 0:
            continue
        proof = []
        if any(_near(v, p) for p in paid):
            proof.append('cash')
            v = next(p for p in sorted(paid, key=lambda p: abs(p - v)))      # 3.99 on the line, 4.00 paid
        last = s['all'][-3:]
        if any(_near(v, m, 0.021) for m in made) or (
                len(last) == 3 and _near(last[0] + last[1], last[2], 0.021) and last[1] > 0):
            proof.append('sum')
        # the same sum twice proves something only under different names
        if of_tax(v):
            proof.append('tax')
        if any(o['kind'] != s['kind'] and _near(o['value'], v, 0.001) for o in by('grand', 'total', 'cash')):
            proof.append('repeated')
        elif sum(_near(e, v) and i != s['line'] for e, _, i in every) > 0:
            proof.append('printed')
        inside = table and s['line'] > table[0] and len(s['all']) == 2
        score = 2.0 * (s['kind'] == 'grand') + 2.5 * ('cash' in proof) + 1.5 * ('sum' in proof) + 2.5 * ('tax' in proof) + 1.2 * ('repeated' in proof) \
            + 0.8 * ('printed' in proof) + 0.8 * s['line'] / max(len(rows), 1) - 4 * bool(inside)
        options.append((score, v, proof, s))
    options.sort(key=lambda o: -o[0])
    if options:
        score, v, proof, s = options[0]
        proof = [p for p in proof if p != 'printed']
        rivals = [o for o in options[1:] if (o[3]['kind'] == 'grand' or set(o[2]) - {'printed'}) and abs(o[1] - v) > 0.1 and (with_cents or abs(o[1] - v) > 100)]
        if rivals and not {'cash', 'tax'} & set(proof):
            proof = []
        if proof or rivals or not (paid or made):
            later = any(x['line'] > s['line'] for x in by('rounding'))
            for r in rounding[1:] if later else ():          # 23.79 and rounding 0.01: 23.80 is paid
                near = round(v + r, 2)
                if r and v not in paid and (near in paid or any(
                        _near(e, near, 0.001) and i > s['line'] for e, _, i in every)):
                    return {'total': near, 'proof': proof, 'sums': sums, 'line': s}
            return {'total': v, 'proof': proof, 'sums': sums, 'line': s}
    # the word 'total' was not read, but a printed sum is what the other numbers give
    for e, cents, i in reversed(every):
        if cents == with_cents and e > 0 and not top and (e in full and e not in nets or e in paid):
            return {'total': e, 'proof': ['sum'], 'sums': sums}
    for c in by('cash') if not options else ():         # 'СУМА' in tall letters was not read, the payment and its tax were
        if of_tax(c['value']):
            return {'total': c['value'], 'proof': ['tax'], 'sums': sums, 'line': c}
    if options:
        return {'total': options[0][1], 'proof': [], 'sums': sums, 'line': options[0][3]}
    return {'sums': sums, 'proof': []}


_BACK = re.compile(r'\b(?:refund|credit note|credit memo|avoir|nota de cr[eé]dito|nota di credito|storno\w*|накладна на повернення|returned goods|sales return|повернення|возврат\w*|gutschrift|erstattung|remboursement|reembolso|rimborso|zwrot)\b', re.I)
_NOTE = re.compile(r'credit (?:note|memo)|avoir|gutschrift', re.I)
_BACK_WITH = set('cash card credit debit visa mastercard refund refunded receipt slip note total amount sale sales return returned goods '
                 'чек чека видатковий фіскальний повернення товару коштів сума разом готівка картка возврат возврата прихода '
                 'кассовый сумма итого наличными картой gutschrift erstattung beleg betrag remboursement montant reembolso '
                 'importe rimborso importo zwrot paragon kwota memo avoir facture nota crédito credito storno stornorechnung '
                 'stornobeleg rechnung nummer number накладна накладная товара'.split())


def _is_refund(rows) -> bool:
    """A title or a sum that says the money went back. Any other word in the line makes it a rule of the shop:
    'No cash refund', 'Refund within 7 days'."""
    paid = [s['line'] for s in _sums(rows) if s['kind'] in ('subtotal', 'grand', 'total', 'cash')]
    for i, row in enumerate(rows):
        if paid and i > paid[0] and _NOTE.search(row['text']):
            continue            # below the sums a credit note is a way to pay
        if _BACK.search(row['text']):
            others = [w for w in re.findall(r'[^\W\d_]{3,}', row['text'].lower()) if w not in _BACK_WITH]
            if not others and not re.search(r'\b(?:no|n0|ng|не|без|if)\b', row['text'], re.I):
                return True
    return False


def _is_prose(rows) -> bool:
    """Many long lines of words, as no receipt has, or a title of another document."""
    title = ' '.join(r['text'] for r in rows[:4])
    if re.search(r'\b(?:договір|договор|контракт|contract|agreement|vertrag|contrat|umowa|звіт|отчет|отчёт|report)\b', title, re.I):
        return True
    return sum(len(re.findall(r'[^\W\d_]{3,}', r['text'])) >= 7 for r in rows) >= 6


_CYRILLIC = re.compile(r'[а-яіїєґ]{4}', re.I)
_RATE = re.compile(r'(?<![\d.,])(\d{1,2}(?:[.,]\d{1,2})?)(?:\s?%|(?<=[.,]\d\d)96(?!\d))')


def _tax(found: dict, rows) -> dict:
    total, out = found.get('total'), {}
    if not total:
        return out
    row = found.get('line')
    if row and len(row['all']) >= 3:
        net, tax, gross = row['all'][-3:]
        if tax > 0 and _near(net + tax, gross, 0.021):
            return {'subtotal': net, 'tax': tax}
    nets = [s for s in found['sums'] if s['kind'] == 'subtotal' and 0 < s['value'] <= total + 0.05]
    taxes = [s for s in found['sums'] if s['kind'] == 'tax' and 0 < s['value'] < total * 0.4]
    for n in nets:
        for t in taxes:
            if _near(n['value'] + t['value'], total, 0.051):
                return {'subtotal': n['value'], 'tax': t['value']}
    for t in taxes:         # tax inside the total: checked by its rate
        for m in _RATE.finditer(rows[t['line']]['text']):
            rate = float(m[1].replace(',', '.'))
            if 0 < rate < 40 and _near(t['value'], total * rate / (100 + rate), 0.021):
                return {'tax': t['value']}
    return out


def read_fields(words: list[dict], codes: list[dict] = (), order: str = 'auto') -> tuple[dict | None, list[str]]:
    """(fields, what to check by eye). None when the page does not look like a receipt or an invoice."""
    rows = _rows(words)
    from_code: dict = {}
    qr_totals: set[float] = set()
    for code in codes:
        said = fields_of_code(code['text'])
        if said.get('total'):
            qr_totals.add(said['total'])
        for k, v in said.items():
            from_code.setdefault(k, v)
    page = '\n'.join(r['text'] for r in rows)
    back = _is_refund(rows)
    found = _pick_total(rows, back)
    if not back and any(s['kind'] == 'grand' and s['value'] < 0 for s in found['sums']) and not found.get('total'):
        back, found = True, _pick_total(rows, True)      # nothing but a negative total
    fields: dict = {}
    notes: list[str] = []
    if re.search(r'invoice|rechnung|facture|factura|fattura|faktura|рахунок|накладна|счет|счёт', page, re.I):
        fields['documentType'] = 'invoice'
    if re.search(r'receipt|cash bill|cashier|\bchange\b|касир|кассир|фіскальн|фискальн|\bчек\b|решта|сдача|kassenbon|ticket de caisse|paragon|kembali',
                 page, re.I):
        fields['documentType'] = 'receipt'
    seller, line = _find_seller(rows)
    if seller:
        fields['seller'] = seller
    for row in rows[max(line, 0):] if line >= 0 else rows:
        if tax_id := _tax_id(row['text']):
            fields['sellerTaxId'] = tax_id
            break
    if iban := _find_iban(rows):
        fields['iban'] = iban
    if number := _find_number(rows):
        fields['number'] = number
    dates = _dates(rows, order)
    due = [d for d in dates if _DUE.search(rows[d[1]]['text'])]
    issued = [d for d in dates if d not in due]
    if issued:
        day = max(issued, key=lambda d: (bool(_ISSUED.search(rows[d[1]]['text'])) or bool(_TIME.search(rows[d[1]]['text'])), -d[1]))
        fields['date'], fields['dateText'] = day[0], day[2]
        if day[3]:
            notes.append(f'date {day[2]} can be read two ways, taken as {day[0]}: set dateOrder')
        if clock := _find_time(rows, day[1]):
            fields['time'] = clock
    if due:
        fields['dueDate'] = due[0][0]
    for code, pattern in CURRENCY:
        if re.search(pattern, page, 0 if code in ('MYR', 'IDR', 'PLN') else re.I):
            fields['currency'] = code
            break
    if found.get('total'):
        fields.update(_tax(found, rows))
        fields['total'] = found['total']
        fields['totalConfirmed'] = bool(found['proof'])
    if from_code:
        paid = from_code.get('total')
        printed = fields.get('total')
        gap = abs(paid - printed) if paid and printed else 0
        rounded = any(_near(gap, abs(s['value']), 0.001) for s in found['sums'] if s['kind'] == 'rounding' and 0 < abs(s['value']) < 1)
        several = len(qr_totals) > 1
        clash = gap > 0.001 and not rounded or several
        # the print has no total: is the code of this very receipt?
        same = printed or not from_code.get('cashRegister') or any(_near(v, paid, 0.001) for r in rows for v, cents, _ in _amounts(r['text']) if cents) \
            or any(re.search(r'(?<!\d)0*' + re.escape(str(from_code[k])) + r'(?!\d)', page) for k in ('number', 'cashRegister') if from_code.get(k)) \
            or from_code.get('date') and from_code['date'] in [d[0] for d in _dates(rows, order)]
        if paid and not same and not several:
            clash = True
            notes.append(f'total: {paid:.2f} is taken from the QR code, nothing on the page confirms it: check it')
        elif several:
            said = ', '.join(f'{v:.2f}' for v in sorted(qr_totals))
            notes.append(f'total: QR codes with different sums ({said}): there may be more than one receipt, check it')
            from_code = {} if printed else from_code
        elif clash and not fields['totalConfirmed'] and any(cents and _near(v, paid, 0.001) for r in rows for v, cents, _ in _amounts(r['text'])):
            clash = False           # the total was misread in its line, but the same sum stands elsewhere, as the payment
        elif clash and fields['totalConfirmed']:
            # the QR code of another receipt in the picture: nothing it says belongs to this page
            notes.append(f"total: the QR code says {paid:.2f}, the print {printed:.2f}; the print is taken, check it")
            from_code = {}
        elif clash:
            notes.append(f'total: the QR code says {paid:.2f}' + f', the print was read as {printed:.2f}; the QR code is taken, check it')
            fields.pop('tax', None)
            fields.pop('subtotal', None)
        if rounded and printed:         # cash is rounded: the print has the sum that was paid
            from_code.pop('total', None)
        fields.update({k: v for k, v in from_code.items() if k not in ('seller', 'number') or k not in fields
                       or k == 'seller' and 'iban' in from_code or k == 'number' and 'cashRegister' in from_code})
        if from_code.get('date'):
            fields.pop('dateText', None)
            notes = [n for n in notes if not n.startswith('date ')]
        if paid:
            fields['totalConfirmed'] = not clash
    if back and ('total' in fields or 'documentType' in fields):
        fields['documentType'] = 'refund'
        fields.update({k: -abs(fields[k]) for k in ('subtotal', 'tax', 'total') if k in fields})
    # a book page with the word 'invoice' is not an invoice
    if 'total' not in fields and not from_code \
            and not ('documentType' in fields and {'number', 'date', 'iban', 'sellerTaxId'} & set(fields)):
        return None, []
    if 'documentType' not in fields and not from_code and _is_prose(rows):
        return None, []             # a contract, a report or a book with a table of sums
    if 'total' in fields and not fields['totalConfirmed'] and not any(n.startswith('total') for n in notes):
        notes.append(f"total {fields['total']:.2f} is not confirmed by other numbers of the page: check it")
    if 'total' not in fields:
        notes.append('total was not found')
    keys = ('documentType', 'seller', 'sellerTaxId', 'number', 'date', 'dateText', 'time', 'dueDate', 'currency', 'subtotal',
            'tax', 'total', 'totalConfirmed', 'iban', 'cashRegister')
    return {k: fields[k] for k in keys if k in fields}, notes


def has_sums(words: list[dict]) -> bool:
    """Whether something in the reading looks like a receipt or an invoice: two sums, or a sum with its name."""
    rows = _rows(words)
    coins = sum(cents for r in rows for _, cents, _ in _amounts(r['text'])) + sum(len(_GROUPED.findall(r['text'])) for r in rows)
    return not _is_prose(rows) and (coins >= 2 or any(s['kind'] in ('grand', 'total', 'subtotal', 'cash') for s in _sums(rows)))


def best_fields(readings, codes: list[dict] = (), order: str = 'auto') -> tuple[dict | None, list[str]]:
    """Fields from several readings of one page: `readings` gives lists of words, the next one is asked for only while the
    total is not confirmed. Two readings that agree on the total confirm nothing: they can share a mistake."""
    results = []
    for words in readings:
        fields, notes = read_fields(words, codes, order)
        if fields:
            results.append((fields, notes))
            if fields.get('totalConfirmed'):
                break
    if not results:
        return None, []
    totals = [f['total'] for f, _ in results if 'total' in f]
    fields, notes = max(results, key=lambda r: (r[0].get('totalConfirmed', False), totals.count(r[0].get('total')),
                                                -results.index(r)))
    for other, _ in results:        # what this reading has not seen
        if other.get('seller') and _LEGAL.search(other['seller']) and not _LEGAL.search(fields.get('seller', '')):
            fields['seller'] = other['seller']
        for k in ('seller', 'sellerTaxId', 'number', 'date', 'time', 'dueDate', 'currency', 'iban', 'documentType'):
            if k in other and k not in fields:
                fields[k] = other[k]
                if k == 'date' and 'dateText' in other:
                    fields['dateText'] = other['dateText']
    if 'cashRegister' in fields and fields.get('currency') == 'UAH' and not _LEGAL.search(fields.get('seller', '')):
        fields.pop('seller', None)          # a Ukrainian receipt always names a company or a sole trader: this is a scrap
    return fields, notes
