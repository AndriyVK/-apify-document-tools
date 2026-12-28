"""Blank sheets as scanners and phones give them, and pages that must not be taken for blank."""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.contrast import look
from src.ocr import judge, ocr


def picture(a):
    return Image.fromarray(np.clip(a, 0, 255).astype('uint8'))


def test_shadow_and_dark_edge_are_blank():
    rng = np.random.default_rng(3)
    y, x = np.mgrid[0:1400, 0:1000]
    assert look(picture(235 - 60 * (x / 1000) * (y / 1400) + rng.normal(0, 4, (1400, 1000)))) == 'blank'
    page = np.full((1400, 1000), 240.0)
    page[:, :14] = 40
    assert look(picture(page)) == 'blank'


def test_noise_and_patterns_are_not_blank():
    y, x = np.mgrid[0:1400, 0:1000]
    assert look(picture(np.random.default_rng(3).normal(128, 60, (1000, 800)))) == 'ink'
    assert look(picture(np.where((x // 40 + y // 70) % 2, 60, 200))) == 'ink'


def shaded(draw=None, ink=60.0, blur=0.0):
    """A sheet with a shadow and grain; `draw(d, font)` puts something on it."""
    mask = Image.new('L', (1000, 1400), 0)
    if draw:
        draw(ImageDraw.Draw(mask), ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 26))
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
    y, x = np.mgrid[0:1400, 0:1000]
    grain = np.random.default_rng(6).normal(0, 4, (1400, 1000))
    return picture(235 - 60 * (x / 1000) * (y / 1400) - np.asarray(mask, float) / 255 * ink + grain)


def lines(d, font):
    for i in range(18):
        d.text((90, 120 + i * 60), f'Stock record {1000 + i} box door', fill=255, font=font)


def test_pale_lines_out_of_focus_are_not_blank():
    img = shaded(lines, 30, 5)
    assert look(img) != 'blank' and judge(img, ocr(img, 'eng')) == 'unread'
    assert look(shaded()) == 'blank'


def test_one_word_on_a_page():
    for ink in (150, 25):
        img = shaded(lambda d, f: d.text((400, 650), 'Approved', fill=255, font=f), ink)
        res = ocr(img, 'eng')
        assert res['text'] == 'Approved' and judge(img, res) == 'ok'
        x, y, w, h = res['lines'][0]['bbox']
        assert 380 < x < 410 and 640 < y < 665 and 110 < w < 160 and 15 < h < 45
    curve = [(300 + i * 8, 1100 + int(60 * np.sin(i / 2.3) * np.cos(i / 5))) for i in range(50)]
    img = shaded(lambda d, f: d.line(curve, fill=255, width=4), 150)
    assert judge(img, ocr(img, 'eng')) == 'unread'          # a signature gives no words
