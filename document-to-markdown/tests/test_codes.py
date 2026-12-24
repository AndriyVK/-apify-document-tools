"""Article codes of a scanned table: one alphabet for the whole column. No Tesseract needed."""
from src.codes import fix_code_columns


def _fix(first, again=None):
    table = [['Код', 'Назва']] + [[c, 'Пряжа біла'] for c in first]
    fix_code_columns(table, lambda cells, latin: [(again or {}).get(first[r - 1], '') for r, _ in cells])
    assert all(row[1] == 'Пряжа біла' for row in table[1:])
    return [row[0] for row in table[1:]]


def test_latin_column():
    assert _fix(['YA-1001', 'УА-1002', 'Нк-2030', 'ВТ-3107', '15-77'], {'15-77': 'US-77'}) == \
        ['YA-1001', 'YA-1002', 'HK-2030', 'BT-3107', 'US-77']


def test_cyrillic_column():
    assert _fix(['АБ-123', 'ГД-з00', 'JIK-77', 'дж-90'], {'JIK-77': 'Лк-77'}) == ['АБ-123', 'ГД-300', 'ЛК-77', 'ДЖ-90']
    assert _fix(['M500', 'М400', 'B25']) == ['М500', 'М400', 'В25']


def test_other_columns_stay():
    for same in (['12', '40', '7'], ['до 30', 'від 15', 'до 20'], ['см-20', 'см-30'], ['білий', 'синій'], ['24.12.2026']):
        assert _fix(same) == same
