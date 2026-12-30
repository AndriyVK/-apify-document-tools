"""Negative control and the check for CI: nothing is written where nobody speaks, and the state of every file is told."""
import math

import pytest

from src import transcribe as tr
from src.report import Report, ReportError, state, unclear_part


def seg(start, end, text, sure=85, silent=0.0):
    return {'start': start, 'end': end, 'text': text, 'avg_logprob': math.log(sure / 100), 'no_speech_prob': silent}


def run(monkeypatch, segments, duration=40.0, sound=0.0):
    monkeypatch.setattr(tr, 'probe_duration', lambda path: duration)
    monkeypatch.setattr(tr, 'make_chunks', lambda *a: [('chunk', 0.0)])
    monkeypatch.setattr(tr, 'transcribe_chunk', lambda *a, **k: {'language': 'english', 'segments': segments,
                                                                 'text': ' '.join(s['text'] for s in segments)})
    monkeypatch.setattr(tr, '_sound_seconds', lambda *a: sound)
    return tr.transcribe('x', '/tmp')


# what Whisper really wrote over hum, a quiet line and knocks (28.12.2026)
@pytest.mark.parametrize('segments', [
    [seg(0, 30, 'Thank you.', 78, 0.98), seg(30, 40, '.', 84, 0.8)],
    [seg(0, 30, 'Thank you.', 83, 0.93), seg(30, 40, '.', 89, 0.21)],
    [seg(0, 30, 'Slavs deut, slavskor!', 8, 0.75), seg(30, 60, 'Undertexter av Nicolai Winther', 62, 0.6)],
    [seg(1.8, 1.82, '18.'), seg(1.82, 1.84, '19.'), seg(1.84, 1.86, '20.'), seg(1.86, 1.92, '21.'), seg(1.92, 2.2, '22.'),
     seg(2.2, 2.5, '23.'), seg(4.8, 5.1, '33.'), seg(6, 6.5, '35.'), seg(6.5, 7, '36.'), seg(7, 7.5, '34.')],
    [seg(0, 1.06, '1.')] + [seg(1 + k * 0.02, 1.02 + k * 0.02, f'{k}.') for k in range(2, 51)],
])
def test_nothing_is_written_where_nobody_speaks(monkeypatch, segments):
    res = run(monkeypatch, segments)
    assert res['segments'] == [] and res['text'] == '' and res['confidence'] is None
    assert state(res['segments'], None, False, 0.4, 50) == 'silent' and state([], None, False, 38.0, 50) == 'no_speech'


def test_real_speech_stays(monkeypatch):
    said = [seg(0, 1.2, 'One.'), seg(1.2, 2.0, 'Two.'), seg(2.0, 2.1, 'Yes.'), seg(2.1, 6, 'Subtitles are free of charge here.'),
            seg(6, 12, 'Transcribed text is saved as a file.', 60, 0.1)]
    res = run(monkeypatch, said, 12.0)
    assert [s['text'] for s in res['segments']] == [s['text'] for s in said] and set(res['segments'][0]) == {'start', 'end', 'text'}
    assert 60 < res['confidence'] < 85
    count = [seg(k, k + 0.6, f'{k}.') for k in range(1, 9)]         # somebody counts aloud
    assert len(run(monkeypatch, count, 10.0)['segments']) == 8


def test_report():
    r = Report({'expectedWords': ['pallets', {'word': 'cement', 'count': 2, 'file': 'B.mp3'}], 'absentWords': ['refund']})
    r.file('a.mp3', 'ok', 85.0, 'Pallets of cement')
    assert [p['status'] for p in r.result()['problems']] == ['word_not_checked']
    r.file('b.mp3', state([1], 41.0, False, 0, r.limit), 41.0, 'pallets, cement, refund')
    r.file('c.mp3', 'silent', None, 'pallets')
    r.error('d.mp3', 'HTTP 404')
    r.skipped('e.mp3', 'maximum charge per run reached')
    res = r.result()
    assert [p['status'] for p in res['problems']] == ['low_confidence', 'word_count', 'unexpected_word', 'error', 'not_processed']
    assert not res['passed'] and (res['files'], res['ok'], res['silent'], res['lowConfidence'], res['failedFiles']) == (3, 1, 1, 1, 1)
    assert res['minConfidence'] == 50 and r.summary() == ', 1 silent, 1 with low confidence' and Report({}).result()['passed']
    assert state([1], 90.0, True, 0, 50) == 'incomplete'
    with pytest.raises(ReportError):
        Report({'expectedWords': [{'word': 'a', 'count': True}]})


def test_a_noticeable_unclear_part_is_named():
    gap = {'start': 34.1, 'end': 45.0, 'status': 'unclear', 'text': ''}
    assert unclear_part([gap], 45.0) == 10.9 and unclear_part([gap], 600.0) == 0 and unclear_part(None, 45.0) == 0
    assert unclear_part([{**gap, 'status': 'filled'}], 45.0) == 0
    r = Report({})
    r.file('song.mp3', 'ok', 57.7, 'words')
    r.unclear('song.mp3', 10.9)
    assert not r.result()['passed'] and r.result()['problems'][0]['status'] == 'unclear_parts' and r.result()['ok'] == 1


def test_the_report_is_saved_only_when_asked_for():
    assert not Report({}).wanted and not Report({'failOnProblems': False, 'absentWords': [], 'expectedWords': None}).wanted
    assert all(Report(i).wanted for i in ({'minConfidence': 50}, {'absentWords': ['a']}, {'expectedWords': ['a']}, {'failOnProblems': True}))


@pytest.mark.parametrize('rule,right,expected', [
    ({'min': 3, 'max': 5}, (3, 4, 5), '3-5'), ({'min': 3}, (3, 4, 5, 6), 'at least 3'), ({'max': 5}, (0, 2, 3, 4, 5), 'at most 5'),
    ({'min': 3, 'max': 3}, (3,), 3), ({'count': 3}, (3,), 3), ({'count': 0}, (0,), 0), ({'max': 0}, (0,), 'at most 0'), ({}, (2, 3, 4, 5, 6), 'at least 1')])
@pytest.mark.parametrize('found', [0, 2, 3, 4, 5, 6])
def test_a_range_of_expected_words(rule, right, expected, found):
    r = Report({'expectedWords': [{'word': 'Total', **rule}]})
    r.file('a.mp3', 'ok', 90.0, 'Total ' * found)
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
