"""Pages without text, badly read pages, photos of paper: what the result says about them. Negative control: no text is
found where there is none, and no word is counted twice."""
import re

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.ocr import judge, ocr
from src.paper import back, find_paper, flatten
from src.searchable import SearchablePdf

FONT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 34)
TEXT = ['Quarterly supply report', 'Warehouse number seven', 'Pallets received 1240', 'Checked by the manager', 'Total amount 45500']


def sheet(size=(1240, 1000), lines=TEXT):
    img = Image.new('RGB', size, 'white')
    draw = ImageDraw.Draw(img)
    for n, line in enumerate(lines):
        draw.text((90, 110 + n * 90), line, 'black', FONT)
    return img


def on_table(img, blur=0.0):
    """The sheet on a dark grainy table, seen from an angle."""
    rng = np.random.default_rng(3)
    w, h = img.size
    big = (int(w * 1.7), int(h * 1.7))
    table = Image.fromarray(np.clip(rng.normal(60, 22, (big[1], big[0], 3)), 0, 255).astype('uint8'))
    back_ = [0.96, 0.05, -w * .33, -0.03, 0.97, -h * .28, 0.00002, 0.00003]
    mask = Image.new('L', img.size, 255).transform(big, Image.PERSPECTIVE, back_)
    table.paste(img.transform(big, Image.PERSPECTIVE, back_), mask=mask)
    return table.filter(ImageFilter.GaussianBlur(blur)) if blur else table


def words(text):
    return re.findall(r'\w+', text.lower())


def test_known_text_and_nothing_else():
    res = ocr(sheet(), 'eng')
    assert words(res['text']) == words(' '.join(TEXT)) and judge(sheet(), res) == 'ok' and 'warnings' not in res
    assert not {'invoice', 'refund', 'kyiv', 'discount'} & set(words(res['text']))


@pytest.mark.parametrize('kind', ['white', 'grey', 'grain'])
def test_blank_sheet(kind):
    page = np.full((1600, 1200, 3), 255 if kind == 'white' else 226, float)
    if kind == 'grain':
        page += np.random.default_rng(1).normal(0, 6, page.shape)
    img = Image.fromarray(np.clip(page, 0, 255).astype('uint8'))
    res = ocr(img, 'eng')
    assert res['text'] == '' and res['meanConfidence'] is None and judge(img, res) == 'blank' and 'warnings' not in res


@pytest.mark.parametrize('kind', ['noise', 'leaves'])
def test_pictures_without_text_give_no_words(kind):
    rng = np.random.default_rng(2)
    if kind == 'noise':
        img = Image.fromarray(rng.integers(0, 255, (900, 1200, 3), 'uint8'))
    else:
        img = Image.new('RGB', (1200, 900), (40, 80, 40))
        draw = ImageDraw.Draw(img)
        for _ in range(300):
            x, y, r = rng.integers(0, 1200), rng.integers(0, 900), rng.integers(20, 90)
            draw.ellipse((x, y, x + r, y + r // 2), tuple(int(v) for v in rng.integers(30, 200, 3)))
        img = img.filter(ImageFilter.GaussianBlur(3))
    res = ocr(img, 'eng')
    status = judge(img, res)
    assert not re.search(r'[^\W\d_]{4,}', res['text']) and (status == 'blank' or len(res['warnings']) == 1)


def test_low_confidence_is_named():
    res = {'text': 'x1 y2', 'meanConfidence': 48.2}
    assert judge(sheet(), res) == 'low_confidence' and '48.2 of 100' in res['warnings'][0]
    res = {'text': 'fine', 'meanConfidence': 60.0}
    assert judge(sheet(), res) == 'ok' and 'warnings' not in res
    for res in ({'text': 'a\tb', 'meanConfidence': None}, {'text': 'a\tb', 'meanConfidence': 95.0, '_tables': 41.2}):
        assert judge(sheet(), res) == 'low_confidence' and len(res['warnings']) == 1 and '_tables' not in res
    assert judge(sheet(), {'text': 'a\tb', 'meanConfidence': 95.0, '_tables': 71.0}, 80) == 'ok'


def grid(rows):
    img = Image.new('RGB', (1300, 90 * len(rows) + 120), 'white')
    draw = ImageDraw.Draw(img)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            draw.rectangle((50 + c * 400, 60 + r * 90, 450 + c * 400, 150 + r * 90), outline='black', width=3)
            draw.text((75 + c * 400, 85 + r * 90), cell, 'black', FONT)
    return img


def test_a_page_of_tables_only_has_a_confidence():
    rows = [['Article', 'Name', 'Price']] + [[f'KX{100 + i}', f'Part {i}', f'{i * 3}.50'] for i in range(1, 9)]
    img = grid(rows)
    res = ocr(img, 'eng')
    assert res['tables'] and res['meanConfidence'] > 70 and judge(img, res) == 'ok'
    side = img.rotate(90, expand=True)
    res = ocr(side, 'eng')
    assert judge(side, res) != 'ok' and '_tables' not in res


def test_paper_on_a_table():
    photo = on_table(sheet(), 1.2)
    corners = find_paper(photo)
    assert corners is not None
    flat, matrix = flatten(photo, corners)
    data = {'text': ['a'], 'conf': [90], 'left': [0], 'top': [0], 'width': [flat.width], 'height': [flat.height]}
    place = back(data, matrix)
    assert abs(place['left'][0] - corners[:, 0].min()) < 3 and abs(place['top'][0] - corners[:, 1].min()) < 3
    res = ocr(photo, 'eng', words=True)
    assert set(words(' '.join(TEXT))) <= set(words(res['text']))
    for w in res['words']:
        x, y, ww, hh = w['bbox']
        assert 0 <= x and 0 <= y and x + ww <= photo.width and y + hh <= photo.height


def test_searchable_layer_does_not_double_words(tmp_path):
    img = sheet()
    path = tmp_path / 'a.png'
    img.save(path)
    pdf = SearchablePdf(str(path), 'image', 'a')
    res = ocr(img, 'eng', layer=True)
    pdf.add(1, img, 0, res['_layer'], 0)
    text = pdfium.PdfDocument(pdf.save())[0].get_textpage().get_text_bounded()
    assert sorted(words(text)) == sorted(words(' '.join(TEXT)))


def test_a_photo_that_reads_badly_is_still_straightened(monkeypatch):
    """Too blurred lines end the work on a scan, never on a photo: there the sheet is cut out first."""
    from src import ocr as module
    monkeypatch.setattr(module, 'hopeless', lambda *a: True)
    res = ocr(on_table(sheet(), 1.2), 'eng')
    assert set(words(' '.join(TEXT))) <= set(words(res['text']))
