"""Searchable PDF: the pages as they were, with the recognized text as an invisible layer over them. A PDF keeps its own
pages (nothing is rendered again), an image becomes a page. One PDF per source file."""
from __future__ import annotations

import glob
import io
import unicodedata

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.generic import (ArrayObject, ContentStream, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject,
                           TextStringObject)

A4_LONG = 842.0
OWN_TEXT = 20        # a page with this many characters of its own already can be searched
_TO_UNICODE = b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def /CMapType 2 def
1 begincodespacerange <0000> <FFFF> endcodespacerange
1 beginbfrange <0000> <FFFF> <0000> endbfrange
endcmap CMapName currentdict /CMap defineresource pop end end"""


def _stream(data: bytes, **keys) -> DecodedStreamObject:
    s = DecodedStreamObject()
    s.set_data(data)
    for k, v in keys.items():
        s[NameObject('/' + k)] = v
    return s


def _is_rtl(word: str) -> bool:
    return any(unicodedata.bidirectional(ch) in ('R', 'AL') for ch in word)


def _hex(word: str) -> tuple[str, int]:
    """The word as UTF-16 codes. Right-to-left words are written from the left end, as they stand on the page."""
    word = ''.join(ch for ch in word if ch.isprintable())
    if _is_rtl(word):
        word = word[::-1]
    raw = word.encode('utf-16-be')
    return raw.hex(), len(raw) // 2


def text_layer(words: list[tuple[str, float, float, float, float]], height: float, scale: float) -> bytes:
    """Page content with invisible words. A word is (text, x, y, width, height) in pixels from the top left corner,
    `height` is the page in pixels, `scale` turns pixels into points."""
    out = ['BT 3 Tr']
    for text, x, y, w, h in words:
        code, n = _hex(text)
        if not n or w <= 0 or h <= 0:
            continue
        size = max(h * scale, 1.0)
        stretch = w * scale / (n * 0.5 * size) * 100       # every glyph of the font is half an em wide
        out.append(f'/Focr {size:.2f} Tf {stretch:.2f} Tz 1 0 0 1 {x * scale:.2f} {(height - y - h * 0.8) * scale:.2f} Tm '
                   f'<{code}0020> Tj')
    out.append('ET')
    return '\n'.join(out).encode('ascii')


_SHOW = (b'Tj', b'TJ', b"'", b'"')


def _without_hidden(owner, content, pdf, mode: int = 0, depth: int = 0) -> tuple[bytes, DictionaryObject, int, int]:
    """Content of a page or a form without its invisible text (render mode 3, the way OCR programs write it):
    (new content, resources for it, characters dropped, characters of visible text left)."""
    n = NameObject
    resources = DictionaryObject(owner['/Resources'].get_object()) if '/Resources' in owner else DictionaryObject()
    forms = DictionaryObject(resources['/XObject'].get_object()) if '/XObject' in resources else DictionaryObject()
    stream, kept, stack, hidden, seen = ContentStream(content, pdf), [], [], 0, 0
    for args, op in stream.operations:
        if op == b'q':
            stack.append(mode)
        elif op == b'Q' and stack:
            mode = stack.pop()
        elif op == b'Tr' and args:
            mode = int(args[0])
        elif op in _SHOW and args:
            parts = args[0] if op == b'TJ' else args[-1:]
            size = sum(len(p) for p in parts if isinstance(p, (str, bytes)))
            if mode == 3:
                hidden += size
                if op in (b"'", b'"'):
                    kept.append(([], b'T*'))
                continue
            seen += size
        elif op == b'Do' and args and args[0] in forms and depth < 5:
            form = forms[args[0]].get_object()
            if form.get('/Subtype') == '/Form':
                data, inner, h, s = _without_hidden(form, form, pdf, mode, depth + 1)
                hidden, seen = hidden + h, seen + s
                if h:
                    new = _stream(data, **{k[1:]: v for k, v in form.items()
                                           if k not in ('/Filter', '/DecodeParms', '/Length', '/Resources')})
                    new[n('/Resources')] = inner
                    name = n(f'/Fclean{len(forms)}')
                    forms[name] = pdf._add_object(new)
                    args = [name]
        kept.append((args, op))
    stream.operations = kept
    if forms:
        resources[n('/XObject')] = forms
    return stream.get_data(), resources, hidden, seen


def _visible_boxes(page, turn: int, width: float, height: float, scale: float) -> list[tuple]:
    """Places of the text that is left on a page, in pixels of the page as it is seen: (left, top, right, bottom)."""
    one, buf = PdfWriter(), io.BytesIO()
    one.add_page(page)
    one.write(buf)
    pdf = pdfium.PdfDocument(buf.getvalue())
    try:
        text = pdf[0].get_textpage()
        left, bottom = float(page.cropbox.left), float(page.cropbox.bottom)
        out = []
        for i in range(text.count_rects()):
            x0, y0, x1, y1 = text.get_rect(i)
            corners = []
            for x, y in ((x0 - left, y0 - bottom), (x1 - left, y1 - bottom)):
                corners.append({0: (x, height - y), 90: (y, x), 180: (width - x, y), 270: (height - y, width - x)}[turn])
            (ax, ay), (bx, by) = corners
            out.append(tuple(v / scale for v in (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))))
        return out
    finally:
        pdf.close()


def _outside(words, boxes) -> list:
    """Words that do not lie on text the page shows already (a library's stamp must not come twice)."""
    def on_text(word):
        _, x, y, w, h = word
        cx, cy = x + w / 2, y + h / 2
        return any(x0 <= cx <= x1 and y0 - h / 4 <= cy <= y1 + h / 4 for x0, y0, x1, y1 in boxes)
    return [word for word in words if not on_text(word)]


class SearchablePdf:
    def __init__(self, path: str, kind: str, title: str = '', replace: bool = False):
        """`replace`: the invisible text that a page already has gives way to the text that was recognized now."""
        self.path, self.kind, self.replace = path, kind, replace
        self.writer = PdfWriter()
        self.pages = 0
        self._font = None
        self._reader = None
        if title:
            self.writer.add_metadata({'/Title': title})
        if kind == 'pdf':
            try:
                self._reader = PdfReader(path)
                if self._reader.is_encrypted:
                    self._reader.decrypt('')
                len(self._reader.pages)
            except Exception:  # noqa: BLE001 - PDFium opens more damaged files than pypdf: their pages go in as images
                self._reader = None

    def _font_ref(self):
        """The font of Tesseract's own PDFs: one empty glyph for every character of every language."""
        if self._font is not None:
            return self._font
        add = self.writer._add_object
        n = NameObject
        descriptor = DictionaryObject({
            n('/Type'): n('/FontDescriptor'), n('/FontName'): n('/GlyphLessFont'), n('/Flags'): NumberObject(5),
            n('/FontBBox'): ArrayObject([NumberObject(v) for v in (0, 0, 500, 1000)]), n('/ItalicAngle'): NumberObject(0),
            n('/Ascent'): NumberObject(1000), n('/Descent'): NumberObject(-1), n('/CapHeight'): NumberObject(1000),
            n('/StemV'): NumberObject(80)})
        files = glob.glob('/usr/share/tesseract-ocr/*/tessdata/pdf.ttf') + glob.glob('/usr/share/tessdata/pdf.ttf')
        if files:
            ttf = open(files[0], 'rb').read()
            descriptor[n('/FontFile2')] = add(_stream(ttf, Length1=NumberObject(len(ttf))).flate_encode())
        cid = DictionaryObject({
            n('/Type'): n('/Font'), n('/Subtype'): n('/CIDFontType2'), n('/BaseFont'): n('/GlyphLessFont'),
            n('/CIDToGIDMap'): add(_stream(b'\x00\x01' * 65536).flate_encode()), n('/DW'): NumberObject(500),
            n('/CIDSystemInfo'): DictionaryObject({n('/Registry'): TextStringObject('Adobe'),
                                                  n('/Ordering'): TextStringObject('Identity'),
                                                  n('/Supplement'): NumberObject(0)}),
            n('/FontDescriptor'): add(descriptor)})
        self._font = add(DictionaryObject({
            n('/Type'): n('/Font'), n('/Subtype'): n('/Type0'), n('/BaseFont'): n('/GlyphLessFont'),
            n('/Encoding'): n('/Identity-H'), n('/DescendantFonts'): ArrayObject([add(cid)]),
            n('/ToUnicode'): add(_stream(_TO_UNICODE).flate_encode())}))
        return self._font

    def add(self, number: int, img: Image.Image, rotated: int, words, own_text: int = 0) -> None:
        """Page `number` (from 1) of the source. `img` is the page as it was recognized, already turned upright by
        `rotated` degrees clockwise. `own_text`: characters in the text layer that the PDF page already has."""
        page = None
        if self._reader is not None:
            try:
                page = self._pdf_page(number, img, rotated, words, own_text)
            except Exception:  # noqa: BLE001 - an odd page goes in as an image
                page = None
        if page is None:
            self._image_page(number, img, rotated, words)
        self.pages += 1

    def _pdf_page(self, number, img, rotated, words, own_text):
        source = self._reader.pages[number - 1]
        turn = (int(source.get('/Rotate') or 0) + rotated) % 360
        page = self.writer.add_page(source)
        page[NameObject('/Rotate')] = NumberObject(turn)
        if own_text >= OWN_TEXT and not (self.replace and words and self._drop_hidden(page)):
            return page
        replaced = own_text >= OWN_TEXT
        box = page.cropbox
        w, h = float(box.width), float(box.height)
        shown_w, shown_h = (h, w) if turn % 180 else (w, h)
        scale = shown_w / img.width
        if replaced:
            words = _outside(words, _visible_boxes(page, turn, w, h, scale))
        layer = text_layer(words, img.height, scale)
        # from the page as it is seen to its own unturned coordinates
        matrix = {0: (1, 0, 0, 1, 0, 0), 90: (0, 1, -1, 0, w, 0), 180: (-1, 0, 0, -1, w, h),
                  270: (0, -1, 1, 0, 0, h)}[turn]
        over = PageObject.create_blank_page(self.writer, shown_w, shown_h)
        self._put(over, layer)
        page.merge_transformed_page(over, Transformation(matrix).translate(float(box.left), float(box.bottom)),
                                    expand=False)
        return page

    def _drop_hidden(self, page) -> bool:
        """Removes the old invisible layer. A page whose text is mostly visible is a real text page: left as it is."""
        content = page.get_contents()
        if content is None:
            return False
        try:
            data, resources, hidden, seen = _without_hidden(page, content, self.writer)
        except Exception:  # noqa: BLE001 - content that pypdf cannot take apart keeps its old layer
            return False
        if not hidden or seen > hidden * 0.2:       # a stamp such as 'Downloaded from' may stay
            return False
        page[NameObject('/Resources')] = resources
        page[NameObject('/Contents')] = self.writer._add_object(_stream(data).flate_encode())
        return True

    def _put(self, page, layer: bytes, before: bytes = b'', image=None) -> None:
        n = NameObject
        resources = DictionaryObject({n('/Font'): DictionaryObject({n('/Focr'): self._font_ref()})})
        if image is not None:
            resources[n('/XObject')] = DictionaryObject({n('/Im0'): image})
        page[n('/Resources')] = resources
        page[n('/Contents')] = self.writer._add_object(_stream(before + layer).flate_encode())

    def _image_page(self, number, img, rotated, words) -> None:
        n = NameObject
        dpi = img.info.get('dpi', (0, 0))[0] if isinstance(img.info.get('dpi'), tuple) else 0
        scale = 72 / float(dpi) if 100 <= float(dpi or 0) <= 1200 else A4_LONG / max(img.size)
        data = self._own_jpeg(img, rotated)
        if data is None:
            flat = img
            if img.mode in ('RGBA', 'LA', 'P', 'PA'):
                rgba = img.convert('RGBA')
                flat = Image.new('RGB', img.size, 'white')
                flat.paste(rgba, mask=rgba.split()[-1])
            flat = flat.convert('L' if flat.mode in ('1', 'L', 'I;16', 'I', 'F') else 'RGB')
            buf = io.BytesIO()
            flat.save(buf, 'JPEG', quality=88, optimize=True)
            data, mode = buf.getvalue(), flat.mode
        else:
            mode = img.mode
        xobject = _stream(data, Type=n('/XObject'), Subtype=n('/Image'), Width=NumberObject(img.width),
                          Height=NumberObject(img.height), BitsPerComponent=NumberObject(8), Filter=n('/DCTDecode'),
                          ColorSpace=n('/DeviceGray' if mode == 'L' else '/DeviceRGB'))
        w, h = img.width * scale, img.height * scale
        page = self.writer.add_blank_page(w, h)
        self._put(page, text_layer(words, img.height, scale), f'q {w:.2f} 0 0 {h:.2f} 0 0 cm /Im0 Do Q\n'.encode(),
                  self.writer._add_object(xobject))
        page[n('/MediaBox')] = ArrayObject([FloatObject(v) for v in (0, 0, round(w, 2), round(h, 2))])

    def _own_jpeg(self, img, rotated) -> bytes | None:
        """The bytes of a JPEG file that needs no turning go into the PDF unchanged: no loss, no growth."""
        if self.kind == 'pdf' or rotated or img.mode not in ('L', 'RGB'):
            return None
        with Image.open(self.path) as im:
            if im.format != 'JPEG' or im.getexif().get(0x0112, 1) != 1 or im.size != img.size or im.mode != img.mode:
                return None
        with open(self.path, 'rb') as f:
            return f.read()

    def save(self) -> bytes:
        buf = io.BytesIO()
        self.writer.write(buf)
        return buf.getvalue()
