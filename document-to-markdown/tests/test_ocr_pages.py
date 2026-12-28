"""Scanned pages: confidence, blank sheets, pictures without text. Negative control: no words where there are none."""
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from src.convert import convert
from src.pages import badly_read

FONT = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 40)
LINES = ['Quarterly supply report', 'Warehouse number seven', 'Pallets received 1240', 'Checked by the manager']


def page(lines=()):
    img = Image.new('RGB', (1240, 1754), 'white')
    draw = ImageDraw.Draw(img)
    for n, line in enumerate(lines):
        draw.text((130, 200 + n * 100), line, 'black', FONT)
    return img


def scan(tmp_path, *pages):
    path = tmp_path / 'scan.pdf'
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=150)
    return convert(str(path), '.pdf', ocr_languages='eng')


def test_confidence_blank_and_known_text(tmp_path):
    res = scan(tmp_path, page(LINES), page(), page(LINES[:2]))
    assert [p['source'] for p in res.pages] == ['ocr', 'blank', 'ocr']
    assert res.pages[0]['confidence'] > 80 and res.pages[2]['confidence'] > 80 and 'confidence' not in res.pages[1]
    words = lambda t: sorted(re.findall(r'\w+', t.lower()))      # noqa: E731
    assert words(res.markdown) == words(' '.join(LINES + LINES[:2])) and not res.warnings


def test_noise_gives_no_words(tmp_path):
    noise = Image.fromarray(np.random.default_rng(2).integers(0, 255, (1754, 1240, 3), 'uint8'))
    res = scan(tmp_path, noise)
    assert not re.search(r'[^\W\d_]{4,}', res.markdown)


def test_low_confidence_is_named():
    pages = [{'page': 1, 'confidence': 91.0}, {'page': 2, 'confidence': 48.2}, {'page': 3}, {'page': 4, 'confidence': None}]
    assert badly_read(pages).startswith('page(s) 2 (48.2) were') and badly_read(pages[:1]) is None


def test_a_pale_stamp_is_read_and_a_signature_is_not(tmp_path):
    stamp, sign, both = page(), page(), page(LINES)
    ImageDraw.Draw(stamp).text((700, 1500), 'RECEIVED', (205, 205, 205), FONT)
    ImageDraw.Draw(sign).line([(300 + i * 8, 1100 + int(60 * np.sin(i / 2.3) * np.cos(i / 5))) for i in range(50)], (90, 90, 90), 4)
    ImageDraw.Draw(both).text((700, 1500), 'RECEIVED', (205, 205, 205), FONT)
    res = scan(tmp_path, stamp, sign, both)
    assert res.markdown.count('RECEIVED') >= 1 and res.markdown.startswith('RECEIVED') and res.pages[0]['confidence'] > 70
    assert res.pages[1]['characters'] == 0 and all(line in res.markdown for line in LINES)
