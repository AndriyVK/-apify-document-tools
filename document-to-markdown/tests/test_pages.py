"""Pages in the result: report per page, pages of RAG chunks, blank scans. Needs reportlab, no Tesseract."""
import numpy as np
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src import convert as conv
from src.columns import HYPHEN, join_words
from src.pages import add_pages, is_blank, page_starts

W, H = A4


def _sheet(text=False, noise=0):
    img = Image.new('L', (1240, 1754), 236)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 14, 1754), fill=30)        # the dark edge of a scanner
    if text:
        for i in range(12):
            draw.rectangle((150 + i * 30, 300, 168 + i * 30, 330), fill=20)
    if noise:
        dots = np.random.default_rng(1).normal(0, noise, (img.height, img.width))
        img = Image.fromarray((np.asarray(img) + dots).clip(0, 255).astype('uint8'))
    return img


def test_blank_scan():
    assert is_blank(_sheet()) and is_blank(_sheet(noise=10))
    assert not is_blank(_sheet(text=True)) and not is_blank(_sheet(text=True, noise=10))
    assert not is_blank(Image.new('L', (600, 800), 20))      # a dark photo


def _pdf(path):
    c = canvas.Canvas(str(path), pagesize=A4)
    for page, word in enumerate(('First', 'Second'), 1):
        for i in range(30):
            c.drawString(60, H - 80 - i * 15, f'{word} page, sentence {i} about the goods of supplier number {page}{i}.')
        c.showPage()
    for img in (_sheet(text=True), _sheet()):
        c.drawImage(ImageReader(img.convert('RGB')), 0, 0, W, H)
        c.showPage()
    c.save()


def test_report_and_chunk_pages(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(conv, '_ocr_image', lambda img, langs, check=None: calls.append(1) or 'x1')
    f = tmp_path / 'mixed.pdf'
    _pdf(f)
    r = conv.convert(str(f), '.pdf')
    assert [(p['page'], p['source']) for p in r.pages] == [(1, 'text'), (2, 'text'), (3, 'ocr'), (4, 'text')]
    assert len(calls) == 1 and (r.page_count, r.ocr_pages) == (3, 1)     # the blank sheet is not an OCR page
    assert r.pages[3]['characters'] == 0 and all(set(p) == {'page', 'source', 'characters'} for p in r.pages)
    assert any(w.startswith('page(s) 3 have pictures') for w in r.warnings)
    chunks = add_pages(conv.chunk_markdown(r.markdown, 500), r.markdown, r.starts)
    for c in chunks:
        assert ('First' in c['text']) == (c['page'] == 1) and c['page'] <= c['pageEnd'] <= 3
    r = conv.convert(str(f), '.pdf', page_range='2')
    assert add_pages(conv.chunk_markdown(r.markdown, 500), r.markdown, r.starts)[0]['page'] == 2


def test_starts_survive_changes():
    md = 'Intro of the paper about translation of texts.\n\nThe second page begins here with other words.\n'
    pages = [(1, 'Header 1\nIntro of the paper about trans-lation of texts.'), (2, ''),
             (3, 'The second page begins here with other words.')]
    assert page_starts(md, pages)[-1] == (md.index('The second'), 3)
    assert add_pages([{'text': 'a'}], 'a', []) == [{'text': 'a'}]       # not a PDF: no pages


def test_line_end_after_a_slash():
    assert join_words(f'the answer/-{HYPHEN} context pair') == 'the answer/context pair'


def test_inline_fraction(tmp_path):
    f = tmp_path / 'f.pdf'
    c = canvas.Canvas(str(f), pagesize=A4)
    c.setFont('Helvetica', 11)
    for i in range(20):
        c.drawString(60, H - 80 - i * 24, 'Some words of the text before and after the formula.')
    y = H - 80 - 20 * 24
    c.drawString(60, y, 'The score is F =')
    c.drawString(172, y, ', where V is a number.')
    c.setLineWidth(0.4)
    c.line(152, y + 3, 168, y + 3)
    c.setFont('Helvetica', 7)
    c.drawString(154, y + 5, '|V|')
    c.drawString(154, y - 4, '|S|')
    c.save()
    assert 'F = |V|/|S|' in conv.convert(str(f), '.pdf', ocr_mode='never').markdown
