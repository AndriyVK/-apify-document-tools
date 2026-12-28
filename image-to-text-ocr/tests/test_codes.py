"""Article codes of a scanned table: one alphabet for the whole column. No Tesseract needed."""
from src.codes import CodeCheck, fix_code_columns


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


def test_doubts():
    def run(codes, **kw):
        doubts, table = [], [['Код']] + [[c] for c in codes]
        fix_code_columns(table, lambda cells, latin: ['' for _ in cells], doubts=doubts, **kw)
        return [table[r][c] for r, c in doubts]
    assert run(['ВК-101', 'НС-90']) == ['BK-101', 'HC-90']      # the alphabet cannot be seen
    assert run(['ВК-101', 'ТОР-15', 'YA-1002', 'LX-2030']) == \
        ['BK-101', 'TOP-15', 'YA-1002']      # nor taken for certain from others
    assert run(['YA-1', 'YA-1001', 'SK-12']) == ['YA-1']      # one cell is not a code
    assert run(['АБ-123', 'ГД-300']) == [] and run(['YA-1001', 'SKU-20']) == []


def test_mixed_column():
    codes, doubts = ['YA-1002', 'LX-2030', 'SK-12', 'АБ-123'], []
    table = [['Код']] + [[c] for c in codes]
    # read again in Latin the Cyrillic code looks like a Latin one
    fix_code_columns(table, lambda cells, latin: ['AB-123' if latin and codes[r - 1] == 'АБ-123' else codes[r - 1]
                                                  for r, _ in cells], doubts=doubts)
    # in a mixed column every code that reads well in the other alphabet too is worth a look
    assert [r[0] for r in table[1:]] == codes and doubts[0] == (4, 0)


def test_warnings():
    def notes(codes, doubts, likely=()):
        check, table = CodeCheck(), [['Артикул']] + [[c] for c in codes]
        check.add(table, [(r, 0) for r in doubts], {(r, 0) for r in likely})
        return check.warnings()
    assert notes(['BK-101', 'LX-20'], []) == []
    assert len(notes(['BK-101', 'YA-1', 'LX-20', 'LX-30'], [1, 2], [2])) == 2
    whole = notes(['BK-1', 'BK-2', 'BK-3', 'BK-4', 'BK-5'], [1, 2, 3, 4, 5], [3])
    assert whole[0].endswith(': BK-3') and whole[1].endswith(': Артикул') and len(whole) == 2


def test_alphabet_given_by_the_user():
    for alphabet, first, codes in (('latin', ['ВК-101', 'УА-1002', 'LX-20'], ['BK-101', 'YA-1002', 'LX-20']),
                                   ('cyrillic', ['BK-101', 'YX-1002', 'ФБ-20'], ['ВК-101', 'УХ-1002', 'ФБ-20'])):
        doubts, table = [], [['Код']] + [[c] for c in first]
        fix_code_columns(table, lambda cells, lat: [first[r - 1] for r, _ in cells], doubts=doubts, alphabet=alphabet)
        assert [r[0] for r in table[1:]] == codes and doubts == []


def test_sizes_standards_and_cables():
    first = ['M8x40', 'TOCT8732', 'TIBC3x1,5', 'BBI2x2,5', 'TIE80', 'DIN933']
    codes, doubts = _run(first, first, ['ма8х40', 'ГОСТ8732', 'ПВСЗхі1,5', 'ВВГах2,5', 'ПЕ80', 'ГрІМ933'])
    assert codes == ['M8x40', 'ГОСТ8732', 'ПВС3х1,5', 'ВВГ2х2,5', 'ПЕ80', 'DIN933'] and doubts >= {0, 1, 2, 3, 4}


def test_twice_read_letters_and_quotes():
    assert _fix(['ФБ-101', 'ПпЛл-1002', 'ПЛл-7000']) == ['ФБ-101', 'ПЛ-1002', 'ПЛ-7000']
    assert _fix(['ААБ-1', 'ААБ-12', 'ББ-13'], {'ААБ-1': ''})[1:] == ['ААБ-12', 'ББ-13']
    assert _fix(['\u2018YA-1002', 'LX-2030']) == ['YA-1002', 'LX-2030']


def test_y_in_a_mixed_column():
    doubts, table = [], [['Код'], ['УА-1002'], ['ФБ-550'], ['LX-2030']]
    fix_code_columns(table, lambda cells, latin: ['' for _ in cells], doubts=doubts)
    assert (1, 0) in doubts


def _run(first, latin=None, cyr=None):
    """The column after the fix and the codes a person is told to check."""
    doubts, table = [], [['Код']] + [[c] for c in first]
    fix_code_columns(table, lambda cells, lat: [((latin if lat else cyr) or first)[r - 1] for r, _ in cells], doubts=doubts)
    return [r[0] for r in table[1:]], {r - 1 for r, _ in doubts}


def test_cyrillic_twin_with_u_among_latin_codes():
    first = ['УК-204', 'YB-310', 'РС-77', 'CX-900', 'МТ-415', 'GH-808']
    latin = ['YK-204', 'YB-310', 'PC-77', 'CX-900', 'MT-415', 'GH-808']
    for seen in (first, latin):
        assert _run(seen, latin, ['УК-204', 'УВ-310', 'РС-77', 'сх-900', 'МТ-415', 'сн-808'])[1] >= {0, 1, 2, 3, 4}


def test_unusual_codes_are_never_silent():
    first = ['АВК-10-22', 'TXM-7A', 'KX100500', '828-0081', '00-0010', '50-5058']
    latin = ['ABK-10-22', 'TXM-7A', 'KX100500', 'B2B-0081', '00-0010', 'SO-5058']
    codes, doubts = _run(first, latin, ['АВК-10-22', 'ТХМ-ТА', 'КХ100500', '828-0081', 'О0-0010', '50-5058'])
    assert codes == latin and doubts == set(range(6))


def test_l_read_as_ji():
    assert _run(['ШК-615', 'JIH-700'], ['LUK-615', 'JIH-700'], ['ШК-615', 'лн-700']) == (['ШК-615', 'ЛН-700'], {1})


def test_words_sizes_and_dates_are_not_codes():
    for same in (['220V', '12V'], ['2026-12-24'], ['Windows11', 'Додаток-2'], ['12-14', '15-18']):
        assert _run(same) == (same, set())


def test_nothing_is_lost_in_known_codes():
    first = ['BBIur3x2,5', 'АВВГАхІ16', 'ДСТУУ?809', '1504017']
    codes, doubts = _run(first, ['BBIur3x2,5', 'ABBI4x16', 'ACT Y7809', '1SO04017'],
                         ['ВВГнг3х2,5', 'АВВГАхІ16', 'ДСТУУ?809', '1504017'])
    assert codes == ['ВВГнг3х2,5', 'АВВГ4х16', 'ДСТУ7809', 'ISO4017'] and doubts == {0, 1, 2, 3}


def test_dot_lost_in_the_second_reading():
    table = [['Код'], ['ІВ.317.30'], ['ШК.144.22']]
    fix_code_columns(table, lambda cells, latin: ['ІВ.31730', 'ШК.144.22'], alphabet='cyrillic')
    assert [r[0] for r in table[1:]] == ['ІВ.317.30', 'ШК.144.22']


def test_a_letter_read_twice_in_a_column():
    from src.codes import CodeCheck, _odd_ones
    codes = [f'KX{i:03d}' for i in range(1, 21)]
    codes[1], codes[7] = 'KxX002', 'K008'
    table = [['Item code', 'Quantity']] + [[c, '5'] for c in codes]
    assert _odd_ones(table) == [(2, 0), (8, 0)]
    check = CodeCheck()
    check.add(table, [], set())
    assert 'KXX002' in ' '.join(check.warnings()) and 'K008' in ' '.join(check.warnings())
    mixed = [['Code']] + [[c] for c in ['AB101', 'ABC102', 'AB103', 'ABC104', 'AB105', 'ABC106', 'AB107']]
    assert _odd_ones(mixed) == [] and _odd_ones([]) == [] and _odd_ones([['A']]) == []
