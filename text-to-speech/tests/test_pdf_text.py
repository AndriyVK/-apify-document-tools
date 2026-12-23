from src.pdf_text import _line


def test_punctuation_written_after_the_words():
    chars = [(c, i * 5.0, i * 5.0 + 5, 11.0) for i, c in enumerate('так  добре') if c not in ' ']
    text, _, _ = _line(chars[:3] + chars[3:] + [('.', 50.0, 52.0, 11.0), (',', 15.0, 17.0, 11.0)])
    assert text == 'так, добре.'


def test_line_in_order_stays():
    chars = [(c, i * 5.0, i * 5.0 + 5, 11.0) for i, c in enumerate('All in order.')]
    assert _line(chars)[0] == 'All in order.'
