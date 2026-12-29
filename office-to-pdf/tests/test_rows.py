"""Rows of a Word table with a fixed height too small for their text keep the text in the PDF; other files are not touched."""
import subprocess
import zipfile

import pytest

from src.convert import _prepare, convert_all
from src.docx_rows import free_rows

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TYPES = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType='
         '"application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override '
         'PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type='
        '"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def docx(path, height, rule='exact', pad=210, text='Processor speed'):
    rows = ''.join(f'<w:tr><w:trPr><w:trHeight w:val="{height}" w:hRule="{rule}"/></w:trPr><w:tc><w:tcPr><w:tcW w:w="5000" w:type="dxa"/>'
                   f'<w:tcMar><w:top w:w="{pad}" w:type="dxa"/><w:bottom w:w="{pad}" w:type="dxa"/></w:tcMar></w:tcPr><w:p><w:r><w:t>'
                   f'{text and text + " " + str(i)}</w:t></w:r></w:p></w:tc></w:tr>' for i in range(4))
    body = f'<w:document {NS}><w:body><w:p><w:r><w:t>Before the table</w:t></w:r></w:p><w:tbl><w:tblPr/>{rows}</w:tbl><w:p/></w:body></w:document>'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', TYPES)
        z.writestr('_rels/.rels', RELS)
        z.writestr('word/document.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + body)
    return str(path)


def test_text_of_low_rows_is_in_the_pdf(tmp_path):
    path = docx(tmp_path / 'a.docx', 419)
    pdf = convert_all([(path, '.docx')], str(tmp_path))[path]
    text = subprocess.run(['pdftotext', pdf, '-'], capture_output=True, text=True).stdout
    assert 'Before the table' in text and text.count('Processor speed') == 4


@pytest.mark.parametrize('height,rule,pad,text', [(900, 'exact', 210, 'Fits'), (419, 'atLeast', 210, 'Grows'), (100, 'exact', 40, ''),
                                                  (300, 'exact', 0, 'No margins')])
def test_other_rows_are_not_touched(tmp_path, height, rule, pad, text):
    path = docx(tmp_path / 'b.docx', height, rule, pad, text)
    before = open(path, 'rb').read()
    _prepare(path, '.docx')
    assert open(path, 'rb').read() == before


def test_only_the_attribute_changes_and_odd_files_stay(tmp_path):
    path = docx(tmp_path / 'c.docx', 419)
    old = zipfile.ZipFile(path).read('word/document.xml')
    assert free_rows(path, str(tmp_path / 'd.docx')) == 4
    new = zipfile.ZipFile(tmp_path / 'd.docx')
    assert new.read('word/document.xml') == old.replace(b'"exact"', b'"atLeast"') and new.testzip() is None
    bad = tmp_path / 'bad.docx'
    bad.write_bytes(b'PK not a zip')
    _prepare(str(bad), '.docx')
    assert bad.read_bytes() == b'PK not a zip' and not (tmp_path / 'bad.docx.fixed').exists()
