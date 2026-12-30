"""The check of a run for CI: statuses, expected and absent words, what counts as passed."""
import pytest

from src.report import Report, ReportError, count_words


def test_passed_and_problems():
    r = Report({'minConfidence': 80})
    r.page('a.pdf', 1, 'ok', 91.0, 'Total 5')
    r.page('a.pdf', 2, 'blank', None, '')
    r.end_of_file('a.pdf')
    res = r.result()
    assert res['passed'] is True and (res['pages'], res['ok'], res['blank'], res['problems']) == (2, 1, 1, [])
    r.page('b.jpg', 1, 'unread', None, '')
    r.page('b.jpg', 2, 'low_confidence', 71.5, 'abc')
    r.error('c.pdf', 'damaged')
    r.skipped('d.pdf', 'maximum charge per run reached')
    res = r.result()
    assert res['passed'] is False and [p['status'] for p in res['problems']] == ['unread', 'low_confidence', 'error', 'not_processed']
    assert res['problems'][1] == {'url': 'b.jpg', 'page': 2, 'status': 'low_confidence', 'confidence': 71.5, 'characters': 3}
    assert res['problemCount'] == 4 and res['failedFiles'] == 1 and res['minConfidence'] == 80 and res['unread'] == 1
    assert r.summary() == ', 1 without text but not blank, 1 with low confidence, 1 blank'


def test_words():
    assert count_words('Total: 5\nSUB TOTAL 7, totals', 'total') == 2 and count_words('amount\n due', 'Amount due') == 1
    assert count_words('Сума 5 грн. сума', 'СУМА') == 2 and count_words('a (b) c', '(b)') == 1
    r = Report({'expectedWords': ['Total', {'word': 'Item', 'count': 2, 'page': 1}, {'word': 'x', 'count': 0, 'file': 'B.PDF'}],
                'absentWords': ['Refund']})
    r.page('a.pdf', 1, 'ok', 90.0, 'Item item Total')
    r.end_of_file('a.pdf')
    assert [p['status'] for p in r.result()['problems']] == ['word_not_checked']     # no b.pdf in the run
    r.page('b.pdf', 1, 'ok', 90.0, 'item refund')
    r.end_of_file('b.pdf')
    got = [(p['status'], p['word'], p['expected'], p['found']) for p in r.result()['problems']]
    assert got == [('word_count', 'Total', 'at least 1', 0), ('word_count', 'Item', 2, 1), ('unexpected_word', 'Refund', 0, 1)]


def test_bad_input_and_defaults():
    for bad in ([{}], [{'word': 'a', 'count': 'two'}], [{'word': 'a', 'page': 0}], ['  ']):
        with pytest.raises(ReportError):
            Report({'expectedWords': bad})
    r = Report({})
    assert r.fail is False and r.limit == 60 and r.result()['passed'] is True and r.result()['minConfidence'] == 60


@pytest.mark.parametrize('rule,right,expected', [
    ({'min': 3, 'max': 5}, (3, 4, 5), '3-5'), ({'min': 3}, (3, 4, 5, 6), 'at least 3'), ({'max': 5}, (0, 2, 3, 4, 5), 'at most 5'),
    ({'min': 3, 'max': 3}, (3,), 3), ({'count': 3}, (3,), 3), ({'count': 0}, (0,), 0), ({'max': 0}, (0,), 'at most 0'), ({}, (2, 3, 4, 5, 6), 'at least 1')])
@pytest.mark.parametrize('found', [0, 2, 3, 4, 5, 6])
def test_a_range_of_expected_words(rule, right, expected, found):
    r = Report({'expectedWords': [{'word': 'Total', **rule}]})
    r.page('a.pdf', 1, 'ok', 90.0, 'Total ' * found)
    r.end_of_file('a.pdf')
    got = [(p['status'], p['expected'], p['found']) for p in r.result()['problems']]
    if found in right:
        assert got == [] and r.result()['passed']
    else:
        assert got == [('word_count', expected, found)]


@pytest.mark.parametrize('rule,message', [({'count': 3, 'min': 1}, 'together'), ({'count': 3, 'max': 5}, 'together'), ({'min': 5, 'max': 3}, 'greater'),
                                          ({'min': -1}, 'whole'), ({'max': 2.5}, 'whole'), ({'min': True}, 'whole'), ({'max': '5'}, 'whole')])
def test_a_wrong_range_is_named(rule, message):
    with pytest.raises(ReportError, match=message):
        Report({'expectedWords': [{'word': 'Total', **rule}]})
