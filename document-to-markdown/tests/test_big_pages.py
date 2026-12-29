"""Pages that Tesseract cannot take in one picture: tables of hundreds of cells and very long screenshots."""
import re

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.codes import CodeCheck
from src.convert import ConversionError, _ocr_image, convert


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
