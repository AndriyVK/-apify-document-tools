"""Searchable PDF: text under the page at every rotation, the source page kept, all scripts. No Tesseract needed."""
import io

import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

from src.ocr import _ink_lines, _spread
from src.searchable import SearchablePdf

W, H = 1000, 1400
WORD = ('Накладна', 100, 200, 300, 50)      # top left corner of the page


def _scan(turn=0):
    img = Image.new('RGB', (W, H), 'white')
    ImageDraw.Draw(img).rectangle((100, 200, 400, 250), fill='black')
    return img.rotate(turn, expand=True) if turn else img


def _place(data, page=0):
    """Text of a page, its ink in parts of the page as it is seen, the page itself."""
    page = pdfium.PdfDocument(data)[page]
    text = page.get_textpage()
    text.count_rects()
    img = page.render(scale=1).to_pil().convert('L')
    ink = img.point(lambda v: 255 if v < 100 else 0).getbbox()
    w, h = page.get_size()
    return text.get_text_range().strip(), [round(v / s, 2) for v, s in zip(ink, (w, h, w, h))], page


@pytest.mark.parametrize('rotate', [0, 90, 180, 270])       # /Rotate of the source page
@pytest.mark.parametrize('upright', [0, 90, 180, 270])      # turned by auto-rotate
def test_pdf_pages_at_every_rotation(tmp_path, rotate, upright):
    buf, path = io.BytesIO(), tmp_path / 'scan.pdf'
    _scan((rotate + upright) % 360).save(buf, 'PDF', resolution=120)
    writer = PdfWriter()
    page = writer.add_page(PdfReader(buf).pages[0])
    page.rotate(rotate)
    writer.write(path)
    pdf = SearchablePdf(str(path), 'pdf')
    pdf.add(1, _scan(), upright, [WORD])
    text, ink, page = _place(pdf.save())
    assert text == 'Накладна' and page.get_rotation() == (rotate + upright) % 360
    assert ink == pytest.approx([0.1, 0.14, 0.4, 0.18], abs=0.02)        # the page is seen upright
    # the middle of the black box holds the word
    layer = page.get_textpage()
    layer.count_rects()
    left, bottom, right, top = layer.get_rect(0)
    w, h = page.get_size()
    x, y = (left + right) / 2, (bottom + top) / 2
    seen = {0: (x, h - y), 90: (y, x), 180: (w - x, y), 270: (w - y, h - x)}[page.get_rotation()]
    assert (seen[0] / w, seen[1] / h) == pytest.approx((0.25, 0.16), abs=0.03)


def test_images_and_own_jpeg(tmp_path):
    f = tmp_path / 'a.jpg'
    _scan().save(f, quality=90, dpi=(200, 200))
    pdf = SearchablePdf(str(f), 'image', 'Рахунок')
    pdf.add(1, Image.open(f), 0, [WORD])
    data = pdf.save()
    assert f.read_bytes() in data and _place(data)[0] == 'Накладна'        # the JPEG is inside unchanged
    page = pdfium.PdfDocument(data)[0]
    assert page.get_size() == pytest.approx((360, 504), abs=1) and len(data) < f.stat().st_size + 20000
    for mode in ('1', 'L', 'P', 'RGBA', 'CMYK'):
        pdf = SearchablePdf('x.png', 'pdf-no-file' if mode == 'none' else 'image')
        pdf._own_jpeg = lambda *a: None
        pdf.add(1, _scan().convert(mode), 0, [WORD])
        assert _place(pdf.save())[0] == 'Накладна', mode


def test_page_with_its_own_text_stays(tmp_path):
    first = SearchablePdf('x', 'image')
    first._own_jpeg = lambda *a: None
    first.add(1, _scan(), 0, [WORD])
    f = tmp_path / 't.pdf'
    f.write_bytes(first.save())
    pdf = SearchablePdf(str(f), 'pdf')
    pdf.add(1, _scan(), 0, [('Other', 100, 200, 300, 50)], own_text=100)
    assert _place(pdf.save())[0] == 'Накладна'


def test_damaged_pdf_becomes_images(tmp_path):
    f = tmp_path / 'bad.pdf'
    f.write_bytes(b'%PDF-1.4 broken')
    pdf = SearchablePdf(str(f), 'pdf')
    pdf.add(1, _scan(), 0, [WORD])
    assert _place(pdf.save())[0] == 'Накладна'


def test_all_scripts():
    words = ['Größe', 'ціна', 'مرحبا', 'שלום', '中文', '한국어', 'हिन्दी']
    pdf = SearchablePdf('x', 'image')
    pdf._own_jpeg = lambda *a: None
    pdf.add(1, _scan(), 0, [(w, 100, 100 + i * 90, 200, 40) for i, w in enumerate(words)])
    text = _place(pdf.save())[0]
    assert all(w in text for w in words)


def test_lines_of_a_cell():
    cell = Image.new('L', (300, 120), 255)
    draw = ImageDraw.Draw(cell)
    for y, n in ((20, 10), (70, 5)):
        for i in range(n):
            draw.rectangle((10 + i * 20, y, 24 + i * 20, y + 24), fill=0)
    lines = _ink_lines(cell)
    assert [(b[0], b[1]) for b in lines] == [(10, 20), (10, 70)]
    assert [t for t, *_ in _spread(['Шпалери', 'вінілові', 'білі'], lines)] == ['Шпалери вінілові', 'білі']
    assert len(_ink_lines(Image.new('L', (100, 40), 255))) == 1
