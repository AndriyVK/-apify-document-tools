"""Blank sheets as scanners and phones give them, and pages that must not be taken for blank."""
import numpy as np
import pytesseract
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.contrast import look, marked_area, only_there
from src.ocr import judge, ocr, rotation_hint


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


def paper(rows, stamp=None, noise=0.0, ink=245, base=255):
    img = Image.new('L', (1000, 1400), base)
    d, font = ImageDraw.Draw(img), ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 26)
    for i in range(rows):
        d.text((80, 80 + i * 60), f'Stock record number {1000 + i} red box', fill=ink, font=font)
    if stamp:
        d.text((600, 1300), stamp, fill=60, font=font)
    return picture(np.asarray(img, float) + np.random.default_rng(4).normal(0, noise, (1400, 1000)))


def test_a_stamp_does_not_hide_pale_lines():
    img = paper(20, 'RECEIVED')
    assert not only_there(img, marked_area(img))
    res = ocr(img, 'eng')
    assert res['text'].count('Stock') == 20 and 'RECEIVED' in res['text']
    img = paper(1, 'RECEIVED', 8, 222, 240)
    assert not only_there(img, marked_area(img))


def test_an_empty_sheet_is_read_once(monkeypatch):
    calls = []
    read = pytesseract.image_to_data
    monkeypatch.setattr(pytesseract, 'image_to_data', lambda img, **k: calls.append(img.size) or read(img, **k))
    monkeypatch.setattr(pytesseract, 'image_to_osd', lambda *a, **k: calls.append('osd') or {})
    for img, most in ((paper(0, None, 8, base=240), 1), (paper(0, 'RECEIVED', 8, base=240), 2)):
        calls.clear()
        res = ocr(img, 'eng')
        rotation_hint(img, res)
        assert len([c for c in calls if c == img.size or c == 'osd']) == 1 and len(calls) <= most
        assert judge(img, res) == ('ok' if 'RECEIVED' in res['text'] else 'blank') and '_look' not in res


@pytest.mark.parametrize('text, top', [('14', 15), ('114', 15), ('7', 15), ('14', 13), ('14', 20)])
def test_a_lone_page_number_is_not_a_blank_sheet(text, top):
    page = Image.new('RGB', (1654, 2339), (250,) * 3)
    ImageDraw.Draw(page).text((827, 2339 - round(top / 25.4 * 200)), text, fill=(40,) * 3, anchor='mb',
                              font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf', 33))
    grain = Image.effect_noise(page.size, 50).convert('RGB')
    assert look(Image.blend(page, grain, .12)) != 'blank'
    assert look(Image.blend(Image.new('RGB', page.size, (250,) * 3), grain, .12)) == 'blank'
