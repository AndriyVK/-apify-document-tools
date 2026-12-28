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
        monkeypatch.setattr(scan, '_digits', lambda *a, answer=answer: answer)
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


def test_text_in_a_frame_is_not_a_table():
    long = 'one line of plain text from the page of a book'
    assert not scan._is_table([['', '', long], ['', '', long]]) and not scan._is_table([['', ''], ['', '']])
    assert not scan._is_table([['', long, '']] * 9 + [['', long, '1']])      # a speck beside the text
    assert scan._is_table([['No', 'Item']] + [[str(n), long] for n in range(5)])
    assert scan._is_table([['Item', 'Qty'], ['Cement', '']]) and scan._is_table([['Name', ''], ['Signature', '']])


def _sparse_words():
    """'No Name Fact Lack Note' over ten rows with one or two cells; Tesseract has skipped the row numbers."""
    items = [(222, 160, 215, 'Name'), (774, 159, 68, 'Fact'), (974, 158, 121, 'Lack'), (1194, 156, 133, 'Note')]
    items += [(224, 160 + 80 * i, 150, 'Item') for i in range(1, 11)] + [(776, 400, 32, '14'), (1196, 641, 113, 'off')]
    items += [(128, 960, 33, '10')]
    return {'text': [i[3] for i in items], 'level': [5] * len(items), 'left': [i[0] for i in items],
            'top': [i[1] for i in items], 'width': [i[2] for i in items], 'height': [24] * len(items)}


def test_table_that_only_its_heading_shows():
    data, img = _sparse_words(), Image.new('L', (1654, 1150), 250)
    draw = ImageDraw.Draw(img)
    for i in range(11):
        draw.rectangle((123, 160 + 80 * i, 137, 184 + 80 * i), fill=20)       # the row numbers are on the page
    (rows, cols), = scan._find_loose(data, img)
    assert len(rows) == 12 and len(cols) == 6 and cols[0] < 123 < cols[1] < 222
    (rows, cols), = scan._find_loose(data)
    assert len(rows) == 12 and len(cols) == 5


def test_text_under_a_heading_line_is_not_a_table():
    data = _sparse_words()
    for i in range(6):      # lines of text cross the columns
        for k, v in zip(('text', 'level', 'left', 'top', 'width', 'height'), ('long', 5, 224, 240 + 80 * i, 900, 24)):
            data[k].append(v)
    assert scan._find_loose(data) == []


def test_lone_digit_read_as_letters(monkeypatch):
    img = Image.new('L', (200, 60), 250)
    ImageDraw.Draw(img).rectangle((20, 10, 26, 40), fill=20)       # one sign
    wide = Image.new('L', (200, 60), 250)
    ImageDraw.Draw(wide).rectangle((20, 20, 60, 40), fill=20)      # 'шт' run together
    assert scan._narrow(img, 2) and not scan._narrow(wide, 2)
    monkeypatch.setattr(scan, '_read_sheet', lambda cells, langs: [('al', False) for _ in cells])
    monkeypatch.setattr(scan, '_tesseract', lambda *a: '1')
    table, check = [['Name', 'Lack'], ['Phone', 'al'], ['Lamp', '']], CodeCheck()
    done = scan._check_numbers(table, [[wide, img] for _ in table], 'eng', check)
    assert table[1] == ['Phone', '1'] and check.numbers == ['Lack 1'] and (1, 1) in done
