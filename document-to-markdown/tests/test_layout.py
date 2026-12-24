"""Unit tests for OCR text layout (no Tesseract needed). Run: python -m tests.test_layout"""
from PIL import Image, ImageDraw

from src.convert import _apart, _find_grids, _join_broken, chunk_markdown


def test_join_broken():
    assert _join_broken('Склад отримав палети протягом\n\nтретього кварталу.') == \
        'Склад отримав палети протягом третього кварталу.'
    # a finished sentence, a heading before a capitalised paragraph and a table stay apart
    assert _join_broken('Кінець речення.\n\nнове') == 'Кінець речення.\n\nнове'
    assert _join_broken('Звіт про постачання\n\nСклад у Львові') == 'Звіт про постачання\n\nСклад у Львові'
    assert _join_broken('текст\n\n| a | b |') == 'текст\n\n| a | b |'
    assert _join_broken('перелік,\n\nдалі') == 'перелік, далі'
    assert _join_broken('отримав 1240\n\nпалет') == 'отримав 1240 палет'


def test_grid_without_room_for_text():
    assert _apart([10, 13, 40, 45, 80]) == [10, 40, 80] and _apart([5]) == [5]
    img = Image.new('L', (900, 400), 255)
    d = ImageDraw.Draw(img)
    for y in range(50, 351, 8):          # hatching of a chart: cells of 8 px used to crash the run
        d.line((100, y, 800, y), fill=0)
    for x in (100, 450, 800):
        d.line((x, 50, x, 350), fill=0)
    for rows, cols in _find_grids(img):
        assert min(b - a for a, b in zip(rows, rows[1:])) >= 12 and min(b - a for a, b in zip(cols, cols[1:])) >= 12


def test_chunks():
    text = 'One more sentence of the text. ' * 20
    chunks = chunk_markdown(f'A stamp\n\n# Title\n\n{text}\n\n## Part\n\n{"q" * 250}', 100)
    assert [c['heading'] for c in chunks][0] == 'Title' and chunks[-1]['heading'] == 'Part'
    assert all(len(c['text']) <= 100 for c in chunks)
    assert all(c['text'].endswith(('.', '## Part')) for c in chunks if 'sentence' in c['text'])
    assert ''.join(c['text'] for c in chunks).count('sentence') == 20 and ''.join(c['text'] for c in chunks).count("q") == 250


if __name__ == '__main__':
    test_join_broken()
    print('test_layout: OK')
