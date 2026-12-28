"""Fields of receipts and invoices from words with places, QR codes and barcodes. No Tesseract needed."""
import base64

import numpy as np
import pytest
import zxingcpp
from PIL import Image

from src.barcodes import fields_of_code, read_codes
from src.fields import _amounts, _iban_ok, _label, best_fields, has_sums, read_fields


def words(*lines, width=1000):
    """A line is a text or (left text, right text)."""
    out = []
    for i, line in enumerate(lines):
        for part, x in zip(line if isinstance(line, tuple) else (line,), (40, width - 200)):
            for word in part.split():
                out.append({'text': word, 'confidence': 95.0, 'bbox': [x, 30 + i * 46, 16 * len(word), 30]})
                x += 16 * (len(word) + 1)
    return out


UA = ('ТОВ "ПРИКЛАД МАРКЕТ"', 'м. Львів, вул. Шевченка, 10', 'ПН 123456789012', ('Хліб', '32,50 А'), ('Молоко', '54,90 А'),
      ('СУМА', '87,40'), ('ПДВ А 20,00%', '14,57'), ('ГОТІВКА', '100,00'), ('РЕШТА', '12,60'), 'ЧЕК № 1845021', '28.12.2026 14:35:20')


def test_ukrainian_receipt():
    f, notes = read_fields(words(*UA))
    assert notes == []
    assert f == {'documentType': 'receipt', 'seller': 'ТОВ "ПРИКЛАД МАРКЕТ"', 'sellerTaxId': '123456789012', 'number': '1845021',
                 'date': '2026-12-28', 'dateText': '28.12.2026', 'time': '14:35', 'tax': 14.57, 'total': 87.4, 'totalConfirmed': True}


def test_misread_total_is_not_confirmed_and_the_qr_code_wins():
    bad = [('СУМА', '37,40') if x[0] == 'СУМА' else x for x in UA if x[0] not in ('ГОТІВКА', 'РЕШТА')]
    f, notes = read_fields(words(*bad))
    assert f['total'] == 37.4 and f['totalConfirmed'] is False and 'not confirmed' in notes[0]
    code = {'text': 'https://cabinet.tax.gov.ua/cashregs/check?fn=4000123456&id=1845021&sm=87.40&time=1435&date=20261228'}
    f, notes = read_fields(words(*bad), [code])
    assert f['total'] == 87.4 and not f['totalConfirmed'] and f['cashRegister'] == '4000123456' and 'QR code says 87.40' in notes[0]
    f, notes = read_fields(words(*UA), [code])
    assert f['totalConfirmed'] and notes == []


def test_qr_code_of_another_receipt():
    other = {'text': 'https://cabinet.tax.gov.ua/cashregs/check?fn=99&id=777&sm=999.10&time=0101&date=20250101'}
    own = {'text': 'https://cabinet.tax.gov.ua/cashregs/check?fn=4000123456&id=1845021&sm=87.40&time=1435&date=20261228'}
    f, notes = read_fields(words(*UA), [other])
    assert f['total'] == 87.4 and not f['totalConfirmed'] and f['date'] == '2026-12-28' and f['number'] == '1845021'
    assert 'cashRegister' not in f and '999.10' in notes[0]
    assert not read_fields(words(*UA), [own, other])[0]['totalConfirmed']
    assert not read_fields(words('фото'), [own, other])[0]['totalConfirmed']


def test_findings_of_the_independent_check():
    f, _ = read_fields(words('THE CORNER TABLE', '12 Old Mill Road', 'Date: 12/28/2026', ('TOTAL', '-13.52'), ('CASH REFUND', '13.52')))
    assert f['total'] == -13.52 and f['totalConfirmed'] and f['seller'] == 'THE CORNER TABLE'
    f, _ = read_fields(words('ТОВ "Приклад Тепло"', 'Рахунок № 118 від 01.12.2026', 'Абонент: Іваненко Іван', ('До сплати', '815,20')))
    assert f['seller'] == 'ТОВ "Приклад Тепло"' and f['total'] == 815.2
    assert read_fields(words('ДОГОВІР ПОСТАВКИ', 'Сторони домовились', ('Загальна сума', '48 000,00'))) == (None, [])


def test_invoices():
    f, _ = read_fields(words('Рахунок на оплату № 2057 від 15 грудня 2026 р.', 'Постачальник: ТОВ "Приклад Буд"', 'Код ЄДРПОУ 12345678',
                             'IBAN UA213223130000026007233566001', 'Покупець: ФОП Іваненко І. І.', ('Разом без ПДВ:', '5 400,00'),
                             ('ПДВ 20%:', '1 080,00'), ('Всього з ПДВ:', '6 480,00')))
    assert (f['number'], f['date'], f['seller'], f['subtotal'], f['tax'], f['total'], f['totalConfirmed']) == (
        '2057', '2026-12-15', 'ТОВ "Приклад Буд"', 5400.0, 1080.0, 6480.0, True)
    assert f['iban'] == 'UA213223130000026007233566001' and f['sellerTaxId'] == '12345678'
    f, _ = read_fields(words('Muster Technik GmbH', 'Rechnung Nr. RE-2026-0417', 'Datum: 03.12.2026', 'Zahlbar bis 17.12.2026',
                             ('Nettobetrag', '1.250,00 €'), ('MwSt 19%', '237,50 €'), ('Gesamtbetrag', '1.487,50 €')))
    assert (f['number'], f['date'], f['dueDate'], f['currency'], f['total']) == ('RE-2026-0417', '2026-12-03', '2026-12-17', 'EUR', 1487.5)


def test_receipt_with_charges_and_rounding():
    f, _ = read_fields(words('BISTRO', ('SUB TOTAL', '295.00'), ('SERVICE CHARGE 10%', '29.50'), ('GST 6%', '19.47'),
                             ('ROUNDING ADJ', '-0.02'), ('', '343.95')))
    assert f['total'] == 343.95 and f['totalConfirmed']         # the word 'total' was not read
    f, _ = read_fields(words('Toko Contoh', ('Subtotal', '41,364'), ('Tax', '4,136'), ('Total', '45,500'), ('CASH', '50,000')))
    assert f['total'] == 45500 and f['totalConfirmed']          # no cents in rupiah


def test_two_different_grand_totals_confirm_nothing():
    f, notes = read_fields(words('SHOP', ('Total excl GST', '45.00'), ('GST', '0.90'), ('Total incl of GST', '15.90'),
                                 ('Total amt rounded', '45.90')))
    assert not f['totalConfirmed'] and notes


@pytest.mark.parametrize('text,order,day,sure', [
    ('Date: 03/04/2026', 'auto', '2026-04-03', False), ('Date: 03/04/2026', 'mdy', '2026-03-04', True),
    ('Date: 03.04.2026', 'auto', '2026-04-03', True), ('Date: 12/28/2026', 'auto', '2026-12-28', True),
    ('Date: March 4, 2026', 'auto', '2026-03-04', True), ('Date: 31/02/2026', 'auto', None, True),
    ('Дата: 5 січня 2026', 'auto', '2026-01-05', True), ('Date: 2026-01-05', 'auto', '2026-01-05', True)])
def test_dates(text, order, day, sure):
    f, notes = read_fields(words('Invoice', text, ('Total', '10.00')), order=order)
    assert f.get('date') == day and (not any('two ways' in n for n in notes)) == sure


def test_an_ordinary_page_has_no_fields():
    assert read_fields(words('Шановний пане директоре!', 'Просимо розглянути пропозицію до 1 вересня 2026 року.',
                             'Площа становить 1 250 м2.')) == (None, [])
    assert read_fields([]) == (None, [])
    assert read_fields(words('Louden Horse', 'The invoice was lost', 'and nobody paid $5')) == (None, [])


def test_amounts_labels_iban():
    assert [a[0] for a in _amounts('20. 00 1 234,56 1.487,50 45,500 12/05/2026 5% -0.02')] == [20.0, 1234.56, 1487.5, 45500.0, -0.02]
    assert [_label(x) for x in ('T0TAL', 'Sub-Total', 'Total Qty', 'TotalGST', 'Разом без ПДВ', 'До сплати', 'Молоко')] == [
        'total', 'subtotal', 'skip', 'tax', 'subtotal', 'grand', None]
    assert _iban_ok('DE89370400440532013000') and not _iban_ok('DE89370400440532013001') and not _iban_ok('DE8937040044053201300')


def test_second_reading_only_when_needed():
    asked = []
    def readings(first):
        yield first
        asked.append(1)
        yield words(*UA)
    f, _ = best_fields(readings(words(*UA)))
    assert f['totalConfirmed'] and not asked
    f, _ = best_fields(readings(words('ТОВ "ПРИКЛАД МАРКЕТ"', 'СУМА', 'ЧЕК № 1845021')))
    assert f['total'] == 87.4 and asked
    f, _ = best_fields(iter([words('Рахунок', ('Сума', '10,00'))]))
    assert f['total'] == 10.0 and not f['totalConfirmed']


def test_payment_codes():
    nbu = '\n'.join(['BCD', '002', '2', 'UCT', '', 'ТОВ "Приклад"', 'UA213223130000026007233566001', 'UAH1250.50', '12345678', '', '', 'Оплата'])
    url = 'https://bank.gov.ua/qr/' + base64.urlsafe_b64encode(nbu.encode()).decode().rstrip('=')
    for text in (nbu, url):
        assert fields_of_code(text) == {'seller': 'ТОВ "Приклад"', 'iban': 'UA213223130000026007233566001', 'total': 1250.5,
                                        'currency': 'UAH', 'sellerTaxId': '12345678'}
    assert fields_of_code('BCD\n002\n1\nSCT\n\nMuster GmbH\nDE89370400440532013000\nEUR12.3')['total'] == 12.3
    assert fields_of_code('t=20261221T0905&s=205.50&fn=99&i=125&fp=35&n=1')['time'] == '09:05'
    assert fields_of_code('SPD*1.0*ACC:CZ6508000000192000145399*AM:450.00*CC:CZK*X-VS:1234')['number'] == '1234'
    for junk in ('', 'https://example.com/?sm=5', 'https://bank.gov.ua/qr/%%%', 'BCD\n002', 'hello', 't=1&s=2'):
        assert fields_of_code(junk) == {}


def _code(text, kind, scale=4):
    return Image.fromarray(np.array(zxingcpp.create_barcode(text, getattr(zxingcpp.BarcodeFormat, kind)).to_image(scale=scale)))


def test_codes_on_a_page():
    page = Image.new('RGB', (1600, 2200), 'white')
    page.paste(_code('https://ladomsoft.com.ua/', 'QRCode'), (200, 1500))
    page.paste(_code('4820000000017', 'EAN13'), (300, 300))
    for turn in (0, 90, 180):
        found = read_codes(page.rotate(turn, expand=True))
        assert {(c['type'], c['text']) for c in found} == {('QR Code', 'https://ladomsoft.com.ua/'), ('EAN-13', '4820000000017')}
    x, y, w, h = read_codes(page)[0]['bbox']
    assert 300 <= x < 400 and 300 <= y < 320 and w > 300 and h > 100
    for mode in ('L', '1', 'RGBA', 'P', 'CMYK'):
        assert len(read_codes(page.convert(mode))) == 2, mode
    assert read_codes(Image.new('RGB', (300, 300), 'white')) == []


def test_a_failure_of_the_library_is_no_failure_of_the_page(monkeypatch):
    from src import barcodes
    def fail(*a, **k):
        raise ValueError('Codeword length exceeds field maximum')
    monkeypatch.setattr(barcodes.zxingcpp, 'read_barcodes', fail)
    assert read_codes(Image.new('L', (400, 400), 255)) == []


def test_tilt_and_upc():
    for kind, text, angles in (('QRCode', 'https://ladomsoft.com.ua/', (8, 33, 57, 100)), ('Code128', 'INV-2026-001', (0, 8, 90, 180)),
                               ('EAN13', '4820000000017', (0, 8, 90, 180)), ('Code39', 'ABC-12345', (0, 8, 90, 180))):
        page = Image.new('L', (1400, 1400), 255)
        page.paste(_code(text, kind), (350, 560))
        for angle in angles:
            found = read_codes(page.rotate(angle, expand=True, fillcolor=255, resample=Image.BICUBIC))
            assert [c['text'] for c in found] == [text], (kind, angle)
    page = Image.new('L', (900, 700), 255)
    page.paste(_code('036000291452', 'UPCA'), (100, 100))
    assert [(c['type'], c['text']) for c in read_codes(page)] == [('UPC-A', '036000291452')]


def test_a_line_of_print_is_not_a_barcode(monkeypatch):
    class P:
        def __init__(self, x, y):
            self.x, self.y = x, y

    class Pos:
        top_left, top_right, bottom_right, bottom_left = P(834, 2433), P(1638, 2433), P(1640, 2434), P(834, 2434)

    class Code:
        format, text, position = 'EAN-13', '9987981782877', Pos
    from src import barcodes
    monkeypatch.setattr(barcodes.zxingcpp, 'read_barcodes', lambda *a, **k: [Code])
    assert read_codes(Image.new('L', (3000, 3000), 255)) == []


def test_shop_name_in_two_lines():
    rest = ('Date: 12/28/2026', ('Total', '10.00'))
    for first, second, name in (('WESTERN EASTERN', 'STATIONERY SDN. BHD', 'WESTERN EASTERN STATIONERY SDN. BHD'),
                                ('HOME HARDWARE &', 'ELECTRICAL', 'HOME HARDWARE & ELECTRICAL'),
                                ('jane doe', 'SHOP SDN BHD', 'SHOP SDN BHD')):       # a note by hand above the name
        assert read_fields(words(first, second, *rest))[0]['seller'] == name


def test_two_sums_in_one_line_and_rounding():
    f, _ = read_fields(words('SHOP', 'Item 5 Total with GST 81.00', 'Total Saving 0.00 Total 81.00', ('Cash', '100.00'), ('Change', '19.00')))
    assert f['total'] == 81.0 and f['totalConfirmed']
    f, _ = read_fields(words('SHOP', ('Total excluding GST', '20.40'), ('GST', '3.39'), ('Total inclusive of GST', '23.79'),
                             ('Rounding Adj', '0.01'), ('', '23.80')))
    assert f['total'] == 23.8


def test_totals_of_tax_rates_are_parts():
    f, _ = read_fields(words('MARKET', ('Total 0% supplies:', '10.65'), ('Total 6% supplies (Inc. GST):', '3.82'),
                             ('Total 0% supplies:', '10.65'), ('Total Payable:', '14.47')))
    assert f['total'] == 14.47


def test_paid_sum_wins_over_a_cent():
    f, _ = read_fields(words('SHOP', ('Total', '3.99'), ('CASH', '10.00'), ('CHANGE', '6.00')))
    assert f['total'] == 4.0 and f['totalConfirmed']
    f, _ = read_fields(words('SHOP', ('Total', '9.40'), ('Total', '9.40')))
    assert not f['totalConfirmed']          # the same line twice proves nothing


@pytest.mark.parametrize('line,back', [
    ('*** REFUND ***', True), ('ВИДАТКОВИЙ ЧЕК (ПОВЕРНЕННЯ)', True), ('ВОЗВРАТ ПРИХОДА', True), ('NO CASH REFUND', False),
    ('STRICILY NG CASH REFUND,', False), ('refund. Thank you.', False), ('Goods sold are not refundable', False),
    ('Refund within 7 days with receipt', False), ('Повернення товару протягом 14 днів', False)])
def test_refund_is_negative(line, back):
    f, _ = read_fields(words('SHOP LTD', line, ('Total', '215.00'), ('CASH', '215.00')))
    assert f['total'] == (-215.0 if back else 215.0) and (f.get('documentType') == 'refund') == back


def test_qr_code_and_print_differ_a_little():
    qr = lambda s: [{'text': f'https://cabinet.tax.gov.ua/cashregs/check?fn=9&id=7&sm={s}&time=1435&date=20261228'}]      # noqa: E731
    f, notes = read_fields(words('ТОВ "Приклад"', ('СУМА', '215,00'), ('КАРТКА', '215,00')), qr('215.10'))
    assert f['total'] == 215.0 and not f['totalConfirmed'] and '215.10' in notes[0]
    f, notes = read_fields(words('ТОВ "Приклад"', ('СУМА', '215,09')), qr('215.10'))      # one digit misread
    assert not f['totalConfirmed'] and notes
    f, notes = read_fields(words('ТОВ "Приклад"', ('СУМА', '214,97'), ('ЗАОКРУГЛЕННЯ', '0,03'), ('ДО СПЛАТИ', '215,00'),
                                 ('ГОТІВКА', '215,00')), qr('214.97'))
    assert f['total'] == 215.0 and f['totalConfirmed'] and not notes
    f, notes = read_fields(words('ТОВ "Приклад"', ('СУМА', '215,00'), ('КАРТКА', '215,00')), qr('215.00') + qr('88.40'))
    assert not f['totalConfirmed'] and 'different sums (88.40, 215.00)' in notes[0]


def test_seller_is_no_scrap():
    f, _ = read_fields(words('Рахунок № 551 від 18.12.2026', 'Платник: ТОВ "Зелений Дім", ЄДРПОУ 39990011',
                             'Одержувач: ФОП Зразок Іван Петрович, РНОКПП 3012345678', ('До сплати', '7 400,00')))
    assert f['seller'] == 'ФОП Зразок Іван Петрович' and f['sellerTaxId'] == '3012345678'
    f, _ = read_fields(words('Invoice', 'Change 0', 'Oak table 240', ('Total', '10.00')))
    assert 'seller' not in f


def test_credit_notes():
    f, notes = read_fields(words('CREDIT NOTE', 'Example Joinery Ltd', 'Credit note no: CN-0042', 'Date: 9 December 2026',
                                 'Refers to invoice INV-2291', ('Oak table, returned', '1,000.00'), ('Net', '1,000.00'), ('VAT 20%', '200.00'),
                                 ('Total credit', '1,200.00')))
    assert (f['documentType'], f['number'], f['seller'], f['subtotal'], f['tax'], f['total'], f['totalConfirmed'], notes) == (
        'refund', 'CN-0042', 'Example Joinery Ltd', -1000.0, -200.0, -1200.0, True, [])
    f, _ = read_fields(words('STORNORECHNUNG Nr. S-2026-09', 'Muster Werkzeug GmbH, USt-IdNr. DE123456789', 'Datum: 02.12.2026',
                             'zu Rechnung 2026-0417', ('Nettobetrag', '-1.037,45'), ('MwSt. 19 %', '-197,12'), ('Gesamtbetrag', '-1.234,57 EUR')))
    assert (f['documentType'], f['number'], f['total'], f['totalConfirmed']) == ('refund', 'S-2026-09', -1234.57, True)
    f, _ = read_fields(words('Invoice no: INV-7', 'Example Ltd', 'Paid by credit note', ('Total', '50.00')))
    assert f['documentType'] == 'invoice' and f['total'] == 50.0


def test_paid_with_a_credit_note():
    f, _ = read_fields(words('SHOP LTD', ('Sub total', '263.02'), ('GST 6%', '15.78'), ('Total', '278.80'), 'CREDIT NOTE', ('Change', '0.00')))
    assert f['total'] == 278.8 and f.get('documentType') != 'refund'


def test_goods_with_a_price_are_no_seller():
    f, _ = read_fields(words('2 (MD] SOFT STEAMED CHOCOCA 20,000', ('Total', '20,000'), ('Cash', '20,000')))
    assert 'seller' not in f and f['total'] == 20000


def test_title_of_a_credit_memo_is_no_seller():
    for title in ('CREDIT MEMO', 'CREDIT NOTE', 'GUTSCHRIFT', '*** REFUND ***'):
        f, _ = read_fields(words(title, 'Sample Paper Co', 'No. CM-118', ('Total', '-40.00')))
        assert f['seller'] == 'Sample Paper Co' and f['documentType'] == 'refund', title


def test_sum_of_a_ukrainian_receipt_by_its_tax():
    """'СУМА' in tall letters is often not read: the payment and the tax that is inside it say the same."""
    bad = words('POU day Р', ('ба', '644,66 ГРН'), ('Mab а 28, д9х', '107, 44'), ('БЕЗГОТІВКОВА', '644,66 ГРН'), 'ФІСКАЛЬНИЙ ЧЕК')
    f, notes = read_fields(bad)
    assert f['total'] == 644.66 and f['totalConfirmed'] and 'seller' not in f and not notes


def test_qr_code_when_the_print_is_bad():
    qr = [{'text': 'https://cabinet.tax.gov.ua/cashregs/check?fn=4001011943&id=9czrl&sm=91.85&time=1655&date=20261210'}]
    f, notes = read_fields(words('ТОВ "ПРИКЛАД"', ('БЕЗГОТІВКОВА', '91.85 ГРН'), ('СУМА', '91.05 ГРН')), qr)      # one digit misread
    assert f['total'] == 91.85 and f['totalConfirmed'] and not notes and f['cashRegister'] == '4001011943'
    f, notes = read_fields(words('фіскальний чек', 'ФН 4001011943'), qr)            # the cash register is the same
    assert f['total'] == 91.85 and f['totalConfirmed']
    f, notes = read_fields(words('фіскальний чек', 'ФН 4009999999'), qr)            # nothing says it is this receipt
    assert f['total'] == 91.85 and not f['totalConfirmed'] and 'taken from the QR code' in notes[0]


def test_a_contract_with_vat_is_no_receipt():
    assert read_fields(words('ДОГОВІР № 12 від 03.12.2026', 'ТОВ "Приклад" і ФОП Приклад О. І.', 'Загальна сума договору становить 48 000,00 грн,',
                             'у тому числі ПДВ 8 000,00 грн.')) == (None, [])


def test_has_sums():
    assert has_sums(words(*UA)) and has_sums(words(('Total', '10.00'))) and has_sums(words(('Coffee', '3.50'), ('Tea', '2.10')))
    assert not has_sums(words('It was a bright cold day in April', 'and the clocks were striking thirteen')) and not has_sums([])
