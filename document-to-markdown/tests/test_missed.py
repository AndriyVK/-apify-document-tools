"""Lines the first reading left out: read separately and put in their place, or named. Pictures and rules are not lines."""
import re

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from src.missed import _leaders, doubtful, find_missed
from src.convert import convert
from src.report import Report

FONT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 33)


def sheet(ink=0, blur=0.0, clear=12):
    """A clear paragraph and 20 pale or blurred lines below it, on grainy paper."""
    page = np.full((2339, 1654), 246.0)

    def lay(draw_on, depth, soft=0.0):
        mask = Image.new('L', (1654, 2339), 0)
        draw_on(ImageDraw.Draw(mask))
        return np.asarray(mask.filter(ImageFilter.GaussianBlur(soft)) if soft else mask, float) / 255 * depth
    page -= lay(lambda d: [d.text((160, 320 + i * 50), f'Clear paragraph line {i} about the goods', 255, FONT) for i in range(clear)], 200)
    if ink:
        page -= lay(lambda d: [d.text((160, 1200 + i * 48), f'Stock record {1000 + i} box weight', 255, FONT) for i in range(20)], ink, blur)
    return Image.fromarray(np.clip(page + np.random.default_rng(8).normal(0, 4, page.shape), 0, 255).astype('uint8'))


def pages(tmp_path, *images):
    path = tmp_path / 'scan.pdf'
    images[0].save(path, save_all=True, append_images=images[1:], resolution=200)
    return convert(str(path), '.pdf', ocr_languages='eng')


def test_faded_lines_are_read_and_blurred_are_named(tmp_path):
    res = pages(tmp_path, sheet(25), sheet(120, 7))
    assert res.markdown.count('Clear paragraph') == 24 and res.markdown.count('Stock record') == 20
    assert res.lost == {2: 1} and res.pages[0]['confidence'] > 85


@pytest.mark.parametrize('kind', ['empty', 'rules', 'frame', 'photo', 'leaves'])
def test_no_lines_where_there_is_no_text(kind):
    img = sheet(clear=0).convert('RGB')
    d, rng = ImageDraw.Draw(img), np.random.default_rng(5)
    if kind == 'rules':
        for y in range(300, 2000, 60):
            d.line((150, y, 1500, y), (90, 90, 90), 3)
    elif kind == 'frame':
        for k in range(6):
            d.rectangle((150 + k * 60, 300 + k * 60, 1500 - k * 60, 2000 - k * 60), outline=(60, 60, 60), width=4)
    elif kind == 'photo':
        y, x = np.mgrid[0:1000, 0:1200]
        img.paste(Image.fromarray(np.stack([(120 + 80 * np.sin(x / 90 + y / 140) + rng.normal(0, 12, x.shape)).clip(0, 255)] * 3, 2)
                                  .astype('uint8')), (200, 500))
    elif kind == 'leaves':
        for _ in range(250):
            a, b, r = int(rng.integers(150, 1400)), int(rng.integers(300, 1900)), int(rng.integers(20, 120))
            d.ellipse((a, b, a + r, b + r // 2), fill=tuple(int(v) for v in rng.integers(40, 200, 3)))
    assert [a for a in find_missed(img.convert('L'), []) if len(a.strips) >= 2] == []       # one strip is read, but never named


def behind(depth, soft):
    """The other side of thin paper: text in a mirror below the clear paragraph."""
    mask = Image.new('L', (1654, 2339), 0)
    d = ImageDraw.Draw(mask)
    for i in range(20):
        d.text((160, 1200 + i * 48), f'Delivery of metal goods number {i * 37} to the store', 255, FONT)
    mask = ImageOps.mirror(mask).filter(ImageFilter.GaussianBlur(soft))
    return Image.fromarray(np.clip(np.asarray(sheet(), float) - np.asarray(mask, float) / 255 * depth, 0, 255).astype('uint8'))


def form(kind):
    img = sheet()
    d = ImageDraw.Draw(img)
    for i in range(6):
        y = 1200 + i * 80
        if kind == 'dots':
            d.text((160, y), '.' * 110, 60, FONT)
        elif kind == 'stars':
            d.text((160, y), '* ' * 24, 90, FONT)
        elif kind == 'boxes':
            for j in range(18):
                d.rectangle((160 + j * 60, y, 205 + j * 60, y + 50), outline=110, width=2)
        elif kind == 'dashes':
            for j in range(20):
                d.line((200 + j * 60, y, 235 + j * 60, y), 150, 5)
    return img


@pytest.mark.parametrize('kind', ['dots', 'stars', 'boxes', 'dashes', (12, 1.5), (18, 2), (28, 1.5), (28, 3)])
def test_the_other_side_and_forms_are_not_lost_text(monkeypatch, tmp_path, kind):
    img = form(kind) if isinstance(kind, str) else behind(*kind)
    res = pages(tmp_path, img)
    text, lost = res.markdown, res.lost
    monkeypatch.setattr('src.convert.read_missed', lambda *a: [])
    assert text == pages(tmp_path, img).markdown and text.count('Clear paragraph') == 12 and not lost      # nothing added, nothing named


def faded(draw_on, soft=0.0, dark=30):
    mask = Image.new('L', (1654, 2339), 0)
    draw_on(ImageDraw.Draw(mask))
    mask = mask.filter(ImageFilter.GaussianBlur(soft)) if soft else mask
    return Image.fromarray(np.clip(np.asarray(sheet(), float) - np.asarray(mask, float) / 255 * dark, 0, 255).astype('uint8'))


def test_justified_text_and_numbers_are_read(tmp_path):
    names = 'stock record paper river metal goods store delivery letter window'.split()

    def block(d):
        for i in range(16):
            row = [names[(i * 3 + j) % 10] for j in range(4 + i % 3)]
            space = (1290 - sum(d.textlength(w, FONT) for w in row)) / (len(row) - 1)
            x = 160
            for w in row:
                d.text((x, 1200 + i * 52), w, 255, FONT)
                x += d.textlength(w, FONT) + space
    img = faded(block)
    res = pages(tmp_path, img)
    text, lost = res.markdown, res.lost
    assert sum(text.count(w) for w in names) >= 82 and not lost       # of 80 and 12 in the clear paragraph

    def numbers(d):
        for i in range(16):
            d.text((1100, 1200 + i * 52), f'{137 * i + 45}.{i * 7 % 100:02d}', 255, FONT, anchor='ra')
            d.text((1450, 1200 + i * 52), f'{2891 * i + 310}.{i * 3 % 100:02d}', 255, FONT, anchor='ra')
    img = faded(numbers)
    res = pages(tmp_path, img)
    text, lost = res.markdown, res.lost
    assert sum(f'{137 * i + 45}.{i * 7 % 100:02d}' in text for i in range(16)) >= 14 or lost
    img = faded(numbers, 3)
    res = pages(tmp_path, img)
    text, lost = res.markdown, res.lost
    assert lost

@pytest.mark.parametrize('columns, dark, soft', [(True, 12, 0), (True, 18, 1), (True, 25, 1.5), (False, 12, 0), (False, 25, 1.5), (False, 30, 2)])
def test_a_wrong_pale_number_is_named(tmp_path, columns, dark, soft):
    pairs = [(f'{137 * i + 45}.{i * 7 % 100:02d}', f'{2891 * i + 310}.{i * 3 % 100:02d}') if columns
             else (str(1000 + i * 37), f'{5 + i * 3}.{i * 11 % 100:02d}') for i in range(18)]

    def draw_on(d):
        for i, (a, b) in enumerate(pairs):
            y = 1100 + i * 52
            if columns:
                d.text((1100, y), a, 255, FONT, anchor='ra')
                d.text((1450, y), b, 255, FONT, anchor='ra')
            else:
                d.text((160, y), f'Stock record {a} box {b}', 255, FONT)
    res = pages(tmp_path, faded(draw_on, soft, dark))
    right = {n for pair in pairs for n in pair}
    text = '\n'.join(ln for ln in res.markdown.split('\n') if 'Clear' not in ln)
    wrong = {n for n in re.findall(r'(?<![\d.])\d[\d.,]*\d', text) if n not in right}
    named = ' '.join(res.doubts.get(1, []))
    assert not [n for n in wrong if n not in named] or res.lost


def test_numbers_unlike_their_column_are_doubtful():
    column = [('456.21', 95.0, 100, 200), ('593.28', 96.0, 100, 200), ('730.35', 95.0, 100, 200), ('867.42', 95.0, 100, 200)] * 3
    assert doubtful(column) == []
    assert doubtful([*column, ('40784,42', 95.0, 80, 200), ('11.41.56', 94.0, 80, 200), ('86742', 95.0, 90, 200)]) == ['40784,42', '11.41.56', '86742']
    assert doubtful([*column, ('1,456.21', 95.0, 80, 200), ('2024', 95.0, 400, 470), ('($45.10)', 84.0, 100, 200)]) == ['45.10']
    assert doubtful([('L111', 91.0, 0, 50), ('word', 20.0, 0, 50), ('PX50', 95.0, 0, 50)]) == ['L111']


def test_doubtful_numbers_are_in_the_report():
    report = Report({})
    report.check_numbers('u', 2, ['40784,42', '40784,42'])
    res = report.result()
    assert not res['passed'] and res['problems'][0]['status'] == 'check_numbers' and res['problems'][0]['numbers'] == ['40784,42']


def contents(dots, dark=186, soft=0.0, title='Chapter'):
    """Titles, a row of dots, page numbers."""
    def draw_on(d):
        for i in range(20):
            y, words = 1100 + i * 52, f'{title} {i + 1} about the goods'
            d.text((160, y), words, 255, FONT)
            x = 190 + d.textlength(words, FONT)
            d.text((x, y), dots * int((1400 - x) / d.textlength(dots, FONT)), 255, FONT)
            d.text((1440, y), str(i * 7 + 3), 255, FONT)
    return faded(draw_on, soft, dark)


@pytest.mark.parametrize('dots, dark, soft, least', [('.', 18, 0, 18), ('.', 25, 0, 19), ('. ', 25, 0, 19), ('.', 25, 1.5, 10), ('.  ', 30, 0, 18)])
def test_rows_of_dots_are_never_read_as_words(tmp_path, dots, dark, soft, least):
    text = pages(tmp_path, contents(dots, dark, soft)).markdown
    lines = [ln for ln in text.split('\n') if ln.strip() and 'Clear' not in ln]
    allowed = {'chapter', 'hapter', 'about', 'the', 'goods'}
    assert not [w for ln in lines for w in re.findall(r'[^\W\d_]{4,}', ln.lower()) if w not in allowed]
    assert sum(bool(re.search(rf'{i + 1} about the goods\W+{i * 7 + 3}\b', text)) for i in range(20)) >= least


def test_a_form_with_dots_gives_only_its_words(tmp_path):
    names = ['Name', 'Address', 'Phone', 'Date of birth', 'Signature', 'Comment', 'City', 'Notes']

    def draw_on(d):
        for i, w in enumerate(names):
            d.text((160, 1000 + i * 70), f'{w} ' + '.' * 105, 255, FONT)
        for i in range(5):
            d.text((160, 1700 + i * 60), '.' * 125, 255, FONT)
    for dark in (25, 60):
        text = pages(tmp_path, faded(draw_on, 0, dark)).markdown
        words = {w for ln in text.split('\n') if 'Clear' not in ln for w in re.findall(r'[^\W\d_]{2,}', ln)}
        assert words <= set(' '.join(names).split()) and len(words) >= 7, words


@pytest.mark.parametrize('dots', ['.', '. '])
def test_nothing_is_added_beside_clear_rows_of_dots(monkeypatch, tmp_path, dots):
    img = contents(dots)
    text = pages(tmp_path, img).markdown
    monkeypatch.setattr('src.convert.read_missed', lambda *a: [])
    first = pages(tmp_path, img).markdown
    added = set(re.findall(r'[^\W\d_]{2,}', text)) - set(re.findall(r'[^\W\d_]{2,}', first))
    assert added <= {'Chapter', 'hapter', 'about', 'the', 'goods'}


def test_text_even_on_the_right_is_not_taken_for_dots():
    line = np.zeros(400)
    line[::16] = line[1::16] = line[2::16] = 60.0
    assert _leaders(line) == [(0, 50)]
    text = np.random.default_rng(1).normal(20, 8, 400)
    assert _leaders(text) == [] and _leaders(np.concatenate([text[:240], line]))[0][0] >= 20


def test_words_of_few_letters_are_words(tmp_path):
    words = ['Tennessee', 'Mississippi', 'possesses', 'assesses']
    text = pages(tmp_path, faded(lambda d: [d.text((160, 1100 + i * 52), f'Goods for {words[i % 4]} store', 255, FONT) for i in range(16)])).markdown
    assert all(text.count(w) == 4 for w in words)


@pytest.mark.parametrize('dots', ['. ', '\u00b7', '\u2026'])
def test_clear_contents_keep_every_title(tmp_path, dots):
    text = pages(tmp_path, contents(dots, 186)).markdown
    assert len(re.findall(r'Chapter \d+ about the goods', text)) >= 17
    assert not [w for w in re.findall(r'[^\W\d_]{4,}', text) if w not in ('Clear', 'paragraph', 'line', 'about', 'goods', 'Chapter')]


def test_a_price_list_with_dots_is_a_table(tmp_path):
    def draw_on(d):
        for i in range(20):
            y, name, price = 1100 + i * 52, f'Steel bolt type {i + 1}', f'{37 * i + 12}.{i * 7 % 90 + 10}'
            d.text((160, y), name, 255, FONT)
            x = 180 + d.textlength(name, FONT)
            d.text((x, y), '.' * int((1290 - x) / d.textlength('.', FONT)), 255, FONT)
            d.text((1450, y), price, 255, FONT, anchor='ra')
    md = pages(tmp_path, faded(draw_on, 0, 186)).markdown
    assert sum(f'| Steel bolt type {i + 1} | {37 * i + 12}.{i * 7 % 90 + 10} |' in md for i in range(20)) >= 17
    assert '..' not in md and md.count('| --- | --- |') == 1


def prices(values, right=False):
    def draw_on(d):
        for i, v in enumerate(values):
            y, name = 1100 + i * 58, f'Clamp type {i + 10}'
            d.text((160, y), name, 255, FONT)
            x, end = 180 + d.textlength(name, FONT), (800 if right else 1450) - d.textlength(v, FONT)
            d.text((x, y), '.' * int((end - 20 - x) / d.textlength('.', FONT)), 255, FONT)
            d.text((end, y), v, 255, FONT)
            if right:
                d.text((950, y), f'Page {i + 1} sheet {100 + i * 7}', 255, FONT)
    return faded(draw_on, 0, 210)


@pytest.mark.parametrize('values', [['.50', '.75', '1.25', '.99'], ['.5', '1', '2', '.75', '3'], ['12.50', '-'], ['$12.50', '8.10']])
def test_a_wrong_price_beside_dots_is_named(tmp_path, values):
    values = (values * 5)[:20]
    res = pages(tmp_path, prices(values))
    text, named = res.markdown, ' '.join(res.doubts.get(1, []))
    wrong = []
    for i, v in enumerate(values):
        got = re.search(rf'Clamp ?type ?{i + 10}(?!\d)[ |]*(\S*)', text)
        if v != '-' and (not got or got[1] != v):
            wrong.append((i + 10, v, got and got[1]))
    assert len(wrong) <= 5 and not [w for w in wrong if w[2] and w[2] not in named], (wrong, named)


def test_a_column_without_dots_keeps_its_numbers(tmp_path):
    res = pages(tmp_path, prices([f'{137 + i * 31}' for i in range(18)], right=True))
    text = res.markdown
    assert sum(bool(re.search(rf'\b{137 + i * 31}\b', text)) for i in range(18)) >= 17
    assert sum(bool(re.search(rf'\b{100 + i * 7}\b', text)) for i in range(18)) >= 16
