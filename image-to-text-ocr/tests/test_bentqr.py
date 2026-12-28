"""QR codes on bent and crumpled paper. No Tesseract needed."""
import cv2
import numpy as np
import pytest
import zxingcpp
from PIL import Image

from src.barcodes import read_codes
from src.bentqr import read_bent
from src.ocr import even_light, is_photo

TEXT = 'https://cabinet.tax.gov.ua/cashregs/check?date=20261228&time=1435&id=36993&sm=87.40&fn=3001200000'


def paper(text=TEXT, bend=0.0, fold=False, size=300):
    """A code on a sheet that is bent in waves and folded once, with a shadow, as a phone sees it."""
    code = np.array(zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=8, add_quiet_zones=False))
    code = cv2.resize(code, (size * 2, size * 2), interpolation=cv2.INTER_AREA)
    sheet = np.full((size * 4, size * 4), 238, np.uint8)
    sheet[size:size * 3, size:size * 3] = np.where(code > 127, 238, 45)
    y, x = np.mgrid[0:size * 4, 0:size * 4].astype(np.float32)
    module = size * 2 / 41
    dx = bend * module * np.sin(x / size * 1.9 + 0.5) + bend * module * 0.6 * np.sin(y / size * 2.3)
    dy = bend * module * np.sin(y / size * 1.7 + 1.0) + bend * module * 0.6 * np.cos(x / size * 2.1)
    light = 1 - 0.35 * x / x.max()
    if fold:
        d = (x + 0.6 * y) / 1.166 - 1.9 * size
        dx += 0.05 * np.abs(d)
        light = light - 0.3 * np.exp(-(d / module) ** 2)
    view = cv2.remap(sheet, x + dx, y + dy, cv2.INTER_LINEAR, borderValue=238) * light
    view = cv2.resize(view, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    return Image.fromarray((view + np.random.default_rng(1).normal(0, 3, view.shape)).clip(0, 255).astype(np.uint8))


@pytest.mark.parametrize('bend,fold', [(0.5, False), (0.8, False), (0.6, True)])
def test_bent_paper(bend, fold):
    found = read_codes(paper(bend=bend, fold=fold))
    assert [c['text'] for c in found] == [TEXT]
    x, y, w, h = found[0]['bbox']
    assert 200 < w < 420 and 200 < h < 420 and 80 < x < 220 and 80 < y < 220


def test_the_usual_decoder_needs_help():
    assert not zxingcpp.read_barcodes(paper(bend=0.8)) and read_bent(paper(bend=0.8))[0]['text'] == TEXT


@pytest.mark.parametrize('corner', [(0, 1), (1, 0)])
def test_a_corner_is_missing(corner):
    view = np.array(paper(bend=0.3))
    x, y = 150 + corner[0] * 250, 150 + corner[1] * 250         # the upper right or the lower left mark
    view[y - 12:y + 62, x - 12:x + 62] = 215
    assert [c['text'] for c in read_bent(Image.fromarray(view))] == [TEXT]


def test_a_code_that_was_read_is_not_searched_again():
    flat = paper()
    box = read_codes(flat)[0]['bbox']
    assert read_bent(flat, [box]) == [] and len(read_codes(flat)) == 1


def test_no_code_no_result():
    rng = np.random.default_rng(3)
    page = Image.fromarray(rng.integers(0, 255, (900, 700), dtype=np.uint8))
    text = np.full((900, 700), 235, np.uint8)
    for i in range(25):
        cv2.putText(text, 'OOO DDD BBB 8800 QOQ', (20, 30 + i * 34), cv2.FONT_HERSHEY_SIMPLEX, 1, 30, 2)
    for img in (page, Image.fromarray(text), Image.new('L', (20, 20), 255), Image.new('RGB', (400, 300), 'white')):
        assert read_bent(img) == []


def test_even_light():
    page = np.full((600, 600), 240.0) * np.linspace(1, 0.3, 600)[None]
    page[100:500:40, :] *= 0.3
    seen = np.asarray(even_light(Image.fromarray(page.astype(np.uint8))))
    assert seen[80, 10] > 220 and seen[80, 590] > 220 and seen[100, 10] < 90 and seen[100, 590] < 90


def test_photo_or_scan():
    scan = np.full((1400, 1000), 246, np.uint8)
    scan[100:1300:30, 100:900] = 20
    assert not is_photo(Image.fromarray(scan))
    assert is_photo(Image.fromarray((scan * np.linspace(1, 0.6, 1000)[None]).astype(np.uint8)))
    table = np.full((1400, 1000), 90, np.uint8)
    table[200:1200, 300:700] = 240
    assert is_photo(Image.fromarray(table)) and not is_photo(Image.new('RGB', (50, 50), 'white'))
