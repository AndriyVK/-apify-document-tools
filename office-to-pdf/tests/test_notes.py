"""Own text in place of the line above the footnotes: LibreOffice leaves it out, the document gets a warning."""
import subprocess
import zipfile

import pytest

from src.convert import convert_all
from src.notes import LOST, LOST_NEXT, lost_separators

from tests.test_changes import KIND, REL
from tests.test_rows import NS, RELS, TYPES


def docx(path, kind, special, notes=True):
    part = f'{kind}s'
    body = '<w:p><w:r><w:t>Body text</w:t></w:r>' + (f'<w:r><w:{kind}Reference w:id="2"/></w:r>' if notes else '') + '</w:p>'
    own = ''.join(f'<w:{kind} w:type="{k}" w:id="{i}"><w:p><w:r>{x}</w:r></w:p></w:{kind}>' for i, (k, x) in enumerate(special, -1))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', TYPES.replace('</Types>', f'<Override PartName="/word/{part}.xml" ContentType="{KIND}.{part}+xml"/></Types>'))
        z.writestr('_rels/.rels', RELS)
        z.writestr('word/document.xml', f'<w:document {NS}><w:body>{body}</w:body></w:document>')
        z.writestr('word/_rels/document.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="r1" Type="{REL}/{part}" Target="{part}.xml"/></Relationships>')
        z.writestr(f'word/{part}.xml', f'<w:{part} {NS}>{own}<w:{kind} w:id="2"><w:p><w:r><w:t>The note</w:t></w:r></w:p></w:{kind}></w:{part}>')
    return str(path)


@pytest.mark.parametrize('kind', ['footnote', 'endnote'])
def test_own_text_is_named(tmp_path, kind):
    path = docx(tmp_path / 'a.docx', kind, [('separator', '<w:t>=== Remarks ===</w:t>'), ('continuationSeparator', '<w:t>=== Remarks ===</w:t>')])
    notes = {}
    pdf = convert_all([(path, '.docx')], str(tmp_path / 'out'), notes=notes)[path]
    text = subprocess.run(['pdftotext', pdf, '-'], capture_output=True, text=True, check=True).stdout
    assert 'The note' in text and 'Remarks' not in text       # when LibreOffice learns to print it, the warning must go
    assert notes[path] == [LOST.format(kind, '=== Remarks ===')]


@pytest.mark.parametrize('special, notes', [([('separator', '<w:separator/>')], True), ([('separator', '<w:t>________</w:t>')], True),
                                            ([('separator', '<w:t>Remarks</w:t>')], False)])
def test_a_line_is_not_named(tmp_path, special, notes):
    assert lost_separators(docx(tmp_path / 'a.docx', 'footnote', special, notes)) == []


@pytest.mark.parametrize('kind', ['footnote', 'endnote'])
def test_note_that_goes_on_to_the_next_page(tmp_path, kind):
    own = [('separator', '<w:separator/>'), ('continuationSeparator', '<w:t>GOES ON</w:t>'), ('continuationNotice', '<w:t>SEE NEXT</w:t>')]
    path, notes = docx(tmp_path / 'a.docx', kind, own), {}
    long = '</w:t></w:r></w:p><w:p><w:r><w:t>'.join(['The note'] + [f'Line {i}' for i in range(90)])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n).decode() for n in z.namelist()}
    with zipfile.ZipFile(path, 'w') as z:
        for n, t in parts.items():
            z.writestr(n, t.replace('The note', long))
    pdf = convert_all([(path, '.docx')], str(tmp_path / 'out'), notes=notes)[path]
    pages = subprocess.run(['pdftotext', pdf, '-'], capture_output=True, text=True, check=True).stdout.split('\f')
    assert 'Line 1\n' in pages[0] + pages[1] and 'Line 89' not in pages[0] and any('Line 89' in p for p in pages[1:])
    assert not any('GOES ON' in p or 'SEE NEXT' in p for p in pages)
    assert notes[path] == [LOST_NEXT.format(kind, 'GOES ON'), LOST_NEXT.format(kind, 'SEE NEXT')]
