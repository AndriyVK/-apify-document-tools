"""Reading order of two-column pages, indices, broken words, sideways stamps. Needs reportlab. Run: pytest tests"""
import re

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from src.columns import HYPHEN, drop_stray_sections, join_words
from src.convert import convert

LEFT = ' '.join(f'Left sentence number {i} tells about the first column of this page.' for i in range(1, 25))
RIGHT = ' '.join(f'Right sentence number {i} belongs to the second column only.' for i in range(1, 25))
W, H = A4


def _column(c, text, x, y, width, size=10):
    for line in simpleSplit(text, 'Helvetica', size, width):
        c.setFont('Helvetica', size)
        c.drawString(x, y, line)
        y -= size * 1.2
    return y


def _md(path, **kw):
    return convert(str(path), '.pdf', ocr_mode='never', **kw).markdown


def _sentences(text):
    return re.findall(r'[A-Z][^.]+\.', text)


def test_columns_with_title_and_wide_line(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    c.setFont('Helvetica-Bold', 18)
    c.drawCentredString(W / 2, H - 60, 'A Title Over Both Columns')
    _column(c, LEFT, 50, H - 100, 235)
    y = _column(c, RIGHT, 310, H - 104, 235)      # the lines of the two columns stand at different heights
    c.setFont('Helvetica', 10)
    y = min(y, H - 100 - 12 * len(simpleSplit(LEFT, 'Helvetica', 10, 235))) - 20
    c.drawString(50, y, 'Figure 1: this caption is as wide as the page and '
                 'stands between two parts of the text on it, as in papers.')
    _column(c, LEFT.replace('Left', 'Lower left'), 50, y - 30, 235)
    _column(c, RIGHT.replace('Right', 'Lower right'), 310, y - 30, 235)
    c.save()
    md = _md(f)
    flat = md.replace('\n', ' ')
    parts = [LEFT, RIGHT, LEFT.replace('Left', 'Lower left')[:600].rsplit('.', 1)[0] + '.']
    assert all(s in flat for p in parts for s in _sentences(p))
    places = [md.index(s) for s in ('A Title', 'Left sentence number 1 ', 'Right sentence number 1 ', 'Figure 1',
                                    'Lower left sentence number 1 ', 'Lower right sentence number 1 ')]
    assert places == sorted(places)


@pytest.mark.parametrize('rows', [
    [(f'Label {i}', f'value {i * 7}') for i in range(30)],
    [(f'Name of the ordered product number {i} in blue', f'{i * 13},00 UAH') for i in range(30)]])
def test_labels_with_values_stay_in_lines(tmp_path, rows):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    c.setFont('Helvetica', 10)
    for i, (a, b) in enumerate(rows):
        c.drawString(50, H - 60 - i * 16, a)
        c.drawString(330, H - 60 - i * 16, b)
    c.save()
    assert all(f'{a} {b}' in _md(f) for a, b in rows)


def test_one_column_is_not_cut(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    _column(c, LEFT + ' ' + RIGHT, 50, H - 60, W - 100)
    c.save()
    assert ' '.join(_md(f).split()) == LEFT + ' ' + RIGHT


def test_indices_and_sideways_stamp(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    x = 60
    for text, size, up in (('The BERT', 10, 0), ('base', 6, -3), (' model has 12 layers and x', 10, 0), ('2', 6, 5),
                           (' parameters in this example of a longer line.', 10, 0)):
        c.setFont('Helvetica', size)
        c.drawString(x, 700 + up, text)
        x += c.stringWidth(text, 'Helvetica', size)
    c.saveState()
    c.translate(30, 300)
    c.rotate(90)
    c.setFont('Helvetica', 10)
    c.drawString(0, 0, 'arXiv:1234 [cs.CL]')
    c.restoreState()
    c.save()
    md = _md(f)
    assert 'The BERTbase model has 12 layers and x2 parameters in this example' in md
    assert 'arXiv:1234 [cs.CL]' in md


def test_join_words():
    assert join_words(f'the trans-{HYPHEN} lation of a text') == 'the translation of a text'
    assert join_words(f'a state-{HYPHEN} of-the-art model') == 'a state-of-the-art model'
    assert join_words(f'pre-training is good, pre-{HYPHEN} training') == 'pre-training is good, pre-training'
    assert join_words(f'виробни-{HYPHEN} цтво') == 'виробництво'
    assert join_words('a - b, 2020- 2021') == 'a - b, 2020- 2021'


ROWS = [['Model', 'Precision', 'Recall'],
        ['Small one', '81.5', '70.1'], ['Large one', '88.0', '79.4'], ['Ours', '91.2', '85.0']]


def _table(c, y, rows, rules):
    c.setFont('Helvetica', 10)
    if rules:
        c.setLineWidth(1)
        c.line(80, y + 14, 330, y + 14)
        c.line(80, y - 4, 330, y - 4)
        c.line(80, y - 18 * len(rows) + 13, 330, y - 18 * len(rows) + 13)
    for i, row in enumerate(rows):
        for x, cell in zip((85, 200, 275), row):
            c.drawString(x, y - i * 18, cell)


@pytest.mark.parametrize('rules', [True, False])
def test_table_without_vertical_lines(tmp_path, rules):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    _column(c, 'A sentence before the table. ' * 6, 50, 780, W - 100)
    _table(c, 700, ROWS, rules)
    _column(c, 'A sentence after the table. ' * 6, 50, 600, W - 100)
    c.save()
    md = _md(f)
    assert '\n'.join('| ' + ' | '.join(r) + ' |' for r in ROWS[1:]) in md and '| Model | Precision | Recall |' in md
    assert md.index('before the table') < md.index('| Model') < md.index('after the table')


def test_section_headings_of_text_size(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    y = 780
    for font, text in (('Helvetica-Bold', '1 Introduction'), ('Helvetica', LEFT[:700]), ('Helvetica-Bold', '2.1 Data and Tools'),
                       ('Helvetica', RIGHT[:700]), ('Helvetica-Bold', 'References'), ('Helvetica', '1. A numbered item of a list'),
                       ('Helvetica', '2 bags of cement are here')):
        for line in simpleSplit(text, font, 10, W - 100):
            c.setFont(font, 10)
            c.drawString(50, y, line)
            y -= 12
        y -= 8
    c.save()
    md = _md(f).split('\n')
    assert [ln for ln in md if ln.startswith('#')] == ['## 1 Introduction', '### 2.1 Data and Tools', '## References']


def test_sentence_over_two_pages(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    c.drawString(50, 60, 'This sentence goes on at the top of the')
    c.showPage()
    c.drawString(50, 780, 'next page and ends there.')
    c.save()
    assert 'at the top of the next page and ends there.' in _md(f)


def test_tables_one_under_another_with_text_in_cells(tmp_path):
    f = tmp_path / 'a.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    y = 780
    for n in (1, 2):
        c.line(50, y + 12, 540, y + 12)
        c.setFont('Helvetica', 10)
        c.drawString(55, y, 'Question')
        c.drawString(200, y, 'Answer')
        c.line(50, y - 4, 540, y - 4)
        _column(c, f'Who wrote the book number {n} and when was it?', 55, y - 16, 120)
        end = _column(c, f'The book number {n} was written long ago. ' * 8, 200, y - 16, 335)
        c.line(50, end + 6, 540, end + 6)
        c.drawString(150, end - 14, f'Table {n}: an example with text in the cells.')
        y = end - 50
    c.save()
    md = _md(f)
    for n in (1, 2):
        assert (f'| Who wrote the book number {n} and when was it? | ' + f'The book number {n} was written long ago. ' * 7) in md
    assert md.count('| Question | Answer |') == 2 and 'Table 1: an example' in md


def test_stray_section_numbers():
    md = '## 1 Introduction\n\n## 9 Tasks\n\n## 18 Datasets\n\n## 2 Related Work\n\n### 2.1 Data\n\n## 3 Method\n\n## 1 Appendix'
    assert drop_stray_sections(md) == md.replace('## 9', '9').replace('## 18', '18')
    for same in ('## 5 One\n\n## 9 Two', '## 1. A\n\n## 2. B\n\n## 3. C', '## 2024 plans\n\ntext'):
        assert drop_stray_sections(same) == same
