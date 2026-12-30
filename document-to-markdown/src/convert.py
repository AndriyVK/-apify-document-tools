"""Document -> Markdown conversion core (no Apify dependencies, testable locally).

PDF: pdfplumber text and tables, headings from font size; pages without a text layer go to Tesseract OCR.
Office/HTML/text: markitdown. Legacy formats (doc, xls, ppt, odt, rtf, ...): LibreOffice first.
Images: Tesseract OCR.
"""
from __future__ import annotations

import os
import re
import shutil
import statistics
import subprocess
import tempfile
from dataclasses import dataclass, field

import numpy as np
import pdfplumber
import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageFilter, ImageOps

from .codes import TO_CYR, CodeCheck, fix_code_columns
from .columns import (BOLD, CAPTION, HYPHEN, SECTION, clean_chars, drop_stray_sections, heading_level, is_bold,
                      join_words, looks_like_heading, regions)
from .contrast import at_most, plain, few, is_text, look, marked_area, only_there, probe, stronger, uneven_light
from .missed import hopeless, read_missed, without_leaders
from .pages import nearly_empty, page_starts
from .ruled import is_chart, plain_tables, ruled_tables

PDF_EXT = {'.pdf'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp', '.gif'}
SHEET_EXT = {'.xlsx', '.xlsm'}
MARKITDOWN_EXT = {'.docx', '.pptx', '.html', '.htm', '.csv', '.json', '.xml', '.txt', '.md', '.epub'}
# Converted by LibreOffice first. Word-family files go through XHTML: its DOCX output loses tables for markitdown
LIBREOFFICE_TARGET = {
    '.doc': ('html:XHTML Writer File:UTF8', '.html'), '.odt': ('html:XHTML Writer File:UTF8', '.html'),
    '.rtf': ('html:XHTML Writer File:UTF8', '.html'), '.wpd': ('html:XHTML Writer File:UTF8', '.html'),
    '.dot': ('html:XHTML Writer File:UTF8', '.html'), '.dotx': ('html:XHTML Writer File:UTF8', '.html'),
    '.docm': ('html:XHTML Writer File:UTF8', '.html'),
    '.xls': ('xlsx', '.xlsx'), '.ods': ('xlsx', '.xlsx'), '.xlsb': ('xlsx', '.xlsx'),
    '.ppt': ('pptx', '.pptx'), '.odp': ('pptx', '.pptx'), '.pps': ('pptx', '.pptx'), '.ppsx': ('pptx', '.pptx'),
    '.pptm': ('pptx', '.pptx'),
}
SUPPORTED_EXT = PDF_EXT | IMAGE_EXT | SHEET_EXT | MARKITDOWN_EXT | set(LIBREOFFICE_TARGET)

# A page with fewer extracted characters than this is treated as a scan
MIN_TEXT_CHARS = 25
OCR_DPI = 300
# Tesseract's OpenMP threads only fight over the fraction of a core an Actor gets: ~25% slower than one thread
os.environ.setdefault('OMP_THREAD_LIMIT', '1')
# For non-paginated formats one billable page = this many characters of output (min 1)
CHARS_PER_PAGE = 3000


class ConversionError(Exception):
    pass


@dataclass
class Result:
    markdown: str = ''
    page_count: int = 0          # billable text pages
    ocr_pages: int = 0           # billable OCR pages
    source_pages: int | None = None
    metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)      # PDF: page number, how it was read, characters
    starts: list[tuple[int, int]] = field(default_factory=list)     # where each page begins in the Markdown
    lost: dict[int, int] = field(default_factory=dict)      # page: places that look like text and were not read
    shaky: dict[int, tuple[int, int]] = field(default_factory=dict)      # page: table cells read with doubt, all cells
    doubts: dict[int, list[str]] = field(default_factory=dict)      # page: numbers from pale lines or beside dots to be checked
    joined: dict[int, str] = field(default_factory=dict)    # pages whose first table has the columns of the one before
    checks: list[tuple] = field(default_factory=list)    # for the report: page, text, confidence, blank, something to read
    cut: str = ''       # why a part of the document was not converted


def detect_ext(path: str, name_hint: str = '', content_type: str = '') -> str:
    """Extension from the file name or, failing that, from magic bytes / content type."""
    for candidate in (name_hint, path):
        ext = os.path.splitext(candidate.split('?')[0])[1].lower()
        if ext in SUPPORTED_EXT:
            return ext
    with open(path, 'rb') as f:
        head = f.read(8)
    if head.startswith(b'%PDF'):
        return '.pdf'
    if head.startswith(b'\x89PNG'):
        return '.png'
    if head.startswith(b'\xff\xd8'):
        return '.jpg'
    if head[:4] in (b'II*\x00', b'MM\x00*'):
        return '.tiff'
    if head.startswith(b'{\\rtf'):
        return '.rtf'
    ct = content_type.split(';')[0].strip().lower()
    by_type = {
        'application/pdf': '.pdf', 'text/html': '.html', 'text/plain': '.txt', 'text/csv': '.csv',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document': '.docx',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': '.xlsx',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation': '.pptx',
        'application/msword': '.doc', 'application/vnd.ms-excel': '.xls', 'application/vnd.ms-powerpoint': '.ppt',
        'application/vnd.oasis.opendocument.text': '.odt', 'application/rtf': '.rtf',
    }
    if ct in by_type:
        return by_type[ct]
    if head.startswith(b'PK'):
        return '.docx'  # unknown zip container: markitdown sniffs the actual type
    raise ConversionError(f'unsupported file type (name {name_hint!r}, content type {content_type!r})')


ZIP_EXT = {'.docx', '.docm', '.dotx', '.xlsx', '.xlsm', '.xlsb', '.pptx', '.pptm', '.ppsx', '.odt', '.ods', '.odp',
           '.epub'}
OLE_EXT = {'.doc', '.dot', '.xls', '.ppt', '.pps'}


def check_signature(path: str, ext: str) -> None:
    """LibreOffice and markitdown read unreadable binaries as plain text; refuse them instead of charging for junk."""
    with open(path, 'rb') as f:
        head = f.read(1024)
    if ((ext in ZIP_EXT and not head.startswith(b'PK'))
            or (ext in OLE_EXT and not head.startswith((b'\xd0\xcf\x11\xe0', b'PK')))
            or (ext == '.rtf' and not head.startswith(b'{\\rtf'))
            or (ext == '.pdf' and b'%PDF' not in head)):  # a PDF header may follow a little junk
        raise ConversionError(f'not a valid {ext} file (damaged or wrong extension)')


def convert(path: str, ext: str, *, ocr_mode: str = 'auto', ocr_languages: str = 'eng',
            max_pages: int = 500, page_budget=None, password: str | None = None, page_range: str | None = None,
            remove_headers_footers: bool = False, code_alphabet: str = 'auto') -> Result:
    """page_budget(text_pages, ocr_pages) -> bool lets the caller stop before work it cannot charge for.
    password, page_range ("1-3, 5, 10-") and remove_headers_footers apply to PDFs.
    code_alphabet: alphabet of article codes in scanned tables (auto, latin, cyrillic)."""
    check_signature(path, ext)
    if ext in PDF_EXT:
        return _convert_pdf(path, ocr_mode, ocr_languages, max_pages, page_budget, password, page_range,
                            remove_headers_footers, code_alphabet)
    if ext in IMAGE_EXT:
        return _convert_image(path, ocr_languages, max_pages, code_alphabet)
    if ext in LIBREOFFICE_TARGET:
        target, new_ext = LIBREOFFICE_TARGET[ext]
        with tempfile.TemporaryDirectory() as tmp:
            converted = _libreoffice(path, target, new_ext, tmp)
            return _convert_sheet(converted) if new_ext in SHEET_EXT else _convert_markitdown(converted)
    if ext in SHEET_EXT:
        return _convert_sheet(path)
    return _convert_markitdown(path)


# ---------------------------------------------------------------- PDF

def parse_page_range(spec: str | None, total: int) -> list[int]:
    """"1-3, 5, 10-" -> 0-based page indexes in document order; empty spec -> all pages."""
    if not spec or not str(spec).strip():
        return list(range(total))
    pages: set[int] = set()
    for part in str(spec).replace(' ', '').split(','):
        if not part:
            continue
        m = re.fullmatch(r'(\d*)-(\d*)|(\d+)', part)
        if not m or part == '-':
            raise ConversionError(f'page range "{spec}" is not like "1-3, 5, 10-"')
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a = int(m.group(1) or 1)
            b = int(m.group(2) or total)
        if a < 1 or b < a:
            raise ConversionError(f'page range "{part}" is not valid')
        pages.update(range(a - 1, min(b, total)))
    return sorted(pages)


def _convert_pdf(path, ocr_mode, langs, max_pages, page_budget, password=None, page_range=None,
                 remove_hf=False, code_alphabet='auto') -> Result:
    res = Result()
    try:
        pdf = pdfplumber.open(path, password=password or '')
    except Exception as e:  # noqa: BLE001 - pdfminer raises many exception types
        if 'password' in repr(e).lower():
            raise ConversionError('the PDF is password-protected: give the password in the "password" input'
                                  if not password else 'wrong PDF password') from e
        raise ConversionError(f'cannot open PDF: {e}') from e
    with pdf:
        res.source_pages = len(pdf.pages)
        info = pdf.metadata or {}
        res.metadata = {k.lower(): str(v) for k, v in info.items() if k in ('Title', 'Author', 'Subject', 'CreationDate') and v}
        wanted = parse_page_range(page_range, len(pdf.pages))
        if page_range and not wanted:
            raise ConversionError(f'page range "{page_range}" is outside the document ({len(pdf.pages)} pages)')
        if len(wanted) > max_pages:
            res.cut = f'only the first {max_pages} of {len(wanted)} selected pages were converted'
            res.warnings.append(res.cut)
            wanted = wanted[:max_pages]
        pages = [pdf.pages[i] for i in wanted]
        if remove_hf:
            pages, removed = _crop_headers_footers(pages)
            if removed:
                res.warnings.append(f'removed {removed} repeated header/footer or page-number lines')
        cleaned = [clean_chars(p) for p in pages]
        pages = [p for p, _, _ in cleaned]
        body_size = _body_font_size(pages)
        parts, ocr_texts, unreadable, texts, check = [], [], [], False, CodeCheck(code_alphabet)
        page_texts, last_frame = [], None
        doc = None
        for idx, page, (_, sideways, unknown) in zip(wanted, pages, cleaned):
            n = idx + 1
            frames = {}
            text_md = '' if ocr_mode == 'always' else _pdf_page_markdown(page, body_size, frames)
            if same := _same_table(last_frame, frames.get('first')):
                res.joined[n] = same
            last_frame = frames.get('last')
            need_ocr = ocr_mode == 'always' or (ocr_mode == 'auto' and (
                _looks_scanned(page, text_md) or unknown > max(len(page.chars) * 3, MIN_TEXT_CHARS)))
            img, state = None, ''
            if need_ocr:
                if doc is None:
                    doc = pdfium.PdfDocument(path, password=password or None)
                img = doc[idx].render(scale=OCR_DPI / 72).to_pil()
                state = look(img)
                if state == 'blank':       # a blank sheet of a scan: nothing to recognize, not charged as OCR
                    need_ocr, text_md = False, ''
            if page_budget and not page_budget(0 if need_ocr else 1, 1 if need_ocr else 0):
                res.cut = f'stopped at page {n}: maximum charge per run reached'
                res.warnings.append(res.cut)
                break
            seen = {}
            if need_ocr:
                text_md = own = _ocr_image(img, langs, check, state == 'faint', seen)
                if remove_hf:
                    ocr_texts.append(len(parts))
                if state == 'faint' and not own.strip():       # nothing could be read: not charged as OCR
                    res.page_count += 1
                else:
                    res.ocr_pages += 1
            else:
                res.page_count += 1
                if unknown:
                    unreadable.append(n)
                if sideways:
                    text_md = sideways + '\n\n' + text_md.strip()
                own = text_md
                if parts and texts and text_md and _continues(parts[-1], text_md.strip()):
                    text_md = f'{parts.pop()} {text_md.strip()}'     # a sentence that goes on on the next page
            page_texts.append((n, own))
            blank = state == 'blank' or not need_ocr and not own.strip() and not page.chars and not page.images
            source = 'ocr' if need_ocr else 'blank' if blank else 'text'
            res.pages.append({'page': n, 'source': source, 'characters': len(own.strip()),
                              'content': need_ocr or img is None and _has_pictures(page)})
            if seen.get('lost'):
                res.lost[n] = seen['lost']
            if doubts := [*seen.get('beside', []), *seen.get('doubts', [])]:
                res.doubts[n] = doubts
            if seen.get('shaky'):
                res.shaky[n] = seen['shaky']
            if need_ocr:
                res.pages[-1]['confidence'] = seen.get('confidence') if own.strip() else None
            res.checks.append((n, own, res.pages[-1].get('confidence'), blank, res.pages[-1]['content']))
            texts = not need_ocr
            parts.append(text_md.strip())
        if doc is not None:
            doc.close()
    if len(ocr_texts) >= 2:  # scanned pages: OCR keeps line breaks, so repeated edge lines are found by text
        cleaned, removed = strip_headers_footers([parts[i] for i in ocr_texts])
        for i, text in zip(ocr_texts, cleaned):
            parts[i] = text
        if removed:
            res.warnings.append(f'removed {removed} repeated header/footer lines from scanned pages')
    res.warnings += check.warnings()
    if unreadable:
        res.warnings.append('some characters have no code in the PDF font and were left out on page(s) '
                            + ', '.join(map(str, unreadable[:20])) + (' and more' if len(unreadable) > 20 else '')
                            + '; use OCR mode "always" if you need them')
    if lost := nearly_empty(res.pages):
        res.warnings.append(lost)
    res.markdown = drop_stray_sections(join_words('\n\n'.join(p for p in parts if p))) + '\n'
    res.starts = page_starts(res.markdown, page_texts)
    return res


_PAGE_NO = re.compile(r'^(?:[-\u2013\u2014\s]*(?:page|p\.|стор\.?|сторінка|страница|стр\.?|seite|página|pagina)?\s*'
                      r'\d{1,4}(?:\s*(?:/|of|з|из|von|de)\s*\d{1,4})?[-\u2013\u2014\s]*)$', re.I)


def _hf_key(line: str) -> str:
    """Line identity for header/footer detection: digits ignored, so "Page 3" and "Page 4" match."""
    return re.sub(r'\d+', '#', re.sub(r'[*_#>`]', '', line)).strip().lower()


def _running(lines: list[str]) -> bool:
    """Lines that differ in digits only are one running header when a single number changes from page to page: 'Page 3 of 10'.
    Rows of a table that stand at the edges of pages look alike too, but several of their numbers change."""
    numbers = [re.findall(r'\d+', ln) for ln in lines]
    return sum(len(set(column)) > 1 for column in zip(*numbers)) <= 1


def _crop_headers_footers(pages, band: float = 0.12):
    """Text-layer pages: lines in the top/bottom `band` of the page that repeat on most pages (digits ignored) or are
    bare page numbers are cut off by cropping the page, so the body text below/above them is never touched."""
    info = []
    for p in pages:
        try:
            lines = p.extract_text_lines(strip=True, **TEXT_TOL)
        except Exception:  # noqa: BLE001
            lines = []
        h = float(p.height)
        info.append(([ln for ln in lines if ln['bottom'] <= h * band], [ln for ln in lines if ln['top'] >= h * (1 - band)]))
    seen: dict[str, list[str]] = {}
    for top, bottom in info:
        for k, text in {_hf_key(ln['text']): ln['text'] for ln in top + bottom}.items():
            seen.setdefault(k, []).append(text)
    counts = {k: len(texts) for k, texts in seen.items() if _running(texts)}
    need = max(2, (len(pages) + 1) // 2)

    def removable(ln):
        return (len(pages) >= 2 and counts.get(_hf_key(ln['text']), 0) >= need) or bool(_PAGE_NO.match(ln['text']))

    out, removed = [], 0
    for p, (top, bottom) in zip(pages, info):
        cut_top = max((ln['bottom'] for ln in top if removable(ln)), default=0)
        cut_bottom = min((ln['top'] for ln in bottom if removable(ln)), default=float(p.height))
        n = sum(1 for ln in top + bottom if removable(ln))
        if n:
            # keep any non-removable line that sits inside the cut zone (e.g. a title under a header) by cutting less
            keep_top = [ln['top'] for ln in top if not removable(ln) and ln['top'] < cut_top]
            keep_bottom = [ln['bottom'] for ln in bottom if not removable(ln) and ln['bottom'] > cut_bottom]
            if keep_top:
                cut_top = min(cut_top, min(keep_top))
            if keep_bottom:
                cut_bottom = max(cut_bottom, max(keep_bottom))
            p = p.crop((0, cut_top + 0.01, float(p.width), cut_bottom - 0.01), relative=False, strict=False)
            removed += n
        out.append(p)
    return out, removed


def strip_headers_footers(pages: list[str], edge: int = 2) -> tuple[list[str], int]:
    """Removes lines that repeat at the top or bottom of most pages (running headers, footers) and bare page numbers
    there. Only the first and last `edge` lines of a page are candidates, so body text is never touched."""
    split = [[ln for ln in p.split('\n')] for p in pages]
    def edges(lines):
        idx = [i for i, ln in enumerate(lines) if ln.strip()]
        return [i for i in idx[:edge] + [i for i in idx[-edge:] if i not in idx[:edge]] if not lines[i].startswith('|')]   # not a table
    seen: dict[str, list[str]] = {}
    for lines in split:
        for k, text in {_hf_key(lines[i]): lines[i] for i in edges(lines)}.items():
            seen.setdefault(k, []).append(text)
    counts = {k: len(texts) for k, texts in seen.items() if _running(texts)}
    need = max(2, (len(pages) + 1) // 2)
    removed, out = 0, []
    for lines in split:
        drop = set()
        for i in edges(lines):
            key = _hf_key(lines[i])
            if (len(pages) >= 2 and counts.get(key, 0) >= need and len(key) <= 120) or _PAGE_NO.match(lines[i].strip()):
                drop.add(i)
        removed += len(drop)
        out.append('\n'.join(ln for i, ln in enumerate(lines) if i not in drop).strip())
    return out, removed


def _looks_scanned(page, text_md: str) -> bool:
    """No text layer at all, or only a few characters on top of a page-sized image (scanner stamp, OCR'd title)."""
    if not page.chars:  # blank pages stay cheap text pages; text drawn as curves needs OCR
        return bool(page.images) or len(page.curves) + len(page.lines) > 20
    if len(text_md.strip()) >= MIN_TEXT_CHARS:
        return False
    page_area = float(page.width * page.height) or 1.0
    return any(float((im['x1'] - im['x0']) * (im['bottom'] - im['top'])) > 0.5 * page_area for im in page.images)


def _has_pictures(page) -> bool:
    """Pictures on a noticeable part of the page (not a logo or a line)."""
    area = float(page.width * page.height) or 1.0
    return any(float((im['x1'] - im['x0']) * (im['bottom'] - im['top'])) > 0.1 * area for im in page.images)


def _body_font_size(pages) -> float:
    sizes = []
    for page in pages[:20]:
        sizes.extend(round(c['size'], 1) for c in page.chars[:4000])
    return statistics.median(sizes) if sizes else 10.0


def _frame(page, table) -> dict | None:
    """What tells whether two tables on neighbouring pages are one: the borders of the columns and how the first row looks."""
    try:
        cells = [[c for c in r.cells if c] for r in table.rows]
    except Exception:  # noqa: BLE001 - a table found in another way has no cells
        return None
    if len(cells) < 2 or not cells[0]:
        return None
    x0, x1 = min(c[0] for c in cells[0]), max(c[2] for c in cells[0])
    top, bottom = min(c[1] for c in cells[0]), max(c[3] for c in cells[0])
    chars = [c for c in page.chars if x0 <= (c['x0'] + c['x1']) / 2 <= x1 and top <= (c['top'] + c['bottom']) / 2 <= bottom
             and c['text'].strip()]
    bold = bool(chars) and sum(bool(BOLD.search(c['fontname'])) for c in chars) > 0.6 * len(chars)
    return {'edges': sorted({round(v) for r in cells for c in r for v in (c[0], c[2])}), 'bold': bold}


def _same_table(before: dict | None, after: dict | None) -> str:
    """'columns': the same borders of columns on both pages; 'style': also the header of the first page is bold and the first
    row of the second is not; '' when the borders differ or are not known."""
    if not before or not after or len(before['edges']) != len(after['edges']) \
            or any(abs(a - b) > 2 for a, b in zip(before['edges'], after['edges'])):
        return ''
    return 'style' if before['bold'] and not after['bold'] else 'columns'


def _pdf_page_markdown(page, body_size: float, seen: dict | None = None) -> str:
    """Text regions between tables (top to bottom) with tables rendered as Markdown; two columns are read in turn."""
    try:
        tables = sorted(page.find_tables(TABLE_SETTINGS), key=lambda t: t.bbox[1])
    except Exception:  # noqa: BLE001
        tables = []
    try:
        words = page.extract_words(**TEXT_TOL)
        extra = ruled_tables(page, words, [t.bbox for t in tables])
        tables = sorted([t for t in tables if not any(_inside(t.bbox, e.bbox) for e in extra)] + extra,
                        key=lambda t: t.bbox[1])
        boxes = regions(page, tables, words)
        if len(boxes) == 1:      # beside another column the lines of a table cannot be told from its lines
            tables = sorted(tables + plain_tables(words, [t.bbox for t in tables]), key=lambda t: t.bbox[1])
    except Exception:  # noqa: BLE001 - an odd page is read as before, line by line
        boxes = [(0, 0, page.width, page.height, False)]
    if seen is not None and tables and len(boxes) == 1:
        seen.update(first=_frame(page, tables[0]), last=_frame(page, tables[-1]))
    bold_body = sum(1 for c in page.chars if BOLD.search(c['fontname'])) * 2 > len(page.chars)
    out = []
    for x0, top, x1, bottom, column in boxes:
        inner = [t for t in tables if len(boxes) == 1 or (x0 <= (t.bbox[0] + t.bbox[2]) / 2 <= x1
                                                          and top <= (t.bbox[1] + t.bbox[3]) / 2 <= bottom)]
        text = _box_markdown(page, x0, top, x1, bottom, inner, body_size, column, bold_body)
        if column and out and text and _continues(out[-1], text):
            text = f"{out.pop()} {text}"
        out.append(text)
    return '\n\n'.join(p for p in out if p.strip())


def _inside(a, b) -> bool:
    return a[0] >= b[0] - 5 and a[2] <= b[2] + 5 and a[1] >= b[1] - 5 and a[3] <= b[3] + 5


def _continues(before: str, after: str) -> bool:
    """A sentence that goes on at the top of the next column."""
    last, first = before.rsplit('\n\n', 1)[-1], after.split('\n\n', 1)[0]
    return not re.match(r'[#|\-]', last) and last[-1:] not in '.!?:;' and first[:1].islower()


def _box_markdown(page, x0, top, x1, end, tables, body_size, column, bold_body) -> str:
    out = []

    def text(source, y0, y1):
        if y1 - y0 >= 1:
            out.append(_region_text(source, y0, y1, body_size, x0, x1, column, bold_body))

    bands = []      # tables at the same height
    for t in tables:
        rows = t.extract(**TEXT_TOL)
        real = bool(rows) and len(rows) >= 2 and max(len(r) for r in rows) >= 2 and not is_chart(page, t.bbox)
        filled = real and any((c or '').strip() for r in rows for c in r)      # empty boxes: a diagram, blank fields
        if bands and t.bbox[1] < bands[-1][1] - 1:
            bands[-1][1] = max(bands[-1][1], t.bbox[3])
        else:
            bands.append([t.bbox[1], t.bbox[3], []])
        if filled:
            bands[-1][2].append((t.bbox, rows))
    for b_top, b_bottom, group in bands:
        text(page, top, b_top)
        boxes = [b for b, _ in group]
        # What stands beside a table, or in a frame or a chart (one-cell "tables"), is text
        text(page.filter(lambda o: o.get('object_type') != 'char' or not any(
            b[0] <= (o['x0'] + o['x1']) / 2 <= b[2] and b[1] <= (o['top'] + o['bottom']) / 2 <= b[3] for b in boxes))
            if boxes else page, max(top, b_top), b_bottom)
        out += [table_to_markdown(rows) for b, rows in group
                if not any(o is not b and _inside(b, o) and not _inside(o, b) for o in boxes)]
        top = max(top, b_bottom)
    text(page, top, end)
    return '\n\n'.join(p for p in out if p.strip())


# pdfplumber joins characters closer than x_tolerance (3 pt by default) into one word. LaTeX and other tightly set
# PDFs (arXiv papers) have word gaps under 3 pt and came out as "Thedominantsequencetransduction...". A gap relative to
# the character size keeps those spaces and changed no word on Word, LibreOffice, Chrome and form PDFs (18.12.2026).
TEXT_TOL = {'x_tolerance_ratio': 0.15}
TABLE_SETTINGS = {'text_x_tolerance_ratio': 0.15}

BROKEN = re.compile(r'[^\W\d_]-$|\w/-$')
# U+F0B7 and its neighbours are the bullets of the Symbol and Wingdings fonts (Word, LibreOffice)
BULLET = re.compile(r'^(?:[•●▪◦\-–*]\s+|[\uf0b7\uf0a7\uf0d8\uf0fc\uf076\uf0a8\uf06e]\s*)')
NUMBERED = re.compile(r'^(\d{1,3})[.)]\s+')


def _soft(text: str) -> str:
    return text + HYPHEN if BROKEN.search(text) else text


def _next_line(a, b) -> bool:
    """b follows a without extra space between them."""
    return b['top'] - a['bottom'] < (a['bottom'] - a['top']) * 0.8


def _region_text(page, top, bottom, body_size, x0=0, x1=None, column=False, bold_body=False) -> str:
    bottom = min(bottom, page.height)
    if bottom - top < 1:
        return ''
    if top > 0 or bottom < page.height:     # a line that touches the border of a table belongs to one side of it only
        page = page.filter(lambda o: o.get('object_type') != 'char' or top <= (o['top'] + o['bottom']) / 2 < bottom)
    region = page.crop((x0, max(0, top), x1 or page.width, bottom), strict=False)
    lines = region.extract_text_lines(return_chars=True, strip=True, **TEXT_TOL)
    md, para = [], []

    def flush():
        if para:
            md.append(' '.join(para))
            para.clear()

    left = statistics.median(ln['x0'] for ln in lines) if lines else 0
    usual = statistics.median(b['top'] - a['bottom'] for a, b in zip(lines, lines[1:])) if len(lines) > 4 else 0
    prev = last = heading = item = title = None
    for ln in lines:
        text = ln['text'].strip()
        if not text:
            continue
        if para and prev:   # a new paragraph: extra space above, an indent after a finished sentence, a caption
            height = prev['bottom'] - prev['top']
            if (ln['top'] - prev['bottom'] > max(height * 0.8, usual + height * 0.5) or CAPTION.match(text)
                    or height * 0.6 < ln['x0'] - left < height * 3 and para[-1][-1:] in '.!?:'):
                flush()
        prev = ln
        size = statistics.median(c['size'] for c in ln['chars']) if ln['chars'] else body_size
        level = heading_level(ln, bold_body)
        wrapped, heading, item, last_item = heading, None, None, item
        large, title = title, None
        big = 1 if size >= body_size * 1.45 else 2 if size >= body_size * 1.15 else 0
        if len(text) >= 120 or big and not looks_like_heading(ln):
            big = 0
        if big and large and abs(large[1] - size) < size * 0.03 and _next_line(last, ln) and len(md[-1]) < 180 \
                and not SECTION.match(text):
            md[-1] += ' ' + _soft(text)      # a title in several lines
        elif big:
            flush()
            md.append('#' * (level or big) + ' ' + text)
        elif level:
            flush()
            md.append('#' * level + ' ' + text)
            heading = ln if ln['x1'] - ln['x0'] > (region.width if column else page.width) * 0.6 else None
        elif wrapped and is_bold(ln) and _next_line(wrapped, ln) and len(text) < 120:
            md[-1] += ' ' + text
        elif BULLET.match(text):
            flush()
            item = ln
            md.append('- ' + _soft(BULLET.sub('', text)))
        elif NUMBERED.match(text):
            flush()
            item = ln
            md.append(_soft(NUMBERED.sub(r'\1. ', text)))
        elif last_item and _next_line(last, ln) and ln['x0'] > last_item['x0'] + size * 0.5:
            item = last_item       # the next line of a list item stands to the right of its bullet
            md[-1] += ' ' + _soft(text)
        else:
            para.append(_soft(text))
        title = (ln, size) if big else None
        last = ln
    flush()
    return '\n\n'.join(md)


def table_to_markdown(rows) -> str:
    width = max(len(r) for r in rows)
    clean = [[_cell(c) for c in list(r) + [''] * (width - len(r))] for r in rows]
    lines = ['| ' + ' | '.join(clean[0]) + ' |', '| ' + ' | '.join(['---'] * width) + ' |']
    lines += ['| ' + ' | '.join(r) + ' |' for r in clean[1:]]
    return '\n'.join(lines)


def _cell(c) -> str:
    return re.sub(r'\s+', ' ', str(c or '')).replace('|', '\\|').strip()


# ---------------------------------------------------------------- OCR

def _ocr_image(img: Image.Image, langs: str, check: CodeCheck | None = None, faint: bool = False,
               seen: dict | None = None) -> str:
    """`seen`: gets 'confidence', the average confidence of the words, 0-100."""
    seen = {} if seen is None else seen
    text = '' if faint else _ocr_once(img, langs, check, seen)
    # on a photo the first reading decides: a few lines found beside it do not replace the reading with darkened marks
    first = seen.pop('first', text)
    photo = few(first) and uneven_light(ImageOps.exif_transpose(img))
    if few(text):
        page = ImageOps.exif_transpose(img).convert('L')
        if box := marked_area(page):       # one word or a stamp on an almost empty sheet: only this place is read
            word = '' if text.strip() else _one_place(page.crop(box), langs, seen)
            if only_there(page, box):
                return text if text.strip() else word
        if not photo and hopeless(page, [box] if box else [], lambda crop: _read_block(crop, langs)):
            seen['lost'] = max(seen.get('lost', 0), 1)
            return text
    if few(text) or photo:       # pale print or coloured paper: once more with the marks darkened
        strong = stronger(ImageOps.exif_transpose(img))
        if is_text(_tesseract_data(probe(strong), langs), first):
            return _ocr_once(strong, langs, check, seen)
    return text


def _one_place(crop: Image.Image, langs: str, seen: dict | None) -> str:
    """The words Tesseract is sure of, '' when there is none of three letters and more."""
    data = _read_block(crop, langs)
    data['text'] = [t if float(c) >= 60 else '' for t, c in zip(data['text'], data['conf'])]
    if not any(float(c) >= 70 and re.search(r'[^\W_]{3,}', t) for t, c in zip(data['text'], data['conf'])):
        return ''
    _note_confidence(data, seen)
    return _data_text(data).strip()


def _read_block(crop: Image.Image, langs: str) -> dict:
    try:
        return pytesseract.image_to_data(plain(crop), lang=langs, config='--psm 6', output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e


def _add_missed(img: Image.Image, data: dict, boxes: list[tuple], langs: str, seen: dict | None, dots: list[tuple] | None = None) -> None:
    if any((t or '').strip() for t in data['text']):
        if seen is not None:
            seen['first'] = _data_text(data)
        doubts: list[str] = []
        lost = read_missed(img, data, None, boxes, lambda crop: _read_block(crop, langs), doubts, dots)
        _note_confidence(data, seen)
        if seen is not None:
            seen['lost'], seen['doubts'] = len(lost), doubts


def _note_confidence(data: dict, seen: dict | None) -> None:
    confs = [float(c) for t, c in zip(data['text'], data['conf']) if t.strip() and float(c) >= 0]
    if seen is not None and confs:
        seen['confidence'] = round(sum(confs) / len(confs), 1)


def _ocr_once(img: Image.Image, langs: str, check: CodeCheck | None = None, seen: dict | None = None) -> str:
    img = at_most(ImageOps.exif_transpose(img).convert('L'), TALLEST)
    grids = []
    try:
        if _has_rule(img):   # straightening costs ~0.5 s a page: only where a table may be
            straight = _deskew(img)
            grids = _find_grids(straight)
    except Exception:  # noqa: BLE001 - table search is an extra: on any failure fall back to plain OCR
        grids = []
    if grids:
        data = _tesseract_data(straight, langs)
        _note_confidence(data, seen)
        return _ocr_with_grids(straight, grids, langs, data, check, seen)
    data = _tesseract_data(img, langs)
    dots: list[tuple] = []
    if not few(_data_text(data)):
        img, data, dots, beside = without_leaders(img, data, lambda page, one: _tesseract_data(page, langs, 4 if one else 3))
        if seen is not None:
            seen['beside'] = beside
    _note_confidence(data, seen)
    try:
        # name ...... value is a table already; with more columns behind the dots it is searched for like any other
        values = [parts[-1] for _, parts in _dotted_lines(data, dots).values() if len(parts) > 1]
        plain_list = len(values) >= 5 and sum(' ' not in v for v in values) >= 0.8 * len(values)
        if not plain_list and (_find_borderless(data) or _may_be_sparse(data)):   # columns of words without rules: read again on the straightened page
            straight = _deskew(img)
            moved = _to_straight(data, img, straight)   # words as Tesseract split them on the page as scanned
            grids = _find_loose(moved, straight)
    except Exception:  # noqa: BLE001
        grids = []
    if grids:
        return _ocr_with_grids(straight, grids, langs, moved, check, seen)
    _add_missed(img, data, [], langs, seen, dots)
    return _fix_lookalikes(_ocr_layout(_data_text(data, dots if len(dots) >= 5 else ())), langs)


def _tesseract(img: Image.Image, langs: str, psm: int, extra: str = '') -> str:
    try:
        return pytesseract.image_to_string(plain(img), lang=langs, config=f'--psm {psm} {extra}'.strip())
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e


def _tesseract_data(img: Image.Image, langs: str, psm: int = 3) -> dict:
    try:
        return pytesseract.image_to_data(plain(img), lang=langs, config=f'--psm {psm}', output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e


def _dotted_lines(d: dict, dots: list[tuple]) -> dict[tuple, tuple[int, list[str]]]:
    """Lines with a row of dots ('Bolt ...... 810.08', 'Chapter 1 ...... 3'): their key -> the first word, the parts beside the dots."""
    lines: dict[tuple, list[int]] = {}
    for i, t in enumerate(d['text']):
        if d['level'][i] == 5 and t.strip():
            lines.setdefault((d['block_num'][i], d['par_num'][i], d['line_num'][i]), []).append(i)
    out = {}
    for key, words in lines.items():
        y = sum(d['top'][i] + d['height'][i] / 2 for i in words) / len(words)
        mids = [(x0 + x1) / 2 for x0, y0, x1, y1 in dots if y0 <= y <= y1]
        parts: dict[int, list[str]] = {}
        for i in words:
            parts.setdefault(sum(d['left'][i] + d['width'][i] / 2 > m for m in mids), []).append(d['text'][i].strip())
        if mids:
            out[key] = words[0], [' '.join(p).replace('|', '/') for _, p in sorted(parts.items())]
    return out


def _data_text(d: dict, dots: list[tuple] = ()) -> str:
    """Words of image_to_data back to text as image_to_string lays it out: a blank line between paragraphs. Lines with a row of
    dots stay apart: a table of what stood on both sides of the dots."""
    out, prev = [], None
    dotted = _dotted_lines(d, dots) if dots else {}
    prices = 2 * sum(len(parts) > 1 for _, parts in dotted.values()) >= len(dotted) > 1      # else a form to be filled in
    for i, t in enumerate(d['text']):
        if d['level'][i] != 5 or not t.strip():
            continue
        if line := dotted.get((d['block_num'][i], d['par_num'][i], d['line_num'][i])):
            if i == line[0]:
                out.append('\n\n' + ('| ' + ' | '.join(line[1]) + ' |' if len(line[1]) > 1 else f'| {line[1][0]} |  |' if prices else line[1][0]) + '\n\n')
                prev = None
            continue
        conf = float(d['conf'][i])
        if ((len(t.strip()) <= 2 and conf < 10) or (not re.search(r'[^\W_]', t) and conf < 60)
                or re.fullmatch(r'_+', t.strip())):
            continue   # a scan speck read as a short word, a stray mark or an underscore
        key = (d['block_num'][i], d['par_num'][i], d['line_num'][i])
        if key != prev and t.startswith('(') and ')' not in t and conf < 75 and not any(
                ')' in d['text'][j] for j in range(i + 1, len(d['text']))
                if (d['block_num'][j], d['par_num'][j], d['line_num'][j]) == key):
            t = t[1:]   # a speck before the first word read as an opening bracket that never closes
        if prev is not None:
            out.append('\n\n' if key[:2] != prev[:2] else '\n' if key != prev else ' ')
        out.append(t)
        prev = key
    return ''.join(out) + '\n'


# Tables without rules on scans: rows of words with wide gaps that line up in columns. Rows come from word
# positions (Tesseract may put one row's cells in different blocks), columns from the gaps shared by all rows.
BL_MIN_ROWS = 3
BL_MIN_COLS = 3


def _find_borderless(d: dict) -> list[tuple[list[int], list[int]]]:
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text'])
             if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < BL_MIN_ROWS * BL_MIN_COLS:
        return []
    hmed = statistics.median(w[3] - w[1] for w in words)
    rows = []   # [y_center_sum, count, words]
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        yc = (w[1] + w[3]) / 2
        if rows and abs(yc - rows[-1][0] / rows[-1][1]) < 0.6 * hmed:
            rows[-1][0] += yc
            rows[-1][1] += 1
            rows[-1][2].append(w)
        else:
            rows.append([yc, 1, [w]])
    gap = 0.9 * hmed
    lines = []
    for _, _, ws in rows:
        ws.sort()
        segs = [[ws[0][0], ws[0][2]]]
        for w in ws[1:]:
            if w[0] - segs[-1][1] > gap:
                segs.append([w[0], w[2]])
            else:
                segs[-1][1] = max(segs[-1][1], w[2])
        lines.append((min(w[1] for w in ws), max(w[3] for w in ws), segs))
    tables, run = [], []
    for ln in lines + [None]:
        if ln is not None and len(ln[2]) >= BL_MIN_COLS and (not run or ln[0] - run[-1][1] < 2.5 * hmed):
            run.append(ln)
            continue
        if len(run) >= BL_MIN_ROWS:
            tables.append(run)
        run = [ln] if ln is not None and len(ln[2]) >= BL_MIN_COLS else []
    grids = []
    for run in tables:
        spans = sorted([a, b] for _, _, segs in run for a, b in segs)
        cols = [spans[0]]
        for a, b in spans[1:]:
            if a - cols[-1][1] > 0.5 * hmed:
                cols.append([a, b])
            else:
                cols[-1][1] = max(cols[-1][1], b)
        if len(cols) < BL_MIN_COLS:
            continue
        pad = int(0.3 * hmed)
        xs = [cols[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(cols, cols[1:])] + [cols[-1][1] + pad]
        ys = ([run[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(run, run[1:])] + [run[-1][1] + pad])
        ys, xs = _apart(sorted(ys)), _apart(sorted(xs))      # handwriting and ornaments give rows without height
        if len(ys) > BL_MIN_ROWS and len(xs) > BL_MIN_COLS:
            grids.append((ys, xs))
    return grids


# Ruled tables on scans. Tesseract reads grid lines as '|' only on clean scans; on a noisy or skewed one the
# columns come out as separate text blocks. So the page is straightened, the grid is found from long dark
# lines, and every cell is read on its own.
GRID_DARK = 170          # pixel value below which a pixel counts as ink
GRID_MIN_ROWS = 2        # data rows + header -> at least 3 horizontal lines
GRID_MIN_COLS = 2


def _has_rule(img: Image.Image) -> bool:
    """A long horizontal dark run (any table rule; on a page skewed by up to ~3 deg it is still >= w/12)."""
    small = np.asarray(img.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.BILINEAR)) < GRID_DARK
    wide = small | np.roll(small, 1, axis=1) | np.roll(small, -1, axis=1)
    return bool(_runs(wide, max(40, small.shape[1] // 24)).any())


def _deskew(img: Image.Image) -> Image.Image:
    """Rotate by the angle (-3..3 deg) that makes text lines and rules sharpest in the row profile. A rough search on
    a small copy, then an exact one: at 0.1 deg a thin rule across the page already leaves its pixel row."""
    small = img.resize((max(1, img.width // 4), max(1, img.height // 4)), Image.BILINEAR)
    known = getattr(img, '_straightened', None)
    if known is not None:           # rules were looked for first, words without rules after that
        return known
    scores: dict[int, float] = {}

    def look_at(tenth: int) -> float:
        if tenth not in scores:
            ink = np.asarray(small.rotate(tenth / 10, resample=Image.BILINEAR, fillcolor=255)) < GRID_DARK
            prof = ink.sum(axis=1).astype(np.float64)
            scores[tenth] = float(((prof[1:] - prof[:-1]) ** 2).sum())
        return scores[tenth]

    for tenth in range(-30, 31, 2):         # every second angle, then the neighbours of the best ones
        look_at(tenth)
    for tenth in sorted(scores, key=scores.get, reverse=True)[:4]:
        for near in (tenth - 1, tenth + 1):
            if -30 <= near <= 30:
                look_at(near)
    best_angle = max(sorted(scores), key=scores.get) / 10
    exact = _exact_angle(img, best_angle)
    if abs(exact - best_angle) > 0.02 or not best_angle:
        best_angle = exact
    if abs(best_angle) < 0.03:
        img._straightened = img
        return img
    straight = img.rotate(best_angle, resample=Image.BICUBIC, fillcolor=255)
    straight.info['deskew_angle'] = best_angle
    img._straightened = straight
    return straight


def _exact_angle(img: Image.Image, rough: float) -> float:
    """The angle near `rough` to about 0.01 deg: the page is cut into vertical strips, their row profiles are shifted
    as the rotation would shift them and summed up. No image is rotated, so a straight page has no advantage."""
    ink = (np.asarray(img) < GRID_DARK).astype(np.float32)
    h, w = ink.shape
    edges = np.linspace(0, w, min(64, w) + 1).astype(int)
    strips = np.stack([ink[:, a:b].sum(axis=1) for a, b in zip(edges, edges[1:])])
    centers, ys = (edges[:-1] + edges[1:]) / 2 - w / 2, np.arange(h, dtype=np.float32)

    def score(angle: float) -> float:
        shift = np.tan(np.radians(angle)) * centers
        prof = sum(np.interp(ys + s, ys, strip) for s, strip in zip(shift, strips))
        return float((np.diff(prof) ** 2).sum())

    for step in (0.05, 0.01):
        rough = max((rough + k * step for k in range(-4, 5)), key=score)
    return round(rough, 3)


def _runs(mask: np.ndarray, length: int) -> np.ndarray:
    """Per row of a boolean mask: True where a run of >= length True values ends (window sum test)."""
    cs = np.cumsum(mask, axis=1, dtype=np.int32)
    cs = np.concatenate([np.zeros((mask.shape[0], 1), np.int32), cs], axis=1)
    return (cs[:, length:] - cs[:, :-length]) >= length


def _segments(idx: np.ndarray, gap: int = 2) -> list[tuple[int, int]]:
    """Sorted indices -> (first, last) groups of neighbours."""
    out = []
    for i in idx.tolist():
        if out and i - out[-1][1] <= gap:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


def _apart(lines: list[int], least: int = 12) -> list[int]:
    """Rules at least `least` pixels from the one before (a millimetre at 300 dpi)."""
    out = lines[:1]
    out += [v for i, v in enumerate(lines) if i and v - lines[i - 1] >= least]
    return out


def _find_grids(img: Image.Image) -> list[tuple[list[int], list[int]]]:
    """Ruled tables as (row line y's, column line x's), top to bottom. Empty when there is no full grid."""
    ink = np.asarray(img) < GRID_DARK
    h, w = ink.shape
    wide, tall = ink.copy(), ink.copy()
    for d in (1, 2):     # bridge breaks of up to 4 px in a rule
        wide |= np.roll(ink, d, axis=1) | np.roll(ink, -d, axis=1)
        tall |= np.roll(ink, d, axis=0) | np.roll(ink, -d, axis=0)
    min_h = max(80, w // 12)
    hrun = _runs(wide, min_h)
    hlines = []
    for y0, y1 in _segments(np.flatnonzero(hrun.any(axis=1))):
        if y1 - y0 > 12:     # a solid block (photo, black bar), not a rule
            continue
        xs = np.flatnonzero(hrun[y0:y1 + 1].any(axis=0))
        hlines.append(((y0 + y1) // 2, int(xs.min()), int(xs.max()) + min_h))
    grids, used = [], set()
    for i in sorted(range(len(hlines)), key=lambda k: hlines[k][1] - hlines[k][2]):   # longest rule first
        if i in used:
            continue
        y, x0, x1 = hlines[i]
        # a rule of the same table lies inside its width and spans most of it (noise can cut a rule's end)
        group = [j for j, (yy, a, b) in enumerate(hlines)
                 if j not in used and a >= x0 - 15 and b <= x1 + 15 and b - a >= 0.6 * (x1 - x0)]
        rows = sorted(hlines[j][0] for j in group)
        if len(rows) < GRID_MIN_ROWS + 1:
            continue
        top, bottom = rows[0], rows[-1]
        # column rules: ink from the top rule to the bottom one, looked for only inside the table box
        left = max(0, x0 - 15)
        box = tall[top + 3:bottom - 2, left:min(w, x1 + 15)]
        if box.shape[0] < 10:
            continue
        box = box | np.roll(box, 1, axis=1) | np.roll(box, -1, axis=1)      # a rule may lean by a pixel or two
        full = np.flatnonzero(box.mean(axis=0) >= 0.9)
        cols = [left + (c0 + c1) // 2 for c0, c1 in _segments(full) if c1 - c0 <= 12]
        if len(cols) < GRID_MIN_COLS + 1 or cols[0] > x0 + 15 or cols[-1] < x1 - 15:
            continue
        rows, cols = _apart(rows), _apart(cols)     # a chart's hatching or a double rule leaves no room for text
        if len(rows) < GRID_MIN_ROWS + 1 or len(cols) < GRID_MIN_COLS + 1:
            continue
        used.update(group)
        grids.append((rows, cols))
    return sorted(grids, key=lambda g: g[0][0])


def _to_straight(data: dict, img: Image.Image, straight: Image.Image) -> dict:
    """Words read on the page as scanned, with boxes moved to where they are on the straightened page: text
    outside tables keeps Tesseract's own reading (straightening resamples the image and can change a comma)."""
    angle = straight.info.get('deskew_angle', 0.0) if straight is not img else 0.0
    if not angle:
        return data
    a = np.radians(angle)
    cx, cy = img.width / 2, img.height / 2
    out = dict(data)
    out['left'], out['top'] = [], []
    for x, y, w, h in zip(data['left'], data['top'], data['width'], data['height']):
        xc, yc = x + w / 2 - cx, y + h / 2 - cy
        nx, ny = cx + xc * np.cos(a) + yc * np.sin(a), cy - xc * np.sin(a) + yc * np.cos(a)
        out['left'].append(int(nx - w / 2))
        out['top'].append(int(ny - h / 2))
    return out


def _find_loose(d: dict, img: Image.Image | None = None) -> list[tuple[list[int], list[int]]]:
    """Tables without rules: those with full rows and those that only the heading shows ("Name | Fact | Lack | Note"
    over rows with one or two cells filled). `img`: the straightened page, to find columns that Tesseract left out."""
    full, out = _find_borderless(d), []
    for rows, cols in _find_sparse(d):
        same = [g for g in full if g[0][0] < rows[-1] and g[0][-1] > rows[0]]
        if any(len(g[0]) >= len(rows) for g in same):
            continue
        full = [g for g in full if g not in same]
        out.append(_widen(img, rows, cols) if img is not None else (rows, cols))
    return sorted(full + out, key=lambda g: g[0][0])


def _word_rows(words, tolerance: float):
    """Lines of words as (top, bottom, parts far from each other) and the usual height of a word. A column of row
    numbers is often read as one line turned on its side: such tall boxes are left out."""
    height = statistics.median(w[3] - w[1] for w in words)
    lines = []
    for w in sorted((w for w in words if w[3] - w[1] < 2 * height), key=lambda w: (w[1] + w[3]) / 2):
        yc = (w[1] + w[3]) / 2
        if lines and yc - lines[-1][0] < tolerance * height:
            lines[-1][1].append(w)
        else:
            lines.append((yc, [w]))
    rows = []
    for _, ws in lines:
        parts = []
        for a, _, b, _ in sorted(ws):
            if parts and a - parts[-1][1] <= 1.8 * height:
                parts[-1][1] = max(parts[-1][1], b)
            else:
                parts.append([a, b])
        usual = [w for w in ws if w[3] - w[1] < 1.45 * height] or ws        # two row numbers in one box are taller
        rows.append((min(w[1] for w in usual), max(w[3] for w in usual), parts))
    return rows, height


def _may_be_sparse(d: dict) -> bool:
    """A quick look at the page before it is straightened: is there a line of four parts and enough rows under it?"""
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text']) if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < 8:
        return False
    rows, _ = _word_rows(words, 1.2)
    return any(len(parts) >= 4 for _, _, parts in rows[:-4])


def _even_steps(rows) -> list[int] | None:
    """Tops of table rows. They go at an even step, unlike lines of an advertisement; where Tesseract skipped a whole
    row, the step is double and the row is put back. None when the lines are uneven."""
    tops = [r[0] for r in rows]
    steps = [b - a for a, b in zip(tops, tops[1:])]
    step = statistics.median_low(steps)
    out, lost = [tops[0]], 0
    for top in tops[1:]:
        gap = top - out[-1]
        times = round(gap / step) if step else 0
        if not 1 <= times <= 3 or abs(gap - times * step) > 0.3 * step:
            return None
        lost += times - 1
        base = out[-1]
        out += [round(base + gap * k / times) for k in range(1, times + 1)]
    return out if lost <= 0.35 * len(out) else None


def _find_sparse(d: dict) -> list[tuple[list[int], list[int]]]:
    """A line of four or more words or phrases far from each other is a table heading when the lines under it stay each
    within the columns it sets; a line of plain text would cross them."""
    words = [(d['left'][i], d['top'][i], d['left'][i] + d['width'][i], d['top'][i] + d['height'][i])
             for i, t in enumerate(d['text']) if d['level'][i] == 5 and re.search(r'\w', t or '') and d['height'][i] > 5]
    if len(words) < 8:
        return []
    rows, height = _word_rows(words, 0.6)
    grids, i = [], 0
    while i < len(rows):
        cols, last, filled = [list(p) for p in rows[i][2]], i, 0
        used = [0] * len(cols)
        if len(cols) >= 4:
            for j in range(i + 1, len(rows)):
                if rows[j][0] - rows[last][1] > 8 * height:
                    break
                parts = [p for p in rows[j][2] if p[1] > cols[0][0] - height]      # a row number to the left: see _widen
                at = [[k for k, c in enumerate(cols) if a < c[1] + 0.5 * height and b > c[0] - 0.5 * height]
                      for a, b in parts]
                if not at or any(len(k) != 1 for k in at) or len({k[0] for k in at}) < len(at):
                    break
                for (a, b), (k,) in zip(parts, at):
                    cols[k] = [min(cols[k][0], a), max(cols[k][1], b)]
                if any(b[0] - a[1] < 0.5 * height for a, b in zip(cols, cols[1:])):
                    break
                for k in at:
                    used[k[0]] += 1
                last, filled = j, filled + (len(at) > 1)
        lines = _even_steps(rows[i:last + 1]) if last - i >= 3 and filled and max(used) >= 0.7 * (last - i) else None
        if lines and len(lines) > 5:
            pad = int(0.3 * height)
            xs = [cols[0][0] - pad] + [(a[1] + b[0]) // 2 for a, b in zip(cols, cols[1:])] + [cols[-1][1] + pad]
            ys = [lines[0] - pad] + [int((a + b + height) / 2) for a, b in zip(lines, lines[1:])]
            ys, xs = _apart(ys + [int(lines[-1] + height) + pad]), _apart(xs)
            if len(ys) > 6 and len(xs) > 4:
                grids.append((ys, xs))
        i = max(last, i) + 1
    return grids


def _widen(img: Image.Image, rows: list[int], cols: list[int]) -> tuple[list[int], list[int]]:
    """Adds what Tesseract left out of a table without rules: rows at its end and a column of row numbers on the left."""
    ink = np.asarray(img.convert('L').filter(ImageFilter.MedianFilter(3))) < 140
    height = int(statistics.median(b - a for a, b in zip(rows[1:], rows[2:-1])))
    rows = list(rows)
    while len(rows) < 200:
        top = rows[-2] + height     # the last row takes a full step, the next one lies under it
        band = ink[top:top + height, max(0, cols[0]):cols[-1]]
        inside = [ink[top:top + height, a + 4:b - 4].any() for a, b in zip(cols, cols[1:])]
        crossed = any(ink[top:top + height, x - 3:x + 4].any() for x in cols[1:-1])
        if band.shape[0] < height or crossed or sum(inside) < 1 or not inside[0] and not inside[1]:
            break
        rows = rows[:-1] + [top, top + height]
    x0 = max(0, cols[0] - 6 * height)
    left = ink[rows[0]:rows[-1], x0:cols[0]]
    used = np.flatnonzero(left.any(axis=0))
    if not len(used):
        return rows, cols
    a, b = _segments(used, gap=max(4, int(0.25 * height)))[-1]
    hits = sum(bool(left[r0 - rows[0]:r1 - rows[0], a:b + 1].any()) for r0, r1 in zip(rows, rows[1:]))
    solid = left[:, a:b + 1].any(axis=1).mean() > 0.9       # the edge of the sheet, not text
    if hits < 0.6 * (len(rows) - 1) or solid or b - a > 3 * height:
        return rows, cols
    return rows, [max(0, x0 + a - 10), (x0 + b + cols[0]) // 2] + cols[1:]


def _is_table(table) -> bool:
    """False for plain text caught in a frame: the edges of a sheet, a border or specks beside the text look like a grid
    where one column is full and the others are empty but for a mark or two."""
    words = sum(len(str(c or '').split()) for row in table for c in row)
    if words < 10:
        return words > 0
    filled = sorted((sum(bool(row[c]) for row in table) for c in range(len(table[0]))), reverse=True)
    return sum(filled[1:]) > 0.2 * filled[0]


def _ocr_with_grids(img: Image.Image, grids, langs: str, data: dict | None = None,
                    check: CodeCheck | None = None, seen: dict | None = None) -> str:
    """Text above, beside and below each table from one OCR pass of the page; tables cell by cell."""
    if data is None:
        data = _tesseract_data(img, langs)
    found, check = [], check or CodeCheck()
    check.cells = check.unsure = 0      # of this page
    check.cell_confs = []
    for rows, cols in grids:
        before = len(check.cell_confs), check.cells, check.unsure
        crops = [[img.crop((c0 + 5, r0 + 5, c1 - 4, r1 - 4)) for c0, c1 in zip(cols, cols[1:])]
                 for r0, r1 in zip(rows, rows[1:])]
        try:
            table = _read_table(crops, langs, check)
        except ConversionError:     # the page is not lost because of one table: its words stay in the text
            if check is not None:
                check.unread_tables += 1
            continue
        if _is_table(table):
            found.append((table, rows, cols))
        else:
            del check.cell_confs[before[0]:]
            check.cells, check.unsure = before[1:]
    boxes = [(cols[0], rows[0], cols[-1], rows[-1]) for _, rows, cols in found]
    _add_missed(img, data, boxes, langs, seen)
    if found and check.cell_confs and seen is not None:        # words beside the tables and words of their cells
        beside = [float(c) for t, c, x, y, w, h in zip(data['text'], data['conf'], data['left'], data['top'], data['width'], data['height'])
                  if t.strip() and float(c) >= 0 and not any(x0 <= x + w / 2 <= x1 and y0 <= y + h / 2 <= y1 for x0, y0, x1, y1 in boxes)]
        confs = beside + check.cell_confs
        seen['confidence'] = round(sum(confs) / len(confs), 1)
        seen['shaky'] = (check.unsure, check.cells) if check.shaky else None
    segments = [[] for _ in range(len(found) + 1)]   # words before table k (above or beside it), then the rest
    for i, t in enumerate(data['text']):
        if data['level'][i] != 5 or not t.strip():
            continue
        xc, yc = data['left'][i] + data['width'][i] / 2, data['top'][i] + data['height'][i] / 2
        if any(x0 <= xc <= x1 and y0 <= yc <= y1 for x0, y0, x1, y1 in boxes):
            continue
        k = next((n for n, (x0, y0, x1, y1) in enumerate(boxes) if yc <= y1), len(found))
        segments[k].append(i)
    blocks = []
    for k in range(len(found) + 1):
        if segments[k]:
            text = _ocr_layout(_data_text({key: [v[i] for i in segments[k]] for key, v in data.items()}))
            if text:
                blocks.append(text)
        if k < len(found):
            table, rows, cols = found[k]
            if check is not None and _rows_lost(data, rows, cols):
                check.lost_rows += 1
            blocks.append(table_to_markdown(_fix_columns(table)))
    return _fix_lookalikes(_join_broken('\n\n'.join(blocks)), langs)


TALLEST = 30_000
HOPELESS = 45       # mean confidence of the cells


def _read_sheet(cells: list[Image.Image], langs: str, confs: list[float] | None = None) -> list[tuple[str, bool]]:
    """Cells in one Tesseract call: a sheet of cells one under another (a call per cell is ~30 times slower).
    Per cell: its text and whether it looks misread (stray marks, a lone letter, letters in a number).
    `confs` gets the confidence of every word."""
    pads = [ImageOps.expand(c, border=20, fill=255) for c in cells]
    high = 0
    for n, p in enumerate(pads):        # a big table: Tesseract takes no picture higher than 32767 pixels
        high += p.height + 30
        if n and high > TALLEST:
            return _read_sheet(cells[:n], langs, confs) + _read_sheet(cells[n:], langs, confs)
    sheet = Image.new('L', (max(p.width for p in pads), sum(p.height + 30 for p in pads)), 255)
    spans, y = [], 0
    for p in pads:
        sheet.paste(p, (0, y))
        spans.append((y, y + p.height))
        y += p.height + 30
    try:
        d = pytesseract.image_to_data(plain(sheet), lang=langs, config='--psm 6 -c preserve_interword_spaces=1',
                                      output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise ConversionError(f'OCR failed: {e}') from e
    words = [[] for _ in cells]
    for i, t in enumerate(d['text']):
        if d['level'][i] != 5 or not t.strip():
            continue
        yc = d['top'][i] + d['height'][i] / 2
        k = next((n for n, (a, b) in enumerate(spans) if a <= yc < b), None)
        if k is not None:
            words[k].append((d['left'][i], t.strip()))
            if confs is not None:
                confs.append(float(d['conf'][i]))
    out = []
    for ws in words:
        ws.sort()
        kept = [t for _, t in ws if re.search(r'[^\W_]', t)]
        text = ' '.join(kept).strip(' |_:;`\'"(')
        bad = (len(kept) != len(ws) or (len(text) == 1 and not text.isdigit())
               or bool(re.search(r'\d', text) and re.search(r'[^\d\s.,\-]', text)
                       and not re.search(r'[^\W\d_]{2}', text))
               or bool(re.search(r'\d[.,;:]$|^[^\w-]|^\d{4,}(?:[.,]\d+)?$', text)))   # '2500': gap lost?
        out.append((text, bad))
    return out


def _has_text(cell: Image.Image) -> bool:
    """Ink of at least one letter in the cell, not only scan specks or a piece of a rule at its edge."""
    ink = np.asarray(cell.filter(ImageFilter.MedianFilter(5)))[4:-4, 4:-4] < 128
    return ink.size > 0 and int(ink.sum()) >= 40


def _dash(cell: Image.Image) -> bool:
    """A cell with nothing but a dash in its middle: Tesseract does not see it, and "no price" looks like a lost price."""
    ink = np.asarray(cell.filter(ImageFilter.MedianFilter(3)))[3:-3, 3:-3] < 150
    if ink.shape[0] < 12 or ink.shape[1] < 12:
        return False
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(ys):
        return False
    high, wide = ys[-1] - ys[0] + 1, xs[-1] - xs[0] + 1
    return bool(high <= 0.2 * ink.shape[0] and 2 * high <= wide <= min(0.5 * ink.shape[1], 1.5 * ink.shape[0])
                and ink[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1].mean() > 0.7
                and 0.25 * ink.shape[0] < (ys[0] + ys[-1]) / 2 < 0.8 * ink.shape[0] and xs[0] > 1 and xs[-1] < ink.shape[1] - 2)


TWINS = set('вгґжзиклмнопстухцчшщэюяcosvwxz')     # small letters of the shape and without tails of their capitals


def _capital(cell: Image.Image, text: str, expected: bool = False) -> str:
    """'тасьма' for 'Тасьма': the shape of both letters is the same, only the height tells. Changed when the first letter is clearly
    higher than the second one, which has no tail or stroke above the line; less is enough when a capital is `expected`."""
    if len(text) < 2 or text[0] not in TWINS or text[1] not in TWINS | set('аеaemnru'):
        return text
    ink = np.asarray(cell)[4:-4, 4:-4] < 128
    if not ink.any():
        return text
    dark = np.flatnonzero(ink.sum(axis=0) >= 1)
    parts = np.split(dark, np.flatnonzero(np.diff(dark) > 1) + 1)
    parts = [p for p in parts if ink[:, p[0]:p[-1] + 1].sum() >= 12]
    if len(parts) < 2:
        return text
    (top, low), (top2, low2) = ((rows[0], rows[-1]) for rows in (np.flatnonzero(ink[:, p[0]:p[-1] + 1].any(axis=1)) for p in parts[:2]))
    high, small = low - top + 1, low2 - top2 + 1
    wide = parts[1][-1] - parts[1][0] + 1
    if small >= (8 if expected else 11) and (1.17 if expected else 1.3) * small <= high <= 1.7 * small and abs(low - low2) <= 0.15 * small + 1 and wide <= 1.7 * small:
        return text[0].upper() + text[1:]
    return text


def _read_table(crops, langs: str, check: CodeCheck | None = None) -> list[list[str]]:
    """All cells in one call; cells that look misread are read again in one call with scan specks filtered
    out, and only those still in doubt one by one."""
    flat = [c for row in crops for c in row]
    check = check or CodeCheck()
    before = len(check.cell_confs)
    first = _read_sheet(flat, langs, check.cell_confs)
    texts = [t for t, _ in first]
    confs, n = check.cell_confs[before:], len(crops[0])
    if len(flat) >= 100 and confs and sum(confs) / len(confs) < HOPELESS and sum(bad for _, bad in first) >= 0.4 * sum(bool(t) for t in texts):
        # too blurred: reading every cell three times more gives nothing and takes most of the time
        check.cells += sum(map(bool, texts))
        check.unsure += sum(map(bool, texts))
        return [texts[r * n:(r + 1) * n] for r in range(len(crops))]
    doubt = [k for k, (text, bad) in enumerate(first) if bad or not text and _has_text(flat[k])]
    if doubt:
        again = _read_sheet([flat[k].filter(ImageFilter.MedianFilter(3)) for k in doubt], langs)
        still = []
        for k, (text, bad) in zip(doubt, again):
            old = texts[k]
            same = re.sub(r'\s', '', text) == re.sub(r'\s', '', old)
            if text and (not bad or not old or (same and text.count(' ') > old.count(' '))):
                texts[k] = text
            else:
                still.append(k)
        for k in still[:6]:   # rare: a few cells at most
            texts[k] = _read_cell(flat[k], langs) or texts[k]
    table = [texts[r * n:(r + 1) * n] for r in range(len(crops))]
    _even_thousands(table, crops, langs)
    for r, row in enumerate(table):
        for c, cell in enumerate(row):
            row[c] = _gap_thousands(crops[r][c], cell)
    heads = [cell[0].isupper() for cell in table[0] if cell[:1].isalpha()]
    for c, text in enumerate(table[0]):         # before the numbers are named by their columns
        if text[:1].islower():
            word = text.split()[0]
            below = word[0].upper() + word[1:] in {row[c].split()[0] for row in table[1:] if row[c].strip()}
            table[0][c] = _capital(flat[c], text, below or len(heads) >= 4 and sum(heads) >= 0.6 * len(heads))
    before = len(check.numbers)
    numbers = _check_numbers(table, crops, langs, check)
    marks, likely = [], set()
    _cyrillic_cells(table, crops, langs, marks, likely, check.alphabet, numbers)
    first_words = [{row[c].split()[0] for row in table if row[c].strip()} for c in range(n)]
    for k, cell in enumerate(flat):
        text = table[k // n][k % n]
        if k >= n and text[:1].islower():      # the same word has a capital in another row
            word = text.split()[0]
            table[k // n][k % n] = _capital(cell, text, word[0].upper() + word[1:] in first_words[k % n])
        if len(table[k // n][k % n]) <= 4 and _dash(cell):       # a long one is read as 'ee'
            table[k // n][k % n] = '-'
    check.odd_numbers(table, lambda r, c: _has_text(crops[r][c]))
    check.cells += sum(bool(cell) for row in table for cell in row)
    check.unsure += len(check.numbers) - before
    check.add(table, marks, likely)
    return table


_NUMBER = re.compile(r'[-+]?\d[\d\s.,]*%?')


def _letters_only(text: str) -> bool:
    """A few letters in a column of numbers are a misread number; a word ('договірна') can be meant."""
    return bool(re.search(r'[^\W\d_]', text)) and not re.search(r'\d', text) and len(text) <= 4


def _digits(crop: Image.Image, lang: str) -> str:
    """A cell read as a number and nothing else. A lone digit is sometimes not seen at all, then once more as one word
    cut out close to its ink."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(xs):
        return ''
    close = crop.crop((max(0, xs[0] - 3), max(0, ys[0] - 3), xs[-1] + 4, ys[-1] + 4))
    for part, mode in ((crop, 7), (close, 8)):
        big = part.resize((part.width * 2, part.height * 2), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
        text = _tesseract(ImageOps.expand(big, border=20, fill=255), lang, mode,
                          '-c tessedit_char_whitelist=0123456789,.').strip()
        if text:
            return text
    return ''


def _narrow(crop: Image.Image, letters: int) -> bool:
    """Fewer signs than letters were read, and each as narrow as a digit ('шт' run together is wider than tall)."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    signs = _glyphs(crop)
    return 0 < signs < letters / 1.5 and xs[-1] - xs[0] + 1 <= 0.8 * signs * (ys[-1] - ys[0] + 1)


def _glyphs(crop: Image.Image) -> int:
    """Separate signs side by side in a cell."""
    ink = np.asarray(crop.filter(ImageFilter.MedianFilter(3))) < 140
    return len(_segments(np.flatnonzero(ink.any(axis=0)), gap=1))


def _check_numbers(table, crops, langs: str, check: CodeCheck) -> set[tuple[int, int]]:
    """Columns of numbers are read a second time from a slightly smoothed image: noise turns '72' into '12', and
    nothing in the text shows it. Where the readings differ, a third one decides and the number goes to the warnings.
    Returns the cells of these columns: no other step reads them again."""
    lang = next((x for x in langs.split('+') if x in _LATIN_LANGS), langs)
    cells, odd, alone = [], [], set()
    for c in range(len(table[0]) if len(table) > 2 else 0):
        column = [(r, c) for r in range(1, len(table)) if table[r][c]]
        if sum(bool(_NUMBER.fullmatch(table[r][c])) for r, c in column) >= max(2, 0.6 * len(column)):
            column = [rc for rc in column if len(table[rc[0]][c]) <= 20]
            cells += column
            if table[0][c] == 'Кость':      # 'К-сть' (quantity), the hyphen got lost
                table[0][c] = 'К-сть'
        elif sum(not re.search(r'\d', table[r][c]) for r, c in column) >= max(3, 0.6 * len(column)):
            odd += [(r, c) for r, c in column if _NUMBER.fullmatch(table[r][c])]     # 'м' read as '17' among units

    def read(where, image_filter, lang=lang):
        return [t for t, _ in _read_sheet([crops[r][c].filter(image_filter) for r, c in where], lang)]

    for c in range(len(table[0]) if len(table) > 2 else 0):      # '1' alone in its column read as 'al'
        for r in range(1, len(table)):
            text = table[r][c]
            if 1 < len(text) and _letters_only(text) and (r, c) not in cells and _narrow(crops[r][c], len(text)):
                digits = _digits(crops[r][c], lang)
                if _NUMBER.fullmatch(digits) and len(digits) == _glyphs(crops[r][c]):
                    check.numbers.append(f'{table[0][c]} {digits}'.strip())
                    table[r][c] = digits
                    alone.add((r, c))
    if odd:
        for (r, c), new in zip(odd, read(odd, ImageFilter.GaussianBlur(1), langs)):
            if new and not re.search(r'\d', new):
                check.numbers.append(f'{table[0][c]} {new} or {table[r][c]}'.strip())
                table[r][c] = new
            elif sum(len(row[c]) <= 5 for row in table[1:]) > 0.8 * (len(table) - 1):      # a column of units
                check.numbers.append(f'{table[0][c]} {table[r][c]}'.strip())
    if not cells:
        return set(cells) | alone

    def bare(text):
        return re.sub(r'\s', '', text).rstrip('.,').replace(',', '.')

    second = dict(zip(cells, read(cells, ImageFilter.GaussianBlur(1))))
    differ = [(r, c) for r, c in cells if bare(second[r, c]) != bare(table[r][c]) or _letters_only(table[r][c])]
    if not differ:
        return set(cells) | alone
    third = dict(zip(differ, read(differ, ImageFilter.MedianFilter(3))))
    for r, c in differ:
        old, new = table[r][c], second[r, c]
        if not _NUMBER.fullmatch(new) or _NUMBER.fullmatch(old) and bare(third[r, c]) == bare(old):
            old, new = new, old
        if _letters_only(new):      # '77' read as 'УМ' twice: only digits are allowed now
            digits = _digits(crops[r][c], lang)
            new = digits if _NUMBER.fullmatch(digits) else new
        table[r][c] = new
        if _NUMBER.fullmatch(new) or _NUMBER.fullmatch(old) or _letters_only(new):
            check.numbers.append(f'{table[0][c]} {new}'.strip() + (f' or {old}' if _NUMBER.fullmatch(old) else ''))
    return set(cells) | alone


def _rows_lost(data: dict, rows: list[int], cols: list[int]) -> bool:
    """More lines of text across the columns than rows in the grid: some rules were not found."""
    words = sorted((data['top'][i] + data['height'][i] / 2, data['height'][i], data['left'][i] + data['width'][i] / 2)
                   for i, t in enumerate(data['text']) if data['level'][i] == 5 and re.search(r'\w', t or ''))
    words = [w for w in words if cols[0] <= w[2] <= cols[-1]]
    if not words:
        return False
    height = statistics.median(w[1] for w in words)
    lines, last = [], None
    for y, _, x in words:
        if last is None or y - last > 0.6 * height:
            lines.append((y, set()))
        lines[-1][1].add(sum(x > v for v in cols))
        last = y
    # A line of the table has text in most columns; a wrapped name fills only one
    need = max(3, 0.7 * (len(cols) - 1))
    pitch = max(b - a for a, b in zip(rows, rows[1:]))
    full = [y for y, at in lines if len(at) >= need and rows[0] - 6 * pitch < y < rows[-1] + 6 * pitch]
    return len(full) >= len(rows) - 1 + 3


def _gap_thousands(cell: Image.Image, text: str) -> str:
    """'2500' where the image shows '2 500': Tesseract can drop a narrow thousands gap. The glyphs are measured:
    when every thousands boundary is a gap at least twice as wide as the gaps between the other characters,
    the spaces go back. Anything that does not split into exactly one glyph per character stays as read."""
    m = re.fullmatch(r'(\d{4,})([.,]\d+)?', text)
    if not m:
        return text
    ink = (np.asarray(cell.filter(ImageFilter.MedianFilter(3))) < 140).any(axis=0)
    runs, x = [], 0
    while x < len(ink):
        if ink[x]:
            start = x
            while x < len(ink) and ink[x]:
                x += 1
            runs.append((start, x))
        else:
            x += 1
    if len(runs) != len(text):
        return text
    gaps = [b[0] - a[1] for a, b in zip(runs, runs[1:])]
    n = len(m.group(1))
    marks = [i for i in range(1, n) if (n - i) % 3 == 0]          # gap before digit i starts a group
    others = [g for i, g in enumerate(gaps, 1) if i not in marks]
    if not others:
        return text
    usual = statistics.median(others)
    if all(gaps[i - 1] >= max(2 * usual, usual + 6) for i in marks):
        digits = m.group(1)
        grouped = ''.join((' ' if i in marks else '') + ch for i, ch in enumerate(digits))
        return grouped + (m.group(2) or '')
    return text


_GROUPED = re.compile(r'\d{1,3}(?:([ .,])\d{3})+(?:([.,])\d+)?')


def _even_thousands(table, crops, langs: str) -> None:
    """In a column where numbers group thousands with a space ('74 160,00'), a number grouped with a dot
    ('40.530,00') is most likely a misread gap: read again, and when the digits stay the same, group it like
    the rest of the column. A column that really uses dots is left alone."""
    for c in range(len(table[0])):
        styles = {}
        for r in range(1, len(table)):
            m = _GROUPED.fullmatch(table[r][c]) if c < len(table[r]) else None
            if m:
                styles[r] = (m.group(1), m.group(2))
        if len(styles) < 3:
            continue
        seps = [g for g, _ in styles.values()]
        main = max(set(seps), key=seps.count)
        if main != ' ' or seps.count(main) * 2 <= len(seps):
            continue
        for r, (g, dec) in styles.items():
            if g == main or g == dec:
                continue
            old = table[r][c]
            again = _read_cell(crops[r][c].filter(ImageFilter.MedianFilter(3)), langs)
            same = re.sub(r'\D', '', again) == re.sub(r'\D', '', old)
            if same and _GROUPED.fullmatch(again) and _GROUPED.fullmatch(again).group(1) == main:
                table[r][c] = again
            else:
                head, _, tail = old.rpartition(dec) if dec else (old, '', '')
                table[r][c] = head.replace(g, main) + (dec + tail if dec else '')


def _read_cell(cell: Image.Image, langs: str) -> str:
    """A cell as one text line. Scan specks read as stray marks ('З -'): read again with specks filtered out
    (not always: the filter can close the thousands gap in '2 500')."""
    def read(im):
        raw = _tesseract(ImageOps.expand(im, border=20, fill=255), langs, 7, '-c preserve_interword_spaces=1')
        return re.sub(r'\s+', ' ', raw).strip(), _clean_cell(raw)
    raw, text = read(cell)
    if raw != text or (len(text) == 1 and not text.isdigit()):
        _, again = read(cell.filter(ImageFilter.MedianFilter(3)))
        if again and re.sub(r'\s', '', again) != re.sub(r'\s', '', text):
            return again
        if again and again.count(' ') > text.count(' '):   # same characters: keep the reading with the gaps
            return again
    return text


def _cyrillic_cells(table, crops, langs: str, doubts=None, likely=None, alphabet: str = 'auto',
                    numbers=frozenset()) -> None:
    """With Latin and Cyrillic languages together, a short cell of a Cyrillic table is often read as Latin
    ('шт.' -> 'LUT.', 'М500' -> 'M500'). Such a cell is read again with the Cyrillic languages only and the new
    reading is kept when its words are words of those languages."""
    parts = langs.split('+')
    cyr = [x for x in parts if x in _CYRILLIC_LANGS]
    if not cyr or not set(parts) & _LATIN_LANGS:
        return
    text = ' '.join(c for r in table for c in r)
    n_cyr, n_lat = len(re.findall(r'[\u0400-\u04ff]', text)), len(re.findall(r'[A-Za-z]', text))
    lat = [x for x in parts if x in _LATIN_LANGS]
    codes = fix_code_columns(table, lambda cells, latin: [t for t, _ in _read_sheet(
        [crops[r][c] for r, c in cells], '+'.join(lat if latin else cyr))], n_cyr >= 1.5 * n_lat, doubts, likely, alphabet)
    if n_cyr < 1.5 * n_lat:
        return
    words = [_wordlist(x) for x in cyr]
    latin = [(r, c) for r, row in enumerate(table) for c, cell in enumerate(row)
             if (r, c) not in codes and (r, c) not in numbers and re.search(r'[A-Za-z]', cell)]
    if not latin:
        return
    for (r, c), (again, _) in zip(latin, _read_sheet([crops[r][c] for r, c in latin], '+'.join(cyr))):
        letters = [re.sub(r'[^\w]|\d|_', '', w).lower() for w in again.split()]
        if len(re.findall(r'\d', again)) < len(re.findall(r'\d', table[r][c])):      # digits got lost
            continue
        if not re.search(r'[^\W\d_]', again):     # 'M' (metres) read again as '17': only the alphabet was in question
            if len(table[r][c]) == 1:
                table[r][c] = table[r][c].translate(TO_CYR)
            continue
        if again and not re.search(r'[A-Za-z]', again) and all(
                not w or any(w in d for d in words) for w in letters):
            table[r][c] = again


def _clean_cell(text: str) -> str:
    """One cell read as a line: parts after a wide gap that hold no letter or digit are scan specks."""
    parts = [p for p in re.split(r'\s{3,}', text.strip()) if re.search(r'\w', p)]
    tokens = re.sub(r'\s+', ' ', ' '.join(parts)).split()
    while tokens and not re.search(r'\w', tokens[0]):    # stray marks at the edges: '- (', '|'
        tokens.pop(0)
    while tokens and not re.search(r'\w', tokens[-1]):
        tokens.pop()
    return ' '.join(tokens).strip(' |_:;`\'"(')


_DIGIT_LOOKALIKE = str.maketrans({'З': '3', 'з': '3', 'О': '0', 'о': '0', 'O': '0', 'o': '0', 'l': '1', 'I': '1',
                                  '|': '1', 'б': '6', 'Б': '6'})
_NUMERO = re.compile(r'^(?:№|N[oо°º2]|М[оеo]|Ne|Nе|N)\.?$')


def _fix_columns(table: list[list[str]]) -> list[list[str]]:
    """In a column of numbers, letters that look like digits are digits ('З' -> '3'); its header read as
    'Мо' / 'No' is the number sign '№'."""
    if len(table) < 3:
        return table
    width = max(len(r) for r in table)
    for c in range(width):
        cells = [r[c] for r in table[1:] if c < len(r) and r[c]]
        numeric = [x for x in cells if re.fullmatch(r'[\d\s.,\-]+', x)]
        if not cells or len(numeric) * 2 < len(cells):
            continue
        for r in table[1:]:
            if c < len(r) and r[c]:
                r[c] = re.sub(r'^[^\w\-]+|[^\w]+$', '', r[c]) or r[c]   # '412,00.' -> '412,00'
            if c < len(r) and r[c] and r[c] not in numeric:
                fixed = r[c].translate(_DIGIT_LOOKALIKE)
                if re.fullmatch(r'[\d\s.,\-]+', fixed) and re.search(r'\d', r[c]):
                    r[c] = fixed
                elif re.fullmatch(r'[\d\s.,\-]+', fixed) and len(r[c]) <= 2:
                    r[c] = fixed
        if c < len(table[0]) and _NUMERO.match(table[0][c]) and all(re.fullmatch(r'\d+', x) for x in
                                                                     (r[c] for r in table[1:] if c < len(r) and r[c])):
            table[0][c] = '№'
    return table


def _table_row(line: str) -> str | None:
    """A Tesseract line read from a ruled table ('| a | b | c', borders as pipes) -> '| a | b | c |'."""
    s = line.strip()
    if s.count('|') < 2:
        return None
    cells = [c.strip() for c in s.strip('|').split('|')]
    if len(cells) < 2 or not any(cells):
        return None
    return '| ' + ' | '.join(cells) + ' |'


def _ocr_layout(text: str) -> str:
    """Join lines inside a paragraph, keep blank-line paragraph breaks; table rows stay one per line."""
    out = []
    for para in re.split(r'\n\s*\n', text):
        lines, buf = [], []
        for line in para.splitlines():
            row = _table_row(line)
            if row:
                if buf:
                    lines.append(('p', ' '.join(buf)))
                    buf = []
                lines.append(('t', row))
            elif line.strip():
                buf.append(line.strip())
        if buf:
            lines.append(('p', ' '.join(buf)))
        for kind, value in lines:
            if kind == 't' and out and out[-1][0] == 't':
                out[-1] = ('t', out[-1][1] + '\n' + value)   # rows of one table, even across a blank line
            else:
                out.append((kind, value))
    blocks = []
    for kind, value in out:
        if kind == 't':
            rows = value.split('\n')
            if len(rows) < 2:   # a lone row is usually a broken grid on a noisy scan: keep it as text
                blocks.append(' '.join(c.strip() for c in rows[0].strip('|').split('|') if c.strip()))
                continue
            value = _fix_tables('\n'.join(_even_rows(rows)))   # separator row after the header
        blocks.append(value)
    return _join_broken('\n\n'.join(b for b in blocks if b))


def _join_broken(text: str) -> str:
    """Tesseract puts a blank line between lines of one paragraph when line spacing is wide: a block that
    ends without sentence-final punctuation is joined to the next one when that one starts lowercase."""
    out = []
    for block in text.split('\n\n'):
        if (out and block and not block.startswith('|') and not out[-1].startswith('|')
                and not re.search(r'[.!?:;…»")\]]$', out[-1]) and block[0].islower()):
            out[-1] += ' ' + block
        else:
            out.append(block)
    return '\n\n'.join(out)


def _even_rows(rows: list[str]) -> list[str]:
    """Same number of cells in every row. Tesseract may read a stray grid mark as an extra '|'
    ('| Cement | 420 | | | 96.50'): when a row holds as many filled cells as the fullest row, its empty cells go."""
    cells = [[c.strip() for c in r.strip().strip('|').split('|')] for r in rows]
    width = max(sum(1 for c in row if c) for row in cells)
    out = []
    for row in cells:
        if sum(1 for c in row if c) == width:
            row = [c for c in row if c]
        row = (row + [''] * width)[:width] if len(row) != width else row
        out.append('| ' + ' | '.join(row) + ' |')
    return out


# Latin letters that look like Cyrillic ones. With e.g. 'ukr+eng' Tesseract sometimes reads a Cyrillic word as
# Latin ('Арматура' -> 'Apmatypa'); such a word is put back in Cyrillic when the Cyrillic spelling is a word of
# the Cyrillic language's Tesseract dictionary and the Latin one is not an English word.
_LOOKALIKE = str.maketrans('AaBCcEeHIiKkMmOoPpTtXxYyn', 'АаВСсЕеНІіКкМмОоРрТтХхУуп')
_CYRILLIC_LANGS = {'ukr', 'rus', 'bel', 'bul', 'srp', 'mkd'}
_LATIN_LANGS = {'eng', 'deu', 'fra', 'spa', 'ita', 'por', 'pol', 'nld', 'ces'}
_wordlists: dict[str, set[str]] = {}


def _wordlist(lang: str) -> set[str]:
    """Words of Tesseract's dictionary for a language (lower case), read once from its traineddata."""
    if lang in _wordlists:
        return _wordlists[lang]
    words: set[str] = set()
    try:
        tessdata = os.environ.get('TESSDATA_PREFIX') or _tessdata_dir()
        src = os.path.join(tessdata, f'{lang}.traineddata')
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, lang)
            subprocess.run(['combine_tessdata', '-e', src, base + '.lstm-word-dawg', base + '.lstm-unicharset'],
                           capture_output=True, timeout=60, check=True)
            subprocess.run(['dawg2wordlist', base + '.lstm-unicharset', base + '.lstm-word-dawg', base + '.txt'],
                           capture_output=True, timeout=120, check=True)
            with open(base + '.txt', encoding='utf-8') as f:
                words = {w.strip().lower() for w in f if w.strip()}
    except Exception:  # noqa: BLE001 - no dictionary means no correction, never a failed conversion
        words = set()
    _wordlists[lang] = words
    return words


def _tessdata_dir() -> str:
    out = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, timeout=30)
    m = re.search(r'"([^"]+)"', out.stdout + out.stderr)
    return m.group(1) if m else '/usr/share/tesseract-ocr/5/tessdata'


def _fix_lookalikes(text: str, langs: str) -> str:
    parts = set(langs.split('+'))
    if parts & _CYRILLIC_LANGS:   # Tesseract reads the number sign '№' as 'Мо' / 'Ме' before a number
        text = re.sub(r'(?<![^\W\d_])(?:Мо|Ме|Мe|Mo|Ne|Nе|М»|М°|N°)(?=\s*\d)', '№', text)
    cyr = sorted(parts & _CYRILLIC_LANGS)
    if not cyr or not parts & _LATIN_LANGS:
        return text
    # whole Latin words ('Apmatypa') and mixed-script words ('Koт'); the Cyrillic spelling must be all Cyrillic
    suspects = {w for w in re.findall(r'[^\W\d_]{3,}', text)
                if re.search(r'[A-Za-z]', w) and re.fullmatch(r'[\u0400-\u04ff]+', w.translate(_LOOKALIKE))}
    if not suspects:
        return text
    english = _wordlist('eng') if 'eng' in parts else set()
    dictionaries = [_wordlist(lang) for lang in cyr]
    fixes = {}
    for w in suspects:
        cyr_word = w.translate(_LOOKALIKE)
        if (w.lower() not in english or not w.isascii()) and any(cyr_word.lower() in d for d in dictionaries):
            fixes[w] = cyr_word
    if not fixes:
        return text
    pattern = re.compile(r'(?<![^\W\d_])(' + '|'.join(map(re.escape, sorted(fixes, key=len, reverse=True)))
                         + r')(?![^\W\d_]|-?\d)')   # whole words only, not article codes
    return pattern.sub(lambda m: fixes[m.group(1)], text)


def _convert_image(path, langs, max_pages, code_alphabet='auto') -> Result:
    res = Result()
    try:
        img = Image.open(path)
    except Exception as e:  # noqa: BLE001
        raise ConversionError(f'cannot open image: {e}') from e
    frames = getattr(img, 'n_frames', 1)
    res.source_pages = frames
    parts, check = [], CodeCheck(code_alphabet)
    for i in range(min(frames, max_pages)):
        img.seek(i)
        seen, frame = {}, img.copy()
        parts.append(_ocr_image(frame, langs, check, seen=seen))
        res.ocr_pages += 1
        read = bool(parts[-1].strip())
        if seen.get('lost'):
            res.lost[i + 1] = seen['lost']
        if doubts := [*seen.get('beside', []), *seen.get('doubts', [])]:
            res.doubts[i + 1] = doubts
        if seen.get('shaky'):
            res.shaky[i + 1] = seen['shaky']
        res.checks.append((i + 1, parts[-1], seen.get('confidence') if read else None,
                           not read and look(ImageOps.exif_transpose(frame)) == 'blank', True))
    res.warnings += check.warnings()
    if frames > max_pages:
        res.cut = f'only the first {max_pages} of {frames} frames were converted'
        res.warnings.append(res.cut)
    res.markdown = '\n\n'.join(p for p in parts if p) + '\n'
    return res


# ---------------------------------------------------------------- Office, HTML, text

_markitdown = None


def _convert_markitdown(path) -> Result:
    global _markitdown
    if _markitdown is None:
        from markitdown import MarkItDown
        _markitdown = MarkItDown(enable_plugins=False)
    try:
        out = _markitdown.convert_local(path)
    except Exception as e:  # noqa: BLE001
        raise ConversionError(f'cannot convert document: {e}') from e
    res = Result(markdown=_tidy(out.text_content or '') + '\n')
    if getattr(out, 'title', None):
        res.metadata['title'] = out.title
    res.page_count = _char_pages(res.markdown)
    return res


def _char_pages(md: str) -> int:
    return max(1, -(-len(md.strip()) // CHARS_PER_PAGE))


def _tidy(md: str) -> str:
    md = re.sub(r'<!--\s*Slide number:\s*(\d+)\s*-->', r'## Slide \1', md)
    md = re.sub(r'[]', '', md)  # Symbol-font bullet glyphs from Word files
    md = _fix_tables(md)
    md = re.sub(r'\n{3,}', '\n\n', md)
    return md.strip()


SEPARATOR = re.compile(r'^\|(\s*:?-{3,}:?\s*\|)+$')


def _fix_tables(md: str) -> str:
    """Every pipe table gets a separator row; an empty header row is replaced by the first data row."""
    out, block = [], []

    def flush():
        if block:
            rows = [r for r in block if not SEPARATOR.match(r.strip())]
            if rows and not re.sub(r'[|\s]', '', rows[0]) and len(rows) > 1:
                rows = rows[1:]
            if rows:
                ncol = rows[0].strip().count('|') - 1
                out.extend([rows[0], '| ' + ' | '.join(['---'] * max(1, ncol)) + ' |'] + rows[1:])
            block.clear()

    for line in md.splitlines():
        s = line.strip()
        if s.startswith('|') and s.endswith('|') and len(s) > 1:
            block.append(s)
        else:
            flush()
            out.append(line)
    flush()
    return '\n'.join(out)


def _convert_sheet(path) -> Result:
    """XLSX via openpyxl: text cells as written, numbers and dates by the cell's own format."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ConversionError(f'cannot open spreadsheet: {e}') from e
    parts = []
    for ws in wb.worksheets:
        rows = [[_sheet_value(c) for c in row] for row in ws.iter_rows()]
        rows = [r for r in rows if any(v for v in r)]
        if not rows:
            continue
        used = [j for j in range(max(len(r) for r in rows)) if any(j < len(r) and r[j] for r in rows)]
        rows = [[r[j] if j < len(r) else '' for j in used] for r in rows]
        parts.append(f'## {ws.title}\n\n' + (table_to_markdown(rows) if len(used) > 1 or len(rows) > 1
                                              else rows[0][0]))
    wb.close()
    md = '\n\n'.join(parts) + '\n'
    return Result(markdown=md, page_count=_char_pages(md))


def _sheet_value(cell) -> str:
    v = cell.value
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, (int, float)):
        fmt = (getattr(cell, 'number_format', '') or '').split(';')[0]
        m = re.search(r'0[.,](0+)', fmt)
        if m:
            s = f'{v:,.{len(m.group(1))}f}' if ',' in fmt.split('.')[0] else f'{v:.{len(m.group(1))}f}'
        elif isinstance(v, float) and v.is_integer():
            s = str(int(v))
        else:
            s = repr(v) if isinstance(v, float) else str(v)
        return s + '%' if fmt.endswith('%') and m else s
    if hasattr(v, 'isoformat'):
        s = v.isoformat()
        return s[:-9] if s.endswith('T00:00:00') else s
    return str(v)


def _libreoffice(path, target, new_ext, outdir) -> str:
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not soffice:
        raise ConversionError('LibreOffice is not available')
    profile = tempfile.mkdtemp(prefix='lo-profile-')
    try:
        subprocess.run([soffice, f'-env:UserInstallation=file://{profile}', '--headless', '--norestore',
                        '--convert-to', target, '--outdir', outdir, path],
                       check=True, capture_output=True, timeout=180)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise ConversionError(f'LibreOffice conversion failed: {e}') from e
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    out = os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + new_ext)
    if not os.path.exists(out):
        raise ConversionError('LibreOffice produced no output')
    return out


# ---------------------------------------------------------------- tables and chunks from Markdown

def extract_tables(md: str) -> list[list[list[str]]]:
    """Markdown pipe tables -> list of tables (rows of cells), header row first."""
    tables, cur = [], []
    for line in md.splitlines() + ['']:
        s = line.strip()
        if s.startswith('|') and s.endswith('|') and len(s) > 1:
            cells = [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', s[1:-1])]
            if not all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c):
                cur.append(cells)
        elif cur:
            if len(cur) >= 2 or (cur and len(cur[0]) >= 2):
                tables.append(cur)
            cur = []
    return tables


def _text_pieces(text: str, size: int):
    """Text longer than `size` is cut at the end of a line, a sentence or a word, not in the middle of a word."""
    size = max(size, 1)
    while len(text) > size:
        part = text[:size + 1]
        ends = [part.rfind('\n'), max(part.rfind(e) for e in ('. ', '! ', '? ')) + 1, part.rfind(' ')]
        cut = next((e for e in ends if e > size // 2), 0) or size
        yield text[:cut].rstrip()
        text = text[cut:].lstrip()
    if text:
        yield text


_TABLE_RULE = re.compile(r'\|(?:\s*:?-+:?\s*\|)+')


def _pieces(block: str, size: int, repeat: bool = True):
    """A block longer than `size` in parts. A table is cut between its rows and every part begins with its header: rows
    without the names of the columns are numbers without a meaning. A header wider than half a part is not repeated.
    `repeat`: False when the first row may be data."""
    lines = block.split('\n')
    tops = {i for i in range(len(lines) - 1) if lines[i].startswith('|') and _TABLE_RULE.fullmatch(lines[i + 1].strip())}
    if len(block) <= size or not tops:
        yield from _text_pieces(block, size)
        return
    cur, head, shown, i = [], '', True, 0       # `shown`: the header in `cur` has already been given out with rows
    while i < len(lines):
        line = lines[i]
        if i in tops:
            top = f'{line}\n{lines[i + 1]}'
            first = lines[i + 2] if i + 2 < len(lines) and lines[i + 2].startswith('|') else ''
            if cur and not (cur == [head] and shown) and len('\n'.join([*cur, top, first])) > size:
                yield '\n'.join(cur)
                cur = []
            elif cur == [head]:
                cur = []
            head, shown = (top if repeat and len(top) <= size // 2 else ''), False
            if len(top) > size:
                yield from _text_pieces(top, size)
            else:
                cur.append(top)
            i += 2
            continue
        i += 1
        if not line.startswith('|'):
            if cur == [head] and shown:
                cur = []
            head = ''
        start = [head] if head else []
        if cur and len('\n'.join([*cur, line])) > size and cur != start:
            yield '\n'.join(cur)
            cur, shown = start[:], True
        room = size - len(head) - 1 if head else size
        if len(line) > room and cur == start:           # one row or one line is longer than a part
            for part in _text_pieces(line, room):
                yield '\n'.join([*start, part])
            shown = True
            continue
        cur.append(line)
    if cur and not (cur == [head] and shown):
        yield '\n'.join(cur)


def _cells(row: str) -> list[str]:
    return [c.strip() for c in re.split(r'(?<!\\)\|', row.strip()[1:-1])]


_PERIOD = re.compile(r'(?:\D{0,12}\b)?(?:19|20)\d\d(?:\s*[-/]\s*(?:19|20)?\d\d)?\s*\D{0,6}|(?:0?[1-9]|1[0-2])[./](?:19|20)\d\d'
                     r'|(?:Q|H|кв\.?)\s*[1-4]|(?:[1-4]|I{1,3}|IV)\s*(?:-?[ий]+\s*)?(?:кв|квартал|Q|H)\.?', re.I)


def _shape(cell: str) -> str:
    """'number', 'mixed' (a code, a number with a unit), 'word' or '' for an empty cell and a dash."""
    letters = any(c.isalpha() for c in cell)
    return ('mixed' if letters else 'number') if any(c.isdigit() for c in cell) else 'word' if letters else ''


def _usual(rows: list[list[str]], k: int) -> str:
    """The shape most cells of a column have, '' when there is no such."""
    shapes = [s for r in rows if k < len(r) and (s := _shape(r[k]))]
    top = max(set(shapes), key=shapes.count) if shapes else ''
    return top if shapes.count(top) >= 0.7 * len(shapes) else ''


def _first_row(first: list[str], rows: list[list[str]]) -> str:
    """What the first row of a table is, compared with other rows: 'header', 'data' or '' when nothing tells. Words over
    numbers and years over amounts are a header; numbers over numbers and a code over codes are data."""
    words = periods = same = odd = 0
    for k, cell in enumerate(first):
        shape, usual = _shape(cell), _usual(rows, k)
        if not shape or usual not in ('number', 'mixed'):
            continue
        below = [r[k] for r in rows if k < len(r) and r[k]]
        if shape == 'word':
            words += 1
        elif _PERIOD.fullmatch(cell) and sum(bool(_PERIOD.fullmatch(c)) for c in below) < 0.5 * len(below):
            periods += 1
        elif shape == usual:
            same += 1
        else:
            odd += 1
    if (words or periods > 1) and words + periods > same + odd:
        return 'header'
    code = _usual(rows, 0) in ('number', 'mixed')
    if code and _shape(first[0]) != _usual(rows, 0):
        return ''           # a total, a name of a group
    others = words + odd + (0 if code and periods == 1 else periods)
    return 'data' if same and others <= 0.3 * (same + others) else ''


def _table_parts(block: str):
    """(place of the header line, header, rows) of the last table in a block, None when it does not end with a table."""
    lines = block.split('\n')
    top = next((k for k in range(len(lines) - 2, -1, -1)
                if lines[k].startswith('|') and _TABLE_RULE.fullmatch(lines[k + 1].strip())), None)
    if top is None or not all(ln.startswith('|') for ln in lines[top:]):
        return None
    return top, _cells(lines[top]), [_cells(r) for r in lines[top + 2:]]


def _goes_on(before: str, after: str) -> bool | None:
    """Whether the table `after`, first on its page, is the rest of the table `before`: its first row is data like the rows
    above and below it. False: a table with its own header. None: nothing tells, so no header may be given to its rows."""
    old, new = _table_parts(before), _table_parts(after)
    if not old or not new or new[0]:
        return False
    head, first, rows, below = old[1], new[1], old[2][-30:], new[2][:30]
    if len(head) != len(first) or head == first or not rows:
        return False
    if _shape(first[0]) == 'word' and first[0].lower() == head[0].lower():
        return False
    above, own = _first_row(first, rows), _first_row(first, below) if below else ''
    if own == 'header' or above == 'header' and not below:
        return False
    pairs = [(x, y) for k in range(len(head)) if (x := _usual(rows, k)) and (y := _usual(below, k))]
    alike = sum(x == y for x, y in pairs) >= 0.7 * len(pairs) and (not pairs or _usual(rows, 0) == _usual(below, 0))
    if above == 'data' and (own == 'data' or not below) and alike and _first_row(head, rows) != 'data':
        return True
    return None


def _edge_lines(md: str, starts) -> set[str]:
    """Running headers and footers left in the text: lines at the edges of pages that repeat on other pages."""
    at = [md.rfind('\n', 0, place) + 1 for place, _ in starts] + [len(md)]
    seen: dict[str, list[str]] = {}
    for a, b in zip(at, at[1:]):
        lines = [ln.strip() for ln in md[a:b].split('\n') if ln.strip()]
        edges = {}
        for side in (lines[:3], lines[::-1][:3]):
            for ln in side:
                if ln.startswith('|'):
                    break
                edges[_hf_key(ln)] = ln
        for k, ln in edges.items():
            seen.setdefault(k, []).append(ln)
    return {k for k, texts in seen.items() if len(texts) > 1 and _running(texts)}


def _blocks(md: str, starts=(), joined=None, unsure: list | None = None) -> list[tuple[str, bool]]:
    """Blocks between blank lines: (text, whether the header of its table may be repeated). A table that goes on on the next page
    of a PDF gets the header of its beginning; a running header or footer may stand between the two. `unsure`: gets the pages
    where nothing tells whether the first row is a header."""
    places, edges = list(starts[1:]), _edge_lines(md, starts) if len(starts) > 1 else set()
    out: list[tuple[str, bool]] = []
    last, end = None, 0         # the table that may go on: its place in `out`, where it ends in the text
    for m in re.finditer(r'(?:(?!\n\s*\n).)+', md, re.S):
        block = m[0].strip()
        if not block:
            continue
        begin = m.start() + len(m[0]) - len(m[0].lstrip())
        may, table = True, _table_parts(block) if starts else None
        if table and not table[0]:
            own = _first_row(table[1], table[2][:30])
            may = own != 'data'
            page = next((n for p, n in places if end <= p <= begin + 6), None) if last is not None else None
            if page is not None:
                before, known = out[last]
                rest = _goes_on(before, block)
                same = (joined or {}).get(page)
                # the same borders of columns: a total or a group name above numbers; words only when the header looked different
                if rest is None and (same == 'style' or same and any(_shape(c) in ('number', 'mixed') for c in table[1])):
                    rest = True
                if rest:
                    first, rule, *more = block.split('\n')
                    if last == len(out) - 1:
                        out[-1], end = ('\n'.join([before, first, *more]), known), m.end()
                        continue
                    if known:
                        head = before.split('\n')[_table_parts(before)[0]]
                        block, may = '\n'.join([head, rule, first, *more]), True
                elif rest is None:
                    may = False
                    if unsure is not None:
                        unsure.append(page)
        out.append((block, may))
        if table:
            last, end = len(out) - 1, m.end()
        elif last is not None and not all(_hf_key(ln) in edges or _PAGE_NO.match(ln.strip()) for ln in block.split('\n')):
            last = None
    return out


def chunk_markdown(md: str, size: int, starts=(), joined=None, unsure: list | None = None) -> list[dict]:
    """Split on blank lines into chunks of at most ~size characters, each carrying its nearest heading. `starts`: where the
    pages of a PDF begin, as `page_starts` gives them."""
    chunks, buf, buf_heading, heading = [], [], '', ''
    for block, may in _blocks(md, starts, joined, unsure):
        if block.startswith('#'):
            heading = block.lstrip('#').strip().split('\n')[0]
        for piece in _pieces(block, size, may):
            if buf and len('\n\n'.join(buf + [piece])) > size:
                chunks.append({'heading': buf_heading, 'text': '\n\n'.join(buf)})
                buf = []
            if not buf or not buf_heading:      # text before the first heading belongs to it
                buf_heading = heading
            buf.append(piece)
    if buf:
        chunks.append({'heading': buf_heading, 'text': '\n\n'.join(buf)})
    return [dict(index=i, **c) for i, c in enumerate(chunks)]
