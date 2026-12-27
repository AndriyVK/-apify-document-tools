"""Ruled tables on scans: small tilt, thin rules, noise in numbers, lost rows. No Tesseract needed."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from src import convert as scan
from src.codes import CodeCheck

ROWS, COLS = 17, [110, 360, 820, 960, 1230, 1540]


def _page(angle, noise=0, width=2):
    img = Image.new('L', (1654, 1700), 255)
    draw = ImageDraw.Draw(img)
    for i in range(ROWS):
        draw.line((COLS[0], 230 + i * 64, COLS[-1], 230 + i * 64), fill=30, width=width)
        for x in COLS[:-1]:
            if i < ROWS - 1:
                for k in range(6):      # letters
                    draw.rectangle((x + 14 + k * 18, 250 + i * 64, x + 24 + k * 18, 272 + i * 64), fill=20)
    for x in COLS:
        draw.line((x, 230, x, 230 + (ROWS - 1) * 64), fill=30, width=width)
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    if noise:
        img = img.filter(ImageFilter.GaussianBlur(0.8))
        dots = np.random.default_rng(1).normal(0, noise, (img.height, img.width))
        img = Image.fromarray((np.asarray(img) + dots).clip(0, 255).astype('uint8'))
    return img


@pytest.mark.parametrize('noise', [0, 12])
@pytest.mark.parametrize('width', [1, 2, 4])
@pytest.mark.parametrize('angle', [0, 0.05, 0.1, 0.2, 0.3, 0.6, 1.0, 2.0])
def test_grid_on_a_tilted_scan(angle, width, noise):
    for a in {angle, -angle}:
        page = _page(a, noise, width)
        straight = scan._deskew(page)
        assert abs(straight.info.get('deskew_angle', 0) + a) < 0.1
        grids = scan._find_grids(straight)
        assert [(len(r), len(c)) for r, c in grids] == [(ROWS, len(COLS))], a


def test_straight_page_is_not_resampled():
    page = _page(0)
    assert scan._deskew(page) is page


def _numbers(monkeypatch, first, second, third):
    answers = [second, third]
    monkeypatch.setattr(scan, '_read_sheet', lambda cells, langs: [(t, False) for t in answers.pop(0)])
    table, check = [['Назва', 'Кількість']] + [['Пряжа', v] for v in first], CodeCheck()
    crops = [[Image.new('L', (40, 20), 255)] * 2 for _ in table]
    scan._check_numbers(table, crops, 'ukr+eng', check)
    return [r[1] for r in table[1:]], check.numbers


def test_numbers_read_twice(monkeypatch):
    assert _numbers(monkeypatch, ['12', '2 500', '30'], ['72', '2500', '30'], ['72']) == (
        ['72', '2 500', '30'], ['Кількість 72 or 12'])
    assert _numbers(monkeypatch, ['12', '25', '30'], ['72', '25', '30'], ['12']) == (
        ['12', '25', '30'], ['Кількість 12 or 72'])
    assert _numbers(monkeypatch, ['res', '25', '30'], ['77', '25', '30'], ['']) == (
        ['77', '25', '30'], ['Кількість 77'])
    assert _numbers(monkeypatch, ['12', '25', '30'], ['x', '25', '30'], ['7'])[0] == ['12', '25', '30']


def test_letters_in_a_column_of_numbers(monkeypatch):
    for answer, value in (('77', '77'), ('', 'yM')):
        monkeypatch.setattr(scan, '_tesseract', lambda *a, answer=answer: answer)
        for second in ('yM', 'УМ'):
            codes, notes = _numbers(monkeypatch, ['УМ', '25', '30', '41'], [second, '25', '30', '41'], [second])
            assert codes[0] in (value, 'УМ' if not answer else value) and notes == [f'Кількість {codes[0]}']
    assert _numbers(monkeypatch, ['договірна', '25', '30', '41'], ['AOroBipHa', '25', '30', '41'], ['']) == (
        ['договірна', '25', '30', '41'], [])


def test_unit_read_as_a_number(monkeypatch):
    assert _numbers(monkeypatch, ['шт', '17', 'м', 'кг'], ['м'], []) == (['шт', 'м', 'м', 'кг'], ['Кількість м or 17'])
    assert _numbers(monkeypatch, ['шт', '17', 'м', 'кг'], ['17'], [])[1] == ['Кількість 17']
    assert _numbers(monkeypatch, ['222,50', '3', '4'], ['222.50', '3', '4'], []) == (['222,50', '3', '4'], [])


def test_lost_rows():
    def words(lines):
        cells = [(x + 14, 250 + i * 64) for i in range(lines) for x in COLS[:-1]]
        return {'text': ['слово'] * len(cells), 'level': [5] * len(cells), 'left': [x for x, _ in cells],
                'top': [y for _, y in cells], 'width': [80] * len(cells), 'height': [22] * len(cells)}
    rows = [230 + i * 64 for i in range(ROWS)]
    assert not scan._rows_lost(words(16), rows, COLS)
    assert scan._rows_lost(words(16), rows[:5], COLS)


def test_cell_with_a_lone_letter_is_not_empty():
    cell = Image.new('L', (80, 60), 255)
    ImageDraw.Draw(cell).point([(5, 9), (40, 30), (60, 41)], fill=0)
    assert not scan._has_text(cell)
    ImageDraw.Draw(cell).rectangle((30, 20, 38, 40), fill=20)
    assert scan._has_text(cell)


def test_unit_does_not_become_a_number(monkeypatch):
    monkeypatch.setattr(scan, '_read_sheet', lambda cells, langs: [('17', False) for _ in cells])
    table = [['Назва товару', 'Одиниця'], ['Стрічка атласна', 'M'], ['Пряжа біла', 'шт']]
    scan._cyrillic_cells(table, [[None] * 2 for _ in table], 'eng+ukr')
    assert table[1][1] == 'М' and table[1][1] != 'M'      # Cyrillic


def test_borderless_rows_too_close():
    """Overlapping lines (handwriting, ornaments) must not give cells without height: the crop failed on them."""
    tops = [100, 104, 160, 163, 220, 280]
    data = {'text': [], 'level': [], 'left': [], 'top': [], 'width': [], 'height': []}
    for y in tops:
        for x in (100, 400, 700, 1000):
            for k, v in zip(data, ('word', 5, x, y + (x // 100) % 3, 90, 7 if y % 10 else 60)):
                data[k].append(v)
    for rows, cols in scan._find_borderless(data):
        assert all(b - a >= 12 for a, b in zip(rows, rows[1:])) and all(b - a >= 12 for a, b in zip(cols, cols[1:]))
