"""Chunks of long tables: split between rows, the header in every part, right pages."""
import random

import pytest

from src.convert import _goes_on, _running, chunk_markdown, strip_headers_footers
from src.pages import add_pages, page_starts

TOP = '| Article | Name | Price |\n| --- | --- | --- |'
ROWS = [f'| A-{i:03d} | Part number {i} of the list | {i * 3}.50 |' for i in range(60)]


def rows_of(chunks):
    return [r for c in chunks for r in c['text'].split('\n') if r.startswith('| A-')]


@pytest.mark.parametrize('size', [150, 300, 500, 1500])
def test_header_in_every_part(size):
    chunks = chunk_markdown('\n'.join([TOP, *ROWS]), size)
    assert len(chunks) > 1 and all(c['text'].startswith(TOP + '\n| A-') and len(c['text']) <= size for c in chunks)
    assert rows_of(chunks) == ROWS


def test_text_around_a_table():
    md = '\n'.join(['# Prices', '', 'Table 1. Prices of parts', TOP, *ROWS, 'Prices without VAT', '', 'The end.'])
    chunks = chunk_markdown(md, 400)
    assert rows_of(chunks) == ROWS and all('| Article |' in c['text'] for c in chunks if '| A-' in c['text'])
    assert 'Table 1. Prices of parts' in chunks[0]['text'] and chunks[-1]['text'].endswith('The end.')
    assert sum('Prices without VAT' in c['text'] for c in chunks) == 1 and {c['heading'] for c in chunks} == {'Prices'}
    assert all(len(c['text']) <= 400 for c in chunks)


def test_two_tables_one_after_another():
    other = '| Town | People |\n| :-- | --: |'
    more = [f'| Town {i} | {i}000 |' for i in range(40)]
    chunks = chunk_markdown('\n'.join([TOP, *ROWS[:20], other, *more]), 300)
    for c in chunks:
        lines = c['text'].split('\n')
        assert all('| Article |' in c['text'] for r in lines if r.startswith('| A-'))
        assert all('| Town | People |' in c['text'] for r in lines if r.startswith('| Town ') and r != '| Town | People |')
    assert sum(c['text'].count('| Town 7 |') for c in chunks) == 1


def test_wide_header_and_long_row():
    wide = '| ' + ' | '.join(f'Column number {i}' for i in range(12)) + ' |\n|' + ' --- |' * 12
    chunks = chunk_markdown('\n'.join([wide, *ROWS]), 300)
    assert rows_of(chunks) == ROWS and sum('Column number 3' in c['text'] for c in chunks) == 1
    long = '| B | ' + 'word ' * 200 + '| 1 |'
    chunks = chunk_markdown('\n'.join([TOP, ROWS[0], long, ROWS[1]]), 300)
    assert sum(c['text'].count('word') for c in chunks) == 200 and all(len(c['text']) <= 300 for c in chunks)
    assert all(c['text'].startswith(TOP) for c in chunks) and rows_of(chunks) == ROWS[:2]
    for size in (1, 5, 20):                                     # no endless loop, nothing lost
        assert chunk_markdown('\n'.join([TOP, *ROWS[:3]]), size)


def test_short_things_stay_as_they_are():
    table = '\n'.join([TOP, *ROWS[:3]])
    assert [c['text'] for c in chunk_markdown(table, 1000)] == [table]
    assert [c['text'] for c in chunk_markdown(f'One.\n\n{table}\n\nTwo.', 1000)] == [f'One.\n\n{table}\n\nTwo.']
    assert [c['text'] for c in chunk_markdown(TOP, 10_000)] == [TOP]


def test_pages_of_a_table_with_a_repeated_header():
    md = '\n'.join([TOP, *ROWS])
    starts = [(0, 1), (md.index('| A-020'), 2), (md.index('| A-045'), 3)]
    chunks = add_pages(chunk_markdown(md, 400), md, starts)
    for c in chunks:
        nums = [int(r[4:7]) for r in rows_of([c])]
        page = lambda n: 1 if n < 20 else 2 if n < 45 else 3      # noqa: E731
        assert (c['page'], c['pageEnd']) == (page(nums[0]), page(nums[-1])), c['text'][:120]


def test_random_blocks_lose_nothing():
    rng = random.Random(4)
    for _ in range(400):
        lines, want = [], []
        for t in range(rng.randint(1, 3)):
            if rng.random() < 0.6:
                lines.append(f'caption {t} ' + 'x ' * rng.randint(0, 40))
            lines += [f'| h{t} | k{t} |', '| --- | --- |']
            for r in range(rng.randint(0, 12)):
                cell = f'c{t}-{r}-' + 'y' * rng.randint(0, 60)
                want.append(cell)
                lines.append(f'| {cell} | {r} |')
        size = rng.randint(60, 400)
        chunks = chunk_markdown('\n'.join(lines), size)
        text = '\n'.join(c['text'] for c in chunks)
        for cell in want:
            assert text.count(cell + ' |') + text.count(cell + '\n') == 1 or len(cell) + 40 > size, (size, cell)
        for t in range(3):
            assert (f'caption {t}' in '\n'.join(lines)) == (f'caption {t}' in text)


RULE = '| --- | --- | --- |'


def test_a_table_goes_on_on_the_next_page():
    """The first row of the second page is data: every part gets the header of the first page, no row comes twice."""
    second = '\n'.join([ROWS[20], RULE, *ROWS[21:]])
    md = '\n\n'.join(['\n'.join([TOP, *ROWS[:20]]), second, 'The end.'])
    starts = [(0, 1), (md.index(second) + 2, 2)]
    for size in (200, 400, 1500):
        chunks = add_pages(chunk_markdown(md, size, starts), md, starts)
        assert rows_of(chunks) == ROWS
        assert all(c['text'].startswith(TOP) and c['text'].count('| Article |') == 1 for c in chunks if '| A-' in c['text'])
        for c in chunks:
            if nums := [int(r[4:7]) for r in rows_of([c])]:
                assert (c['page'], c['pageEnd']) == (1 + (nums[0] >= 20), 1 + (nums[-1] >= 20))
    # the same tables, but not at the beginning of a page: two tables
    assert sum(c['text'].count(RULE) for c in chunk_markdown(md, 10_000)) == 2


def test_header_or_data():
    first = '\n'.join([TOP, *ROWS[:5]])
    assert _goes_on(first, '\n'.join([ROWS[6], RULE, ROWS[7]])) is True
    assert _goes_on(first, '\n'.join([TOP, ROWS[7]])) is False                             # the header is printed again
    assert _goes_on(first, '\n'.join(['| Code | Title | Sum |', RULE, ROWS[7]])) is False   # another table
    assert _goes_on(first, '| A-7 | 7 |\n| --- | --- |') is False
    words = '| Name | Town |\n| --- | --- |\n| Ann | Lviv |\n| Bob | Kyiv |'
    assert _goes_on(words, '| Eve | Odesa |\n| --- | --- |\n| Dan | Dnipro |') is None      # nothing tells: not repeated
    rest = '\n'.join(['| Eve | Odesa |', '| --- | --- |'] + [f'| Dan {"x" * i} | Dnipro |' for i in range(20)])
    md = words + '\n\n' + rest
    chunks = chunk_markdown(md, 120, [(0, 1), (md.index(rest) + 2, 2)])
    assert sum(c['text'].count('Eve') for c in chunks) == 1


def test_page_starts_with_the_same_first_lines():
    """A header that stands on every page is found on its own page, not in the page before."""
    pages = [(n, '\n'.join(['Stock report'] * (n == 1) + [TOP] + ROWS[(n - 1) * 20:n * 20])) for n in (1, 2, 3)]
    md = '\n\n'.join(t for _, t in pages)
    assert page_starts(md, pages) == [(0, 1), (md.index(pages[1][1]) + 2, 2), (md.index(pages[2][1]) + 2, 3)]
    same = [(n, 'The same form on every page, filled in by nobody at all.') for n in range(1, 6)]
    md = '\n\n'.join(t for _, t in same)
    assert [p for _, p in page_starts(md, same)] == [1, 2, 3, 4, 5] and len({a for a, _ in page_starts(md, same)}) == 5


def test_rows_at_the_edges_of_pages_are_no_running_headers():
    assert _running(['Page 1 of 3', 'Page 2 of 3']) and _running(['Report 2026', 'Report 2026']) and _running(['12', '13'])
    assert not _running(['KX035 34 10.88 6389.00', 'KX036 38 396.19 2217.00'])
    pages = ['\n'.join(['Stock report 2026', ROWS[i * 9], *ROWS[i * 9 + 1:i * 9 + 9], '', f'Page {i + 1}']) for i in range(4)]
    out, removed = strip_headers_footers(pages)
    assert removed == 8 and [r for p in out for r in p.split('\n') if r.startswith('| A-')] == ROWS[:36]


def table(head, rows):
    line = lambda r: '| ' + ' | '.join(r) + ' |'      # noqa: E731
    return '\n'.join([line(head), '|' + ' --- |' * len(head), *map(line, rows)])


OLD = table(['Region', 'Manager', 'Orders', 'Sum'], [[f'KA{i:03d}', f'Name {i}', str(i * 3), str(i * 100)] for i in range(1, 31)])


@pytest.mark.parametrize('head', [['Region', '2024', '2025', '2026'], ['Area', '2024', '2025', '2026'], ['', 'Q1', 'Q2', 'Q3'],
                                  ['Shop', 'Jan 2026', 'Feb 2026', 'Mar 2026'], ['Code', '1 кв.', '2 кв.', '3 кв.'],
                                  ['Term', 'Meaning', 'Source', 'Note']])
def test_a_new_table_on_a_new_page_keeps_its_own_header(head):
    new = table(head, [[f'KB{i:03d}', str(i), str(i * 2), str(i * 5)] for i in range(1, 31)])
    md = f'{OLD}\n\n{new}'
    for size in (300, 1500):
        chunks = chunk_markdown(md, size, [(0, 1), (md.index(new) + 2, 2)])
        for c in chunks:
            for part in c['text'].split('\n\n'):
                assert part.startswith(new.split('\n')[0] if 'KB' in part else OLD.split('\n')[0])


def test_no_foreign_header_when_in_doubt():
    for first in (['Total', '', '45', '300'], ['Lviv', 'Name 3', '2', '5']):
        new = table(first, [[f'KB{i:03d}', f'Name {i}', str(i * 2), str(i * 5)] for i in range(1, 31)])
        md = f'{OLD}\n\n{new}'
        text = [c['text'] for c in chunk_markdown(md, 300, [(0, 1), (md.index(new) + 2, 2)])]
        assert sum(t.count(' '.join(['|', first[0]])) for t in text) == 1
        assert not any('| Region' in part and 'KB' in part for t in text for part in t.split('\n\n'))


def test_running_header_above_the_rest_of_a_table():
    pages = []
    for n in range(3):
        rows = ROWS[n * 20:n * 20 + 20]
        body = '\n'.join([TOP, *rows] if n == 0 else [rows[0], RULE, *rows[1:]])
        pages.append(f'Example Works - stock report 2026\n\n{body}\n\nPage {n + 1} Printed 28.12.2026')
    md = '\n\n'.join(pages)
    starts = [(md.index(p, 0 if n == 0 else len(pages[0]) * n - 200), n + 1) for n, p in enumerate(pages)]
    for size in (200, 400, 1500):
        chunks = add_pages(chunk_markdown(md, size, starts), md, starts)
        assert rows_of(chunks) == ROWS
        assert sum(c['text'].count('Example Works') for c in chunks) == 3
        for c in chunks:
            for part in c['text'].split('\n\n'):
                assert '| A-' not in part or part.startswith(TOP)
            if nums := [int(r[4:7]) for r in rows_of([c])]:
                assert c['page'] <= 1 + nums[0] // 20 and c['pageEnd'] >= 1 + nums[-1] // 20
                if c['text'].startswith('|'):
                    assert c['page'] == 1 + nums[0] // 20
    # text of its own between the tables: two tables, the row is not given twice
    other = md.replace('Example Works - stock report 2026\n\n| A-020', 'Goods of the second store\n\n| A-020')
    chunks = chunk_markdown(other, 400, starts)
    assert rows_of(chunks) == ROWS


def test_a_line_that_touches_a_table_comes_once(tmp_path):
    from src.convert import _region_text

    class Page:
        width, height = 200, 200

        def __init__(self, chars):
            self.chars = chars

        def filter(self, test):
            return Page([c for c in self.chars if test(c)])

        def crop(self, box, strict=False):
            return Page([c for c in self.chars if c['bottom'] > box[1] and c['top'] < box[3]])

        def extract_text_lines(self, **_):
            return [dict(c, chars=[c]) for c in self.chars]

    line = dict(object_type='char', text='Printed for the count.', top=108.07, bottom=118.07, x0=10, x1=150, size=10,
                fontname='Helvetica')
    parts = [_region_text(Page([line]), *band, 10) for band in ((0, 118), (118, 200))]
    assert parts == ['Printed for the count.', '']


def test_the_same_columns_tell_that_a_table_goes_on():
    """A total or words at the top of a page: without the borders of the columns nothing is added, with them the header is."""
    total = table(['Total', '', '45', '300'], [[f'KA{i:03d}', f'Name {i}', str(i * 2), str(i * 5)] for i in range(31, 50)])
    people = table(['Person', 'City'], [['Anna', 'Lviv'], ['Bohdan', 'Kyiv']])
    more = table(['Clara', 'Odesa'], [['Denys', 'Dnipro'], ['Emma', 'Poltava']])
    for first, rest, need in ((OLD, total, ('columns', 'style')), (people, more, ('style',))):
        md = f'{first}\n\n{rest}'
        starts = [(0, 1), (md.index(rest) + 2, 2)]
        for same in ('', 'columns', 'style'):
            unsure = []
            parts = [p for c in chunk_markdown(md, 200, starts, {2: same}, unsure) for p in c['text'].split('\n\n')]
            headed = [p for p in parts if p.startswith(first.split('\n')[0])]
            assert (len(headed) == len(parts)) is (same in need) and unsure == ([] if same in need else [2])
            assert sum(p.count(rest.split('\n')[0]) for p in parts) == 1
    new = table(['Region', '2024', '2025', '2026'], [[f'KB{i:03d}', str(i), str(i * 2), str(i * 5)] for i in range(1, 9)])
    md = f'{OLD}\n\n{new}'
    last = chunk_markdown(md, 300, [(0, 1), (md.index(new) + 2, 2)], {2: 'style'})[-1]['text']
    assert last.split('\n\n')[-1].startswith('| Region | 2024')
