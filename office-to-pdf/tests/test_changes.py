"""Tracked changes, linked fields and a contents field that starts in its heading; files without them stay byte for byte."""
import subprocess
import zipfile

import pytest

from src.changes import HIDDEN, SHOWN, may_have_changes
from src.convert import _prepare, _soffice, convert_all

from tests.test_rows import NS, RELS, TYPES

REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
KIND = 'application/vnd.openxmlformats-officedocument.wordprocessingml'
BY = 'w:id="1" w:author="Editor" w:date="2026-12-01T10:00:00Z"'


def run(t):
    return f'<w:r><w:t xml:space="preserve">{t}</w:t></w:r>'


def gone(t):
    return f'<w:del {BY}><w:r><w:delText xml:space="preserve">{t}</w:delText></w:r></w:del>'


def new(t):
    return f'<w:ins {BY}>{run(t)}</w:ins>'


def par(x, props=''):
    return f'<w:p>{props}{x}</w:p>'


def row(x, mark=''):
    return f'<w:tr><w:trPr>{mark}</w:trPr><w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr>{par(x)}</w:tc></w:tr>'


EDITED = (par(run('Total ') + gone('OLD100') + new('NEW200') + run(' EUR'))
          + par(gone('GONEPARA'), f'<w:pPr><w:rPr><w:del {BY}/></w:rPr></w:pPr>')
          + '<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid>' + row(run('Row one')) + row(gone('GONEROW'), f'<w:del {BY}/>')
          + row(new('Added row'), f'<w:ins {BY}/>') + '</w:tbl>'
          + par(f'<w:moveFrom {BY}>{run("MOVED")}</w:moveFrom>' + run('here')) + par(run('there ') + f'<w:moveTo {BY}>{run("MOVED")}</w:moveTo>'))


def docx(path, body, settings='', extra=None):
    types, links = TYPES, ''
    files = dict(extra or {})
    if settings:
        types = types.replace('</Types>', f'<Override PartName="/word/settings.xml" ContentType="{KIND}.settings+xml"/></Types>')
        links = f'<Relationship Id="r1" Type="{REL}/settings" Target="settings.xml"/>'
        files['word/settings.xml'] = settings
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', types)
        z.writestr('_rels/.rels', RELS if not extra else RELS.replace('</Relationships>', '<Relationship Id="r9" Type="http://schemas.openxmlformats'
                   '.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'))
        z.writestr('word/document.xml', f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {NS}><w:body>{body}</w:body></w:document>')
        if links:
            z.writestr('word/_rels/document.xml.rels', f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{links}</Relationships>')
        for name, data in files.items():
            z.writestr(name, data)
    return str(path)


def printed(path, ext, tmp, **kw):
    notes = {}
    pdf = convert_all([(path, ext)], str(tmp / 'out'), notes=notes, **kw)[path]
    return subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True, text=True, check=True).stdout, notes[path]


SETTINGS = ['', f'<w:settings {NS}><w:zoom w:percent="100"/></w:settings>', f'<w:settings {NS}/>',
            f'<w:settings {NS}><w:revisionView w:insDel="1"/><w:trackRevisions/></w:settings>']


@pytest.mark.parametrize('settings', SETTINGS)
def test_final_text_is_printed(tmp_path, settings):
    text, notes = printed(docx(tmp_path / 'a.docx', EDITED, settings), '.docx', tmp_path)
    assert 'Total NEW200 EUR' in text and 'Added row' in text and 'there MOVED' in text and text.count('MOVED') == 1
    assert 'OLD100' not in text and 'GONE' not in text and notes == [HIDDEN]


@pytest.mark.parametrize('settings', ['', f'<w:settings {NS}><w:revisionView w:insDel="0"/></w:settings>'])
def test_changes_are_printed_on_request(tmp_path, settings):
    text, notes = printed(docx(tmp_path / 'a.docx', EDITED, settings), '.docx', tmp_path, show_changes=True)
    assert 'OLD100' in text and 'NEW200' in text and 'GONEROW' in text and notes == [SHOWN]


@pytest.mark.parametrize('kind', ['doc', 'rtf', 'odt'])
def test_other_formats(tmp_path, kind):
    _soffice([docx(tmp_path / 'a.docx', EDITED)], kind, str(tmp_path / 'src'))
    path = str(tmp_path / 'src' / f'a.{kind}')
    text, notes = printed(path, '.' + kind, tmp_path)
    assert 'NEW200' in text and 'OLD100' not in text and 'GONE' not in text and notes == [HIDDEN]
    text, notes = printed(path, '.' + kind, tmp_path, show_changes=True)
    assert 'NEW200' in text and 'OLD100' in text and notes == [SHOWN]


@pytest.mark.parametrize('kind', ['docx', 'doc', 'rtf', 'odt'])
def test_a_file_without_changes_is_not_touched(tmp_path, kind):
    path = docx(tmp_path / 'a.docx', par(run('Plain text')), SETTINGS[1])
    if kind != 'docx':
        _soffice([path], kind, str(tmp_path / 'src'))
        path = str(tmp_path / 'src' / f'a.{kind}')
    before = open(path, 'rb').read()
    assert _prepare(path, '.' + kind) == [] and open(path, 'rb').read() == before and not may_have_changes(path, '.' + kind)


CORE = ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{}</dc:title></cp:coreProperties>')


def field(kind='<w:text/>'):
    return par(run('Tender ') + '<w:sdt><w:sdtPr><w:dataBinding w:prefixMappings="xmlns:ns0=\'http://purl.org/dc/elements/1.1/\' xmlns:ns1=\''
               'http://schemas.openxmlformats.org/package/2006/metadata/core-properties\' " w:xpath="/ns1:coreProperties[1]/ns0:title[1]" '
               f'w:storeItemID="{{6C3C8BC8-F283-45AE-878A-BAB7291924A1}}"/>{kind}</w:sdtPr><w:sdtContent>{run("255-24")}</w:sdtContent></w:sdt>')


@pytest.mark.parametrize('title,kind,count', [('Lift service', '<w:text/>', 1), ('255-24', '<w:text/>', 0), ('', '<w:text/>', 0),
                                              ('Lift service', '<w:text/><w:showingPlcHdr/>', 0)])
def test_a_linked_field_with_two_values_is_named(tmp_path, title, kind, count):
    path = docx(tmp_path / 'a.docx', field(kind) * 3, extra={'docProps/core.xml': CORE.format(title)})
    before = open(path, 'rb').read()
    text, notes = printed(path, '.docx', tmp_path)
    assert len(notes) == count and open(path, 'rb').read() == before
    if count:
        assert '"255-24"' in notes[0] and '"Lift service"' in notes[0] and text.count('Lift service') == 3


def contents(heading, first=''):
    def mark(kind):
        return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'
    start = mark('begin') + '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" </w:instrText></w:r>' + mark('separate')
    return (par(run('Cover')) + par((run(heading) if heading else '') + start + first, '<w:pPr><w:pageBreakBefore/></w:pPr>')
            + par(run('Chapter one 5'), '<w:pPr><w:pageBreakBefore/></w:pPr>') + par(run('Chapter two 8')) + par(mark('end')) + par(run('Text')))


def test_the_heading_of_the_contents_stays_whole(tmp_path):
    path = docx(tmp_path / 'a.docx', contents('Table of Contents'))
    text, notes = printed(path, '.docx', tmp_path)
    assert 'Table of Contents' in text and 'Chapter one 5' in text and text.count('\f') == 3 and notes == []
    data = zipfile.ZipFile(path).read('word/document.xml').decode()     # the field starts in the paragraph of the first entry
    heading = data[data.index('Table of Contents'):]
    assert heading.index('</w:p>') < heading.index('"begin"') < heading.index('"separate"') < heading.index('Chapter one')
    assert data.count('<w:p>') == data.count('</w:p>') == contents('Table of Contents').count('<w:p>')


@pytest.mark.parametrize('heading,first', [('', ''), ('Contents', run('Chapter zero 1'))])
def test_other_contents_are_not_touched(tmp_path, heading, first):
    path = docx(tmp_path / 'a.docx', contents(heading, first))
    before = open(path, 'rb').read()
    _prepare(path, '.docx')
    assert open(path, 'rb').read() == before
