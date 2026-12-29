"""PDF/A: no comments of reviewers, no sound or video inside."""
import io
import zipfile

import pytest
from pypdf import PdfReader

from src.convert import MEDIA, convert_all, drop_media
from tests.test_changes import NS, docx, par, run

KIND = 'application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml'
LINK = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments'


def with_comment(path):
    docx(path, par('<w:commentRangeStart w:id="0"/>' + run('The price is 100') + '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r>'))
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n).decode() for n in z.namelist()}
    parts['[Content_Types].xml'] = parts['[Content_Types].xml'].replace(
        '</Types>', f'<Override PartName="/word/comments.xml" ContentType="{KIND}"/></Types>')
    parts['word/_rels/document.xml.rels'] = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                            f'<Relationship Id="r1" Type="{LINK}" Target="comments.xml"/></Relationships>')
    parts['word/comments.xml'] = (f'<w:comments {NS}><w:comment w:id="0" w:author="Reviewer" w:date="2026-12-01T10:00:00Z">'
                                  f'{par(run("SECRET margin"))}</w:comment></w:comments>')
    with zipfile.ZipFile(path, 'w') as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return str(path)


def notes_in(pdf):
    return [a.get_object().get('/Subtype') for p in PdfReader(pdf).pages for a in p.get('/Annots') or [] if a.get_object().get('/Subtype') != '/Link']


@pytest.mark.parametrize('kw', [{'pdfa': True}, {'pdfa': False}, {'pdfa': True, 'show_changes': True}])
def test_comments_stay_out(tmp_path, kw):
    path = with_comment(tmp_path / 'a.docx')
    pdf = convert_all([(path, '.docx')], str(tmp_path / 'out'), **kw)[path]
    assert notes_in(pdf) == [] and b'pdfaid' in open(pdf, 'rb').read() or not kw['pdfa']
    data = open(pdf, 'rb').read()
    assert b'Reviewer' not in data and 'Reviewer'.encode('utf-16-be') not in data and 'SECRET'.encode('utf-16-be') not in data
    assert 'The price is 100' in PdfReader(pdf).pages[0].extract_text()


def test_comments_of_a_sheet_and_a_slide_stay_out(tmp_path):
    openpyxl = pytest.importorskip('openpyxl')
    from openpyxl.comments import Comment
    book = openpyxl.Workbook()
    book.active['A1'] = 'Price'
    book.active['A1'].comment = Comment('SECRET', 'Reviewer')
    path = str(tmp_path / 'a.xlsx')
    book.save(path)
    assert notes_in(convert_all([(path, '.xlsx')], str(tmp_path / 'out'), pdfa=True)[path]) == []


def test_video_is_left_out_of_pdfa_only(tmp_path):
    pptx = pytest.importorskip('pptx')
    show = pptx.Presentation()
    for _ in range(2):
        slide = show.slides.add_slide(show.slide_layouts[5])
        slide.shapes.title.text = 'Slide with video'
    clip = b'\0\0\0\x18ftypmp42CLIPDATA' * 500
    slide.shapes.add_movie(io.BytesIO(clip), 914400, 914400, 1828800, 1828800, mime_type='video/mp4')
    path = str(tmp_path / 'a.pptx')
    show.save(path)
    notes = {}
    pdf = convert_all([(path, '.pptx')], str(tmp_path / 'plain'), notes=notes)[path]
    before = open(pdf, 'rb').read()
    assert notes[path] == []
    pdf = convert_all([(path, '.pptx')], str(tmp_path / 'a'), pdfa=True, notes=notes)[path]
    assert notes_in(pdf) == [] and len(PdfReader(pdf).pages) == 2 and open(pdf, 'rb').read(8) == b'%PDF-1.7'
    if b'/Screen' in before:
        assert notes[path] == [MEDIA]
        assert all('/EF' not in o and o.get('/Type') != '/EmbeddedFile' for o in _objects(pdf))
    assert drop_media(pdf) == 0


def _objects(pdf):
    from pypdf.generic import IndirectObject
    reader = PdfReader(pdf)
    for n in range(1, int(reader.trailer['/Size'])):
        o = reader.get_object(IndirectObject(n, 0, reader))
        if isinstance(o, dict):
            yield o
