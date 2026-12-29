"""Pages in the result: report per page, pages of RAG chunks, blank scans. Needs reportlab, no Tesseract."""
import numpy as np
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src import convert as conv
from src.columns import HYPHEN, join_words
from src.contrast import few, is_text, look, stronger
from src.pages import add_pages, page_starts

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


def _pale(ink=225, lines=30, noise=0, specks=0, through=False):
    """An A4 sheet at 300 dpi on paper 250: pale lines of text, specks, or the other side showing through."""
    img = Image.new('L', (2480, 3508), 250)
    draw, rng = ImageDraw.Draw(img), np.random.default_rng(3)
    for y in range(lines):
        for x in range(60):
            draw.rectangle((250 + x * 32, 300 + y * 90, 250 + x * 32 + 5, 332 + y * 90), fill=ink)
            draw.rectangle((250 + x * 32, 314 + y * 90, 268 + x * 32, 319 + y * 90), fill=ink)
    for x, y in rng.integers(200, 2300, (specks, 2)):
        draw.ellipse((x, y, x + 4, y + 4), fill=120)
    if through:
        draw.rectangle((300, 300, 2100, 3000), fill=246)
    if noise:
        a = np.asarray(img) + rng.normal(0, noise, (img.height, img.width))
        img = Image.fromarray(a.clip(0, 255).astype('uint8'))
    return img


def test_blank_scan():
    assert look(_sheet()) == look(_sheet(noise=10)) == 'blank'
    assert look(_sheet(text=True)) == look(_sheet(text=True, noise=10)) == 'ink'
    assert look(Image.new('L', (600, 800), 20)) == 'ink'      # a dark photo


def test_pale_text_is_not_a_blank_sheet():
    assert look(_pale()) == look(_pale(lines=1)) == 'faint' and look(_pale(ink=205, noise=8)) != 'blank'
    for blank in (_pale(lines=0), _pale(lines=0, noise=8), _pale(lines=0, specks=40), _pale(lines=0, through=True)):
        assert look(blank) == 'blank'
    shade = Image.fromarray(np.tile(np.linspace(255, 200, 2480), (3508, 1)).astype('uint8'))
    assert look(shade) == 'blank'
    assert np.asarray(stronger(_pale())).min() < 60 and np.median(np.asarray(stronger(_pale()))) > 240


def test_pale_page_is_read_with_more_contrast_or_named(tmp_path, monkeypatch):
    f = tmp_path / 'pale.pdf'
    _pale().save(f, 'PDF', resolution=300)
    def once(img, langs, check=None, *_):
        return 'Текст, який ледве видно на копії' if np.asarray(img.convert('L')).min() < 100 else ''
    monkeypatch.setattr(conv, '_ocr_once', once)
    for conf, expected in ((90, (0, 1, 0)), (20, (1, 0, 1))):       # text; paper grain read as letters
        monkeypatch.setattr(conv, '_tesseract_data', lambda img, langs, c=conf: {
            'text': ['Текст', 'який', 'ледве', 'видно'], 'conf': [c] * 4})
        # the sheet has strokes like letters, not words: the reading of single places is told the same answer
        monkeypatch.setattr(conv, '_read_block', lambda crop, langs, c=conf: {'text': ['Текст', 'який'], 'conf': [c] * 2})
        r = conv.convert(str(f), '.pdf')
        assert (r.page_count, r.ocr_pages, len(r.warnings)) == expected and ('ледве' in r.markdown) == (conf == 90)


def test_second_look_only_for_text():
    data = {'text': ['Rechnung', 'Nummer', 'vom', '12'], 'conf': [91, 88, 72, 95]}
    assert is_text(data) and is_text(data, 'x1') and not is_text(data, 'Rechnung Nummer')
    assert not is_text({'text': ['abc'] * 30, 'conf': [22] * 30}) and not is_text({'text': [], 'conf': []})
    assert few('') and few('x 1') and not few('The warehouse in Lviv received')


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
    monkeypatch.setattr(conv, '_ocr_image', lambda img, langs, check=None, faint=False, *_: calls.append(1) or 'x1')
    f = tmp_path / 'mixed.pdf'
    _pdf(f)
    r = conv.convert(str(f), '.pdf')
    assert [(p['page'], p['source']) for p in r.pages] == [(1, 'text'), (2, 'text'), (3, 'ocr'), (4, 'blank')]
    assert len(calls) == 1 and (r.page_count, r.ocr_pages) == (3, 1)     # the blank sheet is not an OCR page
    assert r.pages[3]['characters'] == 0 and all(set(p) - {'confidence'} == {'page', 'source', 'characters'} for p in r.pages)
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
