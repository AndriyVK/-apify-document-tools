"""Numbers of tables: the same number in two ways of writing, what decides, what stays uncertain, what is no number."""
import pytest

from src.convert import _fix_lookalikes
from src.numbers import COMMA, POINT, read_numbers


def column(*cells, head='Sum'):
    return [[head]] + [[c] for c in cells]


def values(*cells):
    return [n['value'] for n in read_numbers([column(*cells)])]


def test_the_same_number_in_two_ways():
    a, b = read_numbers([column('1,234.50', '1,234', '7')]), read_numbers([column('1.234,50', '1.234', '7')])
    assert [n['value'] for n in a] == [n['value'] for n in b] == [1234.5, 1234, 7]
    assert [n.get('format') for n in a] == [POINT, POINT, None] and [n.get('format') for n in b] == [COMMA, COMMA, None]
    assert [n.get('decidedBy') for n in a] == ['cell', 'column', None] and a[0]['text'] == '1,234.50'      # zeros stay in the text


def test_uncertain_numbers_have_no_value():
    n, = read_numbers([column('1,234')])
    assert n['value'] is None and n['ambiguous'] and n['candidates'] == [1234, 1.234]
    mixed = read_numbers([column('1,234', '1.50', '2,75')])     # two ways in one column
    assert mixed[0]['ambiguous'] and mixed[1]['value'] == 1.5 and mixed[2]['value'] == 2.75


def test_the_table_and_the_document_decide():
    table = [['A', 'B'], ['1,234', '5.5'], ['2,345', '6.25']]
    assert [(n['value'], n.get('decidedBy')) for n in read_numbers([table])][0] == (1234, 'table')
    both = read_numbers([column('1,234'), column('0,5')])
    assert (both[0]['value'], both[0]['decidedBy']) == (1.234, 'document')


@pytest.mark.parametrize('text,value', [('1 234,50', 1234.5), ("1'234.50", 1234.5), ('1\u00a0234', 1234), ('1.234.567', 1234567), ('0,125', 0.125),
                                        ('(1,200.00)', -1200), ('-3,5', -3.5), ('\u22123.5', -3.5), ('$1,200.00', 1200), ('12,50 грн', 12.5),
                                        ('150', 150), ('0', 0), ('1234,5', 1234.5), ('1.10', 1.1)])
def test_ways_of_writing(text, value):
    assert values(text) == [value]


def test_percent():
    n, = read_numbers([column('12,5 %')])
    assert n['value'] == 12.5 and n['percent'] is True


@pytest.mark.parametrize('text', ['KX001', '12.03.2026', '14:35', '007', '+380 44 123 45 67', '1.2.3', '5 pcs', '1,23,456', '', '-', 'n/a', '12 34',
                                  '1234567890123456', '3-5', '(5', '10.0.0.1'])
def test_no_numbers(text):
    assert values(text) == []


def test_brands_in_latin_letters_stay():
    """A promise to a reader: brand names next to Cyrillic text are not turned into Cyrillic look-alikes."""
    for brand in ('HP', 'POCO', 'TOTO', 'MEXX', 'BMX', 'XEROX', 'TCHIBO', 'COOPER'):
        text = f'Принтер {brand} синій, ціна 100 грн'
        assert _fix_lookalikes(text, 'eng+ukr') == text


def test_the_first_price_of_a_list_without_a_heading():
    table = [['Wool', '88,10'], ['Hook', '12,50'], ['Thread', '7,05'], ['Canvas', '120,00']]
    assert [n['value'] for n in read_numbers([table])] == [88.1, 12.5, 7.05, 120]
    assert [n['row'] for n in read_numbers([[['Year', '2024'], *table]])] == [1, 2, 3, 4]        # a year is a heading
    assert [n['row'] for n in read_numbers([[['Item', 'Price'], *table]])] == [1, 2, 3, 4]
    assert read_numbers([[]]) == []
