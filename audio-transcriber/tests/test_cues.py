"""Short subtitle lines: nothing lost, nothing doubled, cut at punctuation, times in order and taken from the words."""
import random

from src.cues import short_cues, split_text

LONG = ('Think about hundreds of square miles where we have different assets, and mobility systems play a key role. '
        'They carry people, tools and samples.')


def test_text_is_whole_and_short():
    parts = split_text(LONG, 42)
    assert ' '.join(parts) == LONG and all(len(p) <= 42 for p in parts) and len(parts) <= 5
    assert any(p.endswith('.') for p in parts[:-1])            # the end of a sentence ends a line
    assert split_text('One, two and three words here today', 20)[0] == 'One, two and three' or len(split_text('One, two and three words here today', 20)) == 2
    assert split_text('Donaudampfschifffahrtsgesellschaft', 10) == ['Donaudampfschifffahrtsgesellschaft']
    assert split_text('  ', 20) == [] and split_text('Short.', 20) == ['Short.']


def test_numbers_and_languages_without_spaces():
    assert all('1,240' in p or '1,2' not in p for p in split_text('It received 1,240 pallets of building materials in all', 20))
    text = '\u4eca\u5929\u5929\u6c14\u5f88\u597d\uff0c\u6211\u4eec\u53bb\u516c\u56ed\u6563\u6b65\u3002\u7136\u540e\u56de\u5bb6\u5403\u996d\uff0c\u770b\u7535\u5f71\u3002'
    parts = split_text(text, 12)
    assert ''.join(parts) == text and all(len(p) <= 12 for p in parts) and all(p[0] not in '\uff0c\u3002' for p in parts)


def test_times_from_words_and_in_proportion():
    seg = {'start': 10.0, 'end': 20.0, 'text': 'one two three four five six'}
    words = [{'word': w, 'start': 10 + t, 'end': 10.5 + t} for w, t in zip(seg['text'].split(), (0, 1, 2, 7, 8, 9))]
    cues = short_cues([seg], 14, words)
    assert [c['text'] for c in cues] == ['one two three', 'four five six'] and cues[0]['end'] == cues[1]['start'] == 17.0
    cues = short_cues([seg], 14)
    assert (cues[0]['start'], cues[-1]['end']) == (10.0, 20.0) and 14.5 < cues[1]['start'] < 15.5
    assert short_cues([seg], 0) == [seg] and short_cues([seg], 100) == [seg]


def test_random_texts():
    rng = random.Random(3)
    for _ in range(300):
        text = ' '.join(''.join(rng.choice('abcdef') for _ in range(rng.randint(1, 12))) + rng.choice(['', '', '', ',', '.']) for _ in range(rng.randint(1, 60)))
        limit, seg = rng.randint(12, 80), {'start': 5.0, 'end': 5.0 + rng.random() * 20, 'text': text}
        cues = short_cues([seg], limit)
        assert ' '.join(c['text'] for c in cues) == text and all(len(c['text']) <= max(limit, 13) for c in cues)
        assert all(a['end'] == b['start'] and a['start'] <= a['end'] for a, b in zip(cues, cues[1:]))


def test_a_line_does_not_end_on_a_short_word():
    parts = split_text('sure every detail is right, and it goes through a lot of tests before the flight', 42)
    assert not any(p.split()[-1] in ('and', 'a', 'of', 'the', 'it') for p in parts), parts
