"""OCR of images and scanned PDF pages with Tesseract: text, lines and words with confidence and boxes."""
from __future__ import annotations

import math
import os
import re
import time
from typing import Iterator

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from . import tables as tb
from .fields import best_fields, has_sums
from .codes import CodeCheck
from .contrast import at_most, few, is_text, look, marked_area, mean, only_there, plain, probe, stronger, sure_words
from .missed import hopeless, names, read_missed, without_leaders
from .paper import back, find_paper, flatten

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # HEIC support is optional for local runs
    pass

Image.MAX_IMAGE_PIXELS = 200_000_000
PDF_DPI = 300
TALLEST = 30_000
MIN_SIDE = 600  # small images are upscaled 2x; upscaling normal-size scans makes results worse
LOW_CONFIDENCE = 60   # mean confidence of a page worth checking for a wrong turn
LONG_PAGE = 14        # seconds of work after which a page gets no more readings: they would cost more than it brings
SURE_TURN = 2         # orientation confidence of Tesseract
PSM = {'auto': 3, 'one-column': 4, 'single-block': 6, 'single-line': 7, 'sparse': 11}
# Tesseract's OpenMP threads only fight over the fraction of a core an Actor gets
os.environ.setdefault('OMP_THREAD_LIMIT', '1')


class OcrError(Exception):
    pass


def detect_kind(path: str) -> str:
    with open(path, 'rb') as f:
        head = f.read(16)
    if head.startswith(b'%PDF'):
        return 'pdf'
    try:
        with Image.open(path) as im:
            im.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise OcrError('the file is not a supported image or PDF') from e
    return 'image'


def parse_pages(spec: str, total: int) -> list[int]:
    """'1-3,5,8-' -> zero-based page indexes. Empty = all."""
    spec = (spec or '').replace(' ', '')
    if not spec:
        return list(range(total))
    out = []
    for part in spec.split(','):
        m = re.fullmatch(r'(\d*)-(\d*)|(\d+)', part)
        if not m:
            raise OcrError(f'bad page range "{part}"')
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a, b = int(m.group(1) or 1), int(m.group(2) or total)
        out.extend(i - 1 for i in range(max(a, 1), min(b, total) + 1) if i - 1 not in out)
    return out


def iter_pages(path: str, kind: str, pages: str, limit: int | None) -> Iterator[tuple[int, int, Image.Image]]:
    """Yields (page number from 1, total pages, image)."""
    if kind == 'pdf':
        try:
            pdf = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as e:
            raise OcrError('the PDF is damaged or password-protected') from e
        try:
            total = len(pdf)
            for n, i in enumerate(parse_pages(pages, total)):
                if limit is not None and n >= limit:
                    return
                yield i + 1, total, pdf[i].render(scale=PDF_DPI / 72).to_pil()
        finally:
            pdf.close()
        return
    with Image.open(path) as im:
        total = getattr(im, 'n_frames', 1)
        for n, i in enumerate(parse_pages(pages, total)):
            if limit is not None and n >= limit:
                return
            im.seek(i)
            yield i + 1, total, ImageOps.exif_transpose(im.copy())


def count_pages(path: str, kind: str, pages: str) -> int:
    """How many pages the user asked for."""
    if kind == 'pdf':
        pdf = pdfium.PdfDocument(path)
        try:
            return len(parse_pages(pages, len(pdf)))
        finally:
            pdf.close()
    with Image.open(path) as im:
        return len(parse_pages(pages, getattr(im, 'n_frames', 1)))


def prepare(img: Image.Image) -> Image.Image:
    if img.mode in ('RGBA', 'LA', 'P'):
        bg = Image.new('RGB', img.size, 'white')
        rgba = img.convert('RGBA')
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    img = at_most(img.convert('L'), TALLEST)        # a very long screenshot: Tesseract takes 32767 pixels at most
    if min(img.size) < MIN_SIDE and 2 * max(img.size) <= TALLEST:
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return img


def rotate_upright(img: Image.Image) -> tuple[Image.Image, int]:
    try:
        osd = pytesseract.image_to_osd(plain(img), output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError:
        return img, 0  # too little text to detect orientation
    angle = int(osd.get('rotate', 0))
    return (img.rotate(-angle, expand=True) if angle else img), angle


def rotation_hint(img: Image.Image, result: dict) -> str | None:
    """A warning for a page that was read badly because it lies on its side or upside down."""
    mean = result.get('meanConfidence')
    if mean is not None and mean >= LOW_CONFIDENCE or result.get('_look'):      # nothing on the page tells its top
        return None
    try:
        osd = pytesseract.image_to_osd(plain(img), output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError:
        return None
    if not int(osd.get('rotate', 0)) or float(osd.get('orientation_conf', 0)) < SURE_TURN:
        return None
    return f"The page looks rotated by {int(osd['rotate'])} degrees and was read badly: switch on autoRotate."


def even_light(gray: Image.Image) -> Image.Image:
    """A photo of paper without its shadows and folds: every place is compared with the paper around it."""
    page = np.asarray(gray.convert('L'))
    k = max(int(max(page.shape) * 0.02) | 1, 25)
    paper = cv2.GaussianBlur(cv2.dilate(cv2.medianBlur(page, 5), np.ones((k, k))).astype(np.float32), (0, 0), k / 2)
    return Image.fromarray((np.clip(page / np.maximum(paper, 1), 0, 1) ** 1.8 * 255).astype(np.uint8))


def is_photo(img: Image.Image) -> bool:
    """Paper lit from one side or lying on a table; a scan has even light (0.93 and more on 60 scans, photos 0.88 and less)."""
    small = img.convert('L')
    small.thumbnail((600, 600))
    paper = cv2.GaussianBlur(cv2.dilate(np.asarray(small), np.ones((15, 15))), (0, 0), 8)
    dark, light = np.percentile(paper, (5, 95))
    return bool(dark < 0.9 * light)


def read_document(img: Image.Image, langs: str, words: list[dict], codes: list[dict], order: str = 'auto',
                  started: float | None = None) -> tuple[dict | None, list[str]]:
    """Fields of a receipt or an invoice. While its total is not confirmed the page is read again: as a single block,
    because the automatic layout loses the column of prices of narrow receipts, and with even light: the sheet of paper cut
    out of the photo, then the whole page, larger.
    `started`: when the work on the page began; the last reading is not worth it on a page that has taken long."""
    started = started or time.monotonic()

    def read(view, scale, matrix=None):
        try:
            data = _tess_data(view, langs, 'single-block')
        except OcrError:
            return []           # the first reading is enough: the page must not be lost for its fields
        if matrix is not None:
            data = back(data, matrix)
        return [{'text': t, 'confidence': float(c), 'bbox': [round(v * scale) for v in box]}
                for t, c, *box in zip(data['text'], data['conf'], data['left'], data['top'], data['width'], data['height'])
                if t.strip() and float(c) >= 0]

    def readings():
        yield words
        prepared = prepare(img)
        block = read(prepared, img.width / prepared.width)
        yield block
        if not codes and max(sum(w['confidence'] > 60 for w in r) for r in (words, block)) >= 60 \
                and not has_sums(words) and not has_sums(block):
            return              # well read and without sums: a page of a book, a letter, not a receipt
        # a large even scan gains nothing from even light
        if time.monotonic() - started < LONG_PAGE and (max(img.size) <= 1600 or is_photo(img)):
            if (corners := find_paper(prepared)) is not None:       # first only the paper, straightened
                sheet, matrix = flatten(prepared, corners)
                yield read(even_light(sheet), img.width / prepared.width, matrix)
            view, scale = even_light(prepared), img.width / prepared.width
            if max(view.size) <= 2600:
                view, scale = view.resize((view.width * 2, view.height * 2), Image.LANCZOS), scale / 2
            yield read(view, scale)
    return best_fields(readings(), codes, order)


def _tess_data(img: Image.Image, langs: str, psm: str) -> dict:
    try:
        return pytesseract.image_to_data(plain(img), lang=langs, config=f'--psm {PSM.get(psm, 3)}',
                                         output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError as e:
        raise OcrError(f'OCR failed: {str(e)[:200]}') from e


# Ukrainian and Russian together: Tesseract leans on the first language of the list, so Russian read with
# Ukrainian first loses 'ы' and 'ё' ('строительньх', 'Отчет') and Ukrainian read with Russian first loses 'і'.
# Letters only one of them has tell which language a page is in.
_UK_ONLY, _RU_ONLY = set('іїєґІЇЄҐ'), set('ыэъёЫЭЪЁ')


def _page_lang_order(text: str, langs: str) -> str | None:
    """Languages reordered with the page's own language first, or None when the order is fine."""
    parts = langs.split('+')
    if 'ukr' not in parts or 'rus' not in parts:
        return None
    letters = re.findall(r'[\u0400-\u04ff]', text)
    if len(letters) < 60:
        return None
    uk, ru = sum(c in _UK_ONLY for c in letters), sum(c in _RU_ONLY for c in letters)
    first = next(x for x in parts if x in ('ukr', 'rus'))
    want = 'rus' if first == 'ukr' and uk == 0 and ru >= 0 else 'ukr' if first == 'rus' and ru == 0 and uk >= 0 else None
    if want is None or want == first:
        return None
    return '+'.join([want] + [x for x in parts if x != want])


def _from_paper(photo: Image.Image, data: dict, langs: str) -> dict | None:
    """A badly read photo once more: only the sheet of paper, straightened, with even light; as it is and without its grain.
    None when that gives no more words Tesseract is sure of."""
    corners = find_paper(photo)
    if corners is None:
        return None
    sheet, matrix = flatten(photo, corners)
    best, most = None, max(sure_words(data) * 1.3, 3)
    for view in (sheet, sheet.filter(ImageFilter.GaussianBlur(sheet.width / 600))):
        found = _tess_data(even_light(view), langs, 'single-block')
        if sure_words(found) > most:
            best, most = found, sure_words(found)
    return back(best, matrix) if best else None


def _one_place(page: Image.Image, box: tuple[int, int, int, int], langs: str) -> dict | None:
    """One word or a stamp on an almost empty page: only this place is read, and only sure words are taken."""
    data = _tess_data(page.crop(box), langs, 'single-block')
    data['text'] = [t if float(c) >= 60 else '' for t, c in zip(data['text'], data['conf'])]
    if not sure_words(data):
        return None
    data['left'] = [v + box[0] for v in data['left']]
    data['top'] = [v + box[1] for v in data['top']]
    return data


def judge(img: Image.Image, result: dict, least: float = LOW_CONFIDENCE) -> str:
    """How far a page can be trusted: 'ok', 'low_confidence', 'unread' (something is there, but no text came out) or 'blank'.
    For the two in the middle a warning is added."""
    tables, seen, shaky = result.pop('_tables', None), result.pop('_look', ''), result.pop('_shaky', None)
    sure, text = result.get('meanConfidence'), result['text'].strip()
    if not text:
        if seen == 'blank' or not seen and look(img) == 'blank':
            return 'blank'
        result.setdefault('warnings', []).append('No text was read on this page, but it is not blank: look at it.')
        return 'unread'
    if sure is None or sure < least:
        how = f'({sure:g} of 100)' if sure is not None else '(not known)'
        result.setdefault('warnings', []).append(f'The text was read with low confidence {how}: check it by eye.')
        return 'low_confidence'
    if shaky:
        result.setdefault('warnings', []).append(f'{shaky[0]} of {shaky[1]} table cells were read with doubt: check the tables by eye.')
        return 'low_confidence'
    if tables is not None and tables < min(least, LOW_CONFIDENCE):     # good tables have 70 and more, pages on their side 40
        result.setdefault('warnings', []).append(
            f'The tables were read with low confidence ({tables:.1f} of 100): check them by eye.')
        return 'low_confidence'
    return 'ok'


def _words_text(data: dict) -> str:
    return ' '.join(t for t in data['text'] if t and t.strip())


def _numero(text: str, langs: str) -> str:
    """'№' read by Tesseract as 'Мо' / 'Ме' / 'Ne' before a number (Cyrillic languages)."""
    if not set(langs.split('+')) & tb._CYRILLIC_LANGS:
        return text
    return re.sub(r'(?<![^\W\d_])(?:Мо|Ме|Мe|Mo|Ne|Nе|М»|М°|N°)(?=\s*\d)', '№', text)


def _numero_words(data: dict, langs: str) -> None:
    """The same for single words, so that text, lines, words and tables agree: 'Ме' + '157' -> '№' + '157'."""
    if not set(langs.split('+')) & tb._CYRILLIC_LANGS:
        return
    line = [data[k] for k in ('block_num', 'par_num', 'line_num')]
    for i, word in enumerate(data['text'][:-1]):
        after = (data['text'][i + 1] or '').strip()
        if after[:1].isdigit() and all(k[i] == k[i + 1] for k in line) and _numero(f'{word} 1', langs) == '№ 1':
            data['text'][i] = '№'


def _find_tables(prepared: Image.Image, data: dict, langs: str):
    """(straightened image, grids, page words moved onto it) or None. Ruled grids first, then tables without rules."""
    try:
        if tb._has_rule(prepared):
            straight = tb._deskew(prepared)
            grids = tb._find_grids(straight)
            if grids:
                return straight, grids, tb._to_straight(data, prepared, straight)
        if tb._find_borderless(data) or tb._may_be_sparse(data):
            straight = tb._deskew(prepared)
            moved = tb._to_straight(data, prepared, straight)   # words as Tesseract split them on the page as scanned
            grids = tb._find_loose(moved, straight)
            if grids:
                return straight, grids, moved
    except Exception:  # noqa: BLE001 - tables are an extra: on any failure the page keeps its plain text
        return None
    return None


def _layer_words(data: dict, moved: dict | None, table_rows, grids, straight) -> list[tuple]:
    """(text, x, y, width, height) for every word. Inside a table these are the lines of its cells: their text is read
    more exactly than on the whole page, and their places are measured by the ink."""
    out, by_line = [], {}
    for i, text in enumerate(data['text']):
        text = (text or '').strip()
        if not text or float(data['conf'][i]) < 0:
            continue
        box = (data['left'][i], data['top'][i], data['width'][i], data['height'][i])
        if moved is not None:
            xc, yc = moved['left'][i] + box[2] / 2, moved['top'][i] + box[3] / 2
            if any(cols[0] <= xc <= cols[-1] and rows[0] <= yc <= rows[-1] for rows, cols in grids):
                continue
        line = tuple(data[k][i] for k in ('block_num', 'par_num', 'line_num'))
        by_line.setdefault(line, []).append((text, *box))
    for found in by_line.values():
        tall = max(f[4] for f in found)
        for text, x, y, w, h in found:
            if h < 0.5 * tall:      # a hyphen or a dot gets the height of the nearest full word
                near = min((f for f in found if f[4] >= 0.5 * tall), key=lambda f: abs(f[1] - x))
                y, h = near[2], near[4]
            out.append((text, x, y, w, h))
    for table, (rows, cols) in zip(table_rows, grids):
        for r, row in enumerate(table[:len(rows) - 1]):
            for c, cell in enumerate(row[:len(cols) - 1]):
                tokens = str(cell or '').split()
                if tokens:
                    corner = cols[c] + 5, rows[r] + 5
                    lines = _ink_lines(straight.crop((*corner, cols[c + 1] - 4, rows[r + 1] - 4)))
                    out += [(t, *_on_page(straight, x + corner[0], y + corner[1], w, h))
                            for t, x, y, w, h in _spread(tokens, lines)]
    return out


def _ink_lines(cell: Image.Image) -> list[tuple[int, int, int, int]]:
    """Lines of text in a table cell as (x, y, width, height); the whole cell when no ink is found."""
    ink = np.asarray(cell.convert('L').filter(ImageFilter.MedianFilter(3))) < 140
    out, start = [], None
    if ink.size:
        ink[:, ink.mean(axis=0) > 0.9] = False       # a piece of a rule at the edge
        full = np.append(ink.any(axis=1), False)
        for y, on in enumerate(full):
            if on and start is None:
                start = y
            elif not on and start is not None:
                xs = np.flatnonzero(ink[start:y].any(axis=0))
                out.append([int(xs[0]), start, int(xs[-1] - xs[0]) + 1, y - start])
                start = None
    tall = max((b[3] for b in out), default=0)
    lines = []
    for b in out:       # dots and accents belong to the letters next to them, specks to nothing
        if lines and (b[3] < 0.5 * tall or lines[-1][3] < 0.5 * tall) and b[1] - lines[-1][1] - lines[-1][3] < 0.4 * tall:
            a = lines[-1]
            x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
            x0, y0 = min(a[0], b[0]), min(a[1], b[1])
            lines[-1] = [x0, y0, x1 - x0, y1 - y0]
        else:
            lines.append(b)
    lines = [tuple(b) for b in lines if b[3] >= 0.5 * tall and b[3] >= 6]
    return lines or [(4, cell.height // 4, max(cell.width - 8, 8), max(cell.height // 2, 8))]


def _on_page(straight, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
    """A box on the straightened page -> the same place on the page as scanned."""
    a = math.radians(straight.info.get('deskew_angle', 0.0))
    cx, cy = straight.width / 2, straight.height / 2
    dx, dy = x + w / 2 - cx, y + h / 2 - cy
    return cx + dx * math.cos(a) - dy * math.sin(a) - w / 2, cy + dx * math.sin(a) + dy * math.cos(a) - h / 2, w, h


def _spread(tokens: list[str], lines: list[tuple]) -> list[tuple]:
    """The words of a cell over its lines, in proportion to the length of each line."""
    out, total, used, width = [], sum(map(len, tokens)), 0, sum(b[2] for b in lines)
    for n, b in enumerate(lines):
        limit, take = total * sum(x[2] for x in lines[:n + 1]) / width, []
        while tokens and (n == len(lines) - 1 or used + len(tokens[0]) / 2 <= limit):
            take.append(tokens[0])
            used += len(tokens[0])
            tokens = tokens[1:]
        if take:
            out.append((' '.join(take), *b))
    return out


def text_length(path: str, page: int) -> int:
    """Characters in the text layer that a PDF page already has."""
    pdf = pdfium.PdfDocument(path)
    try:
        return pdf[page - 1].get_textpage().count_chars()
    finally:
        pdf.close()


def ocr(img: Image.Image, langs: str, psm: str = 'auto', words: bool = False, find_tables: bool = True,
        code_alphabet: str = 'auto', layer: bool = False) -> dict:
    """`layer`: also '_layer', the words with their places for a searchable PDF, table cells as in `tables`."""
    scale = 1.0
    prepared = prepare(img)
    if prepared.width != img.width:
        scale = img.width / prepared.width
    data = _tess_data(prepared, langs, psm)
    doubts: list[str] = []
    if psm == 'auto' and not few(_words_text(data)):
        prepared, data, _, doubts = without_leaders(prepared, data, lambda page, one: _tess_data(page, langs, 'one-column' if one else psm))
    state, done = '', False     # `done`: an empty sheet or one small mark on it, another reading would find nothing
    if psm == 'auto' and few(_words_text(data)):
        state = look(prepared) if not _words_text(data) else ''
        box = marked_area(prepared) if state != 'blank' else None
        done = state == 'blank' or box is not None and only_there(prepared, box)
        if box and not sure_words(data) and (place := _one_place(prepared, box, langs)):
            data, done = place, True
        if not done and not is_photo(prepared):     # a photo has a better way: the sheet is cut out below
            words_at = [(x, y, x + w, y + h) for t, x, y, w, h in zip(data['text'], data['left'], data['top'], data['width'],
                                                                      data['height']) if (t or '').strip()]
            done = hopeless(prepared, words_at, lambda crop: _tess_data(crop, langs, 'single-block'))
    if few(_words_text(data)) and not done:      # pale print or coloured paper: once more with the marks darkened
        strong = stronger(prepared)
        if is_text(_tess_data(probe(strong), langs, psm), _words_text(data)):
            prepared, data = strong, _tess_data(strong, langs, psm)
            scale = img.width / prepared.width
    sheet = None
    photo = psm == 'auto' and not done and (few(_words_text(data)) or (mean(data) or 0) < LOW_CONFIDENCE) and is_photo(prepared)
    if photo and (sheet := _from_paper(prepare(img), data, langs)):
        prepared, data = prepare(img), sheet
        scale = img.width / prepared.width
        find_tables = False
    elif photo and (mean(data) or 0) < 40 and not any(float(c) >= LOW_CONFIDENCE for c in data['conf']):
        data['text'] = [''] * len(data['text'])     # the grain of a table, leaves, cloth: signs, but no text
    reordered = _page_lang_order(_words_text(data), langs) if not sheet else None
    if reordered:   # one more pass with the page's own language first
        data = _tess_data(prepared, reordered, psm)
        langs = reordered
    _numero_words(data, langs)
    found = _find_tables(prepared, data, langs) if find_tables and psm in ('auto', 'single-block') else None
    table_rows, boxes, kept, check = [], [], [], CodeCheck(code_alphabet)
    if found:
        straight, grids, moved = found
        for rows, cols in grids:
            before = len(check.cell_confs), check.cells, check.unsure
            crops = [[straight.crop((c0 + 5, r0 + 5, c1 - 4, r1 - 4)) for c0, c1 in zip(cols, cols[1:])]
                     for r0, r1 in zip(rows, rows[1:])]
            try:
                t = tb._fix_columns(tb._read_table(crops, langs, check))
            except tb.ConversionError:      # the page is not lost because of one table: its words stay in the text
                check.unread_tables += 1
                continue
            if tb._is_table(t):
                table_rows.append(t)
                boxes.append((cols[0], rows[0], cols[-1], rows[-1]))
                kept.append((rows, cols))
                if tb._rows_lost(moved, rows, cols):
                    check.lost_rows += 1
            else:
                del check.cell_confs[before[0]:]
                check.cells, check.unsure = before[1:]
    else:
        moved = None
    lost = read_missed(prepared, data, moved, boxes, lambda crop: _tess_data(crop, langs, 'single-block'), doubts) \
        if psm == 'auto' and find_tables and not photo and (_words_text(data) or done) else []
    lines, word_list, blocks = {}, [], []
    for i, text in enumerate(data['text']):
        text = (text or '').strip()
        conf = float(data['conf'][i])
        if not text or conf < 0:
            continue
        box = [round(v * scale) for v in (data['left'][i], data['top'][i], data['width'][i], data['height'][i])]
        key = (data['block_num'][i], data['par_num'][i], data['line_num'][i])
        seg = len(boxes)   # text before table k, or after the last one
        if moved is not None:
            xc = moved['left'][i] + data['width'][i] / 2
            yc = moved['top'][i] + data['height'][i] / 2
            if any(x0 <= xc <= x1 and y0 <= yc <= y1 for x0, y0, x1, y1 in boxes):
                key = None   # inside a table: the table's own cells replace these words in text
            else:
                seg = next((k for k, (x0, y0, x1, y1) in enumerate(boxes) if yc <= y1), len(boxes))
        if key is None:
            if words:
                word_list.append({'text': text, 'confidence': round(conf, 1), 'bbox': box})
            continue
        line = lines.setdefault(key, {'words': [], 'confs': [], 'boxes': [], 'seg': seg})
        line['words'].append(text)
        line['confs'].append(conf)
        line['boxes'].append(box)
        if words:
            word_list.append({'text': text, 'confidence': round(conf, 1), 'bbox': box})
    out_lines, paragraphs, last_par = [], [], None
    segs: list[list] = [[] for _ in range(len(boxes) + 1)]
    for key in sorted(lines):
        line = lines[key]
        x0 = min(b[0] for b in line['boxes'])
        y0 = min(b[1] for b in line['boxes'])
        x1 = max(b[0] + b[2] for b in line['boxes'])
        y1 = max(b[1] + b[3] for b in line['boxes'])
        text = ' '.join(line['words'])
        text = _numero(text, langs)
        out_lines.append({'text': text, 'confidence': round(sum(line['confs']) / len(line['confs']), 1),
                          'bbox': [x0, y0, x1 - x0, y1 - y0]})
        if key[:2] != last_par or not segs[line['seg']]:
            segs[line['seg']].append([])
            last_par = key[:2]
        segs[line['seg']][-1].append(text)
    all_confs = [c for line in lines.values() for c in line['confs']]
    # a page of tables only has no other confidence than that of their cells
    whole = sum(check.cell_confs) / len(check.cell_confs) if check.cell_confs else mean(data)
    text_parts, md_parts = [], []
    for k, paras in enumerate(segs):
        chunk = '\n\n'.join('\n'.join(p) for p in paras if p)
        if chunk:
            text_parts.append(chunk)
            md_parts.append(chunk)
        if k < len(table_rows):
            text_parts.append('\n'.join('\t'.join(r) for r in table_rows[k]))   # one table row per line
            md_parts.append(tb.table_to_markdown(table_rows[k]))
    result = {
        'text': '\n\n'.join(text_parts),
        'meanConfidence': round(sum(all_confs) / len(all_confs), 1) if all_confs else
        round(whole, 1) if table_rows and whole is not None else None,
        'lines': out_lines,
        'width': img.width,
        'height': img.height,
    }
    if not result['text']:
        result['_look'] = 'blank' if state == 'blank' else 'mark' if done else ''
    if table_rows:
        result['tables'] = table_rows
        result['_tables'] = whole
        result['_shaky'] = (check.unsure, check.cells) if check.shaky else None
        result['markdown'] = '\n\n'.join(md_parts)
    notes = check.warnings()
    if lost:
        result['unreadAreas'] = [[round(v * scale) for v in area] for area in lost]
        notes = [*notes, f'{len(lost)} place(s) on this page have lines of text that could not be read or were read with doubt, see "unreadAreas".']
    if doubts:
        result['doubtfulNumbers'] = list(dict.fromkeys(doubts))
        notes = [*notes, f'check these numbers from pale lines or beside rows of dots: {names(doubts)}']
    if notes:
        result['warnings'] = notes
    if reordered:
        result['languagesUsed'] = reordered.split('+')
    if layer:
        result['_layer'] = [(t, *(round(v * scale, 1) for v in box)) for t, *box in _layer_words(
            data, moved, table_rows, kept, straight if moved is not None else None)]
    if words:
        result['words'] = word_list
    return result
