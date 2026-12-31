"""Arabic letters that DejaVu Sans lacks: such files are found in every format and printed in one Arabic font, the others as before."""
import os
import subprocess
import zipfile

import pytest

from src import convert as c
from src.letters import FONTS, rare_arabic

from tests.test_changes import docx, par, run

PLAIN = 'السلام عليكم ورحمة الله، پښتو فارسی 123'
VERSE = 'قُلۡ بِفَضۡلِ ٱللَّهِ وَبِرَحۡمَتِهِۦ فَبِذَٰلِكَ'
RARE = [VERSE, 'محمد \ufdfa قال', 'آهي ۽ سٺو', 'یہ ہمارے شہر']
only = pytest.mark.skipif(not os.path.exists(FONTS), reason='needs the font settings of the image')


def zipped(path, name, data):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)


@pytest.mark.parametrize('text', [PLAIN, 'Hello, Привіт, 你好 \ufb01', *RARE])
def test_found_in_every_format(tmp_path, text):
    want, p = text in RARE, str(tmp_path / 'f')
    codes = [ord(x) for x in text]
    for ext, data in (('.txt', text.encode()), ('.txt', text.encode('utf-16')), ('.txt', b'\xfe\xff' + text.encode('utf-16-be')),
                      ('.html', ''.join(f'&#{n};' for n in codes).encode()), ('.html', ''.join(f'&#x{n:X};' for n in codes).encode()),
                      ('.rtf', b'{\\rtf1 ' + ''.join(f'\\u{n - 65536 if n > 32767 else n}?' for n in codes).encode() + b'}'),
                      ('.doc', b'\xd0\xcf\x11\xe0' + os.urandom(0) + bytes(600) + f' {text} \r'.encode('utf-16-le') + bytes(600))):
        with open(p, 'wb') as f:
            f.write(data)
        assert rare_arabic(p, ext) is want, (ext, text)
    for ext, name in (('.docx', 'word/document.xml'), ('.odt', 'content.xml'), ('.xlsx', 'xl/sharedStrings.xml'), ('.pptx', 'ppt/slides/slide1.xml')):
        zipped(p, name, f'<a>{"x" * (1 << 20)}{text}</a>')
        assert rare_arabic(p, ext) is want, ext
    zipped(p, 'xl/sharedStrings.bin', bytes(99) + f' {text} \r'.encode('utf-16-le'))
    assert rare_arabic(p, '.xlsb') is want


def test_letter_on_the_border_of_blocks(tmp_path):
    for shift in range(-3, 3):
        p = tmp_path / 'f.txt'
        p.write_bytes(b'x' * ((1 << 20) + shift) + VERSE[:4].encode() + b'x' * 50)
        assert rare_arabic(str(p), '.txt')


def test_pictures_are_not_read(tmp_path):
    assert not rare_arabic(str(tmp_path / 'none.png'), '.png')


@only
def test_one_font_and_the_others_as_before(tmp_path):
    a = docx(tmp_path / 'a.docx', par(run(PLAIN)) + ''.join(par(run(t)) for t in RARE))
    b = docx(tmp_path / 'b.docx', par(run(PLAIN)))
    got = c.convert_all([(a, '.docx'), (b, '.docx')], str(tmp_path / 'out'))
    fonts = {p: subprocess.run(['pdffonts', got[p]], capture_output=True, text=True, check=True).stdout for p in (a, b)}
    assert 'NotoNaskhArabic' in fonts[a] and 'DejaVuSans' not in fonts[a] and 'Kufi' not in fonts[a]
    assert 'DejaVuSans' in fonts[b] and 'Naskh' not in fonts[b]
