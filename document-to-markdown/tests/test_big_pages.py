"""Pages that Tesseract cannot take in one picture: tables of hundreds of cells and very long screenshots."""
import re

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.codes import CodeCheck
from src.convert import ConversionError, _ocr_image, convert, extract_tables


def read(img):
    check = CodeCheck('auto')
    return _ocr_image(img, 'eng', check), check.warnings()

FONT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 20)


def number(i, j):
    return str((i * 37 + j * 911) % 9000 + 1000)


def table(rows, cols=12):
    img, step = Image.new('RGB', (1700, 2400), 'white'), 2200 // rows
    d = ImageDraw.Draw(img)
    for i in range(rows + 1):
        d.line((60, 60 + i * step, 60 + cols * 130, 60 + i * step), fill=0, width=2)
    for j in range(cols + 1):
        d.line((60 + j * 130, 60, 60 + j * 130, 60 + rows * step), fill=0, width=2)
    for i in range(rows):
        for j in range(cols):
            d.text((72 + j * 130, 60 + i * step + (step - 24) // 2), number(i, j), fill=0, font=FONT)
    return img


@pytest.mark.parametrize('rows', [40, 60])
def test_a_big_table_is_read_whole(rows):
    text, _ = read(table(rows))
    assert sum(number(i, j) in text for i in range(rows) for j in range(12)) >= 0.99 * rows * 12


def test_a_table_that_cannot_be_read_does_not_take_the_page_with_it(monkeypatch):
    def broken(*a, **k):
        raise ConversionError('OCR failed: Image too large')
    monkeypatch.setattr('src.convert._read_sheet', broken)
    text, warnings = read(table(20, 6))
    assert sum(number(i, j) in text for i in range(20) for j in range(6)) >= 60
    assert any('could not be read cell by cell' in w for w in warnings)


def test_a_very_long_screenshot_is_read():
    img = Image.new('L', (700, 36000), 255)
    d = ImageDraw.Draw(img)
    for i in range(120):
        d.text((40, 100 + i * 298), f'Line {1000 + i} of a long screenshot', fill=0, font=ImageFont.truetype(FONT.path, 32))
    text, _ = read(img)
    assert len(set(re.findall(r'Line (1\d\d\d) of', text))) >= 114


def test_a_big_table_read_well_is_trusted():
    seen = {}
    _ocr_image(table(40), 'eng', CodeCheck('auto'), seen=seen)
    assert seen['confidence'] >= 85


def test_a_blurred_table_is_not_trusted(tmp_path):
    img = table(40).filter(ImageFilter.GaussianBlur(2))
    img.save(tmp_path / 'a.png')
    res = convert(str(tmp_path / 'a.png'), '.png', ocr_languages='eng')
    assert res.shaky and any('check these table cells' in w for w in res.warnings)
    table(20).save(tmp_path / 'b.png')
    assert not convert(str(tmp_path / 'b.png'), '.png', ocr_languages='eng').shaky


def test_numbers_unlike_their_column_are_named():
    column = [str(1000 + i * 7) for i in range(12)]
    check = CodeCheck()
    check.odd_numbers([[v, 'x'] for v in column], lambda r, c: True)
    assert check.numbers == []
    column[3], column[5], column[7] = '555', '', 'M14'
    check.odd_numbers([['Sum', 'x']] + [[v, 'x'] for v in column], lambda r, c: True)
    assert check.numbers == ['Sum 555', 'Sum row 7 not read', 'Sum M14']
    prices = [['Sum']] + [[v] for v in '95 1200 340 15.50 8 770 64 1250 33 410 7'.split()]
    check = CodeCheck()
    check.odd_numbers(prices, lambda r, c: True)
    assert check.numbers == []


@pytest.mark.parametrize('dash', ['-', '\u2013', '\u2014'])
def test_a_dash_in_a_cell_is_kept(dash):
    img, step = Image.new('RGB', (1500, 1500), 'white'), 55
    d, xs = ImageDraw.Draw(img), [80, 480, 730, 980, 1230]
    want = [['Item', 'Quantity', 'Price', 'Total']] + [
        [f'Bolt type {i}', str(i * 3 + 2), dash if i % 3 == 0 else f'{i * 7}.50', '' if i % 4 == 0 else f'{i * 21}.40'] for i in range(1, 24)]
    for i in range(25):
        d.line((xs[0], 100 + i * step, xs[-1], 100 + i * step), fill=0, width=2)
    for x in xs:
        d.line((x, 100, x, 100 + 24 * step), fill=0, width=2)
    for i, row in enumerate(want):
        for j, v in enumerate(row):
            d.text((xs[j] + 12, 100 + i * step + 12), v, fill=20, font=ImageFont.truetype(FONT.path, 24))
    check = CodeCheck('auto')
    got = extract_tables(_ocr_image(img, 'eng', check))[0]
    assert [[c.replace('-', dash) for c in row] for row in got] == want


def test_a_hopeless_table_is_read_once_and_marked(monkeypatch):
    calls = []
    import src.convert as tables

    def poor(cells, langs, confs=None):
        calls.append(len(cells))
        if confs is not None:
            confs += [20.0] * len(cells)
        return [('ae', True)] * len(cells)
    monkeypatch.setattr(tables, '_read_sheet', poor)
    check = CodeCheck()
    crops = [[Image.new('L', (100, 40), 255)] * 10 for _ in range(12)]
    tables._read_table(crops, 'eng', check)
    assert len(calls) == 1 and check.shaky


def test_a_point_among_commas_is_named():
    check = CodeCheck()
    check.odd_numbers([['Price']] + [[f'{i * 13},50'] for i in range(1, 12)] + [['295.10']], lambda r, c: True)
    assert check.numbers == ['Price 295.10']


@pytest.mark.parametrize('word', ['тасьма', 'склад', 'нитка', 'шт', 'од.', 'screw'])
def test_a_capital_of_the_same_shape_is_told_by_its_height(word):
    from src.convert import _capital
    for size in (28, 40):
        font = ImageFont.truetype(FONT.path, size)
        for real in (word, word[0].upper() + word[1:]):
            cell = Image.new('L', (400, 2 * size + 10), 250)
            ImageDraw.Draw(cell).text((12, size // 2), real, fill=30, font=font)
            assert _capital(cell, word) in (real, word)     # without other signs a capital may stay unnoticed
            assert _capital(cell, word, True) in ((real,) if word != 'од.' else (real, word))
