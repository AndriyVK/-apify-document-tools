"""Apify Actor: bulk OCR of images and scanned PDFs (Tesseract), text + lines + words with confidence."""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time

import httpx
from apify import Actor

from .barcodes import read_codes
from .download import DownloadError, download
from .ocr import (OcrError, count_pages, detect_kind, iter_pages, judge, ocr, read_document, rotate_upright, rotation_hint,
                  text_length)
from .report import Report, ReportError
from .searchable import SearchablePdf

EVENT_IMAGE = 'image'
LANGS = {'eng', 'ukr', 'rus', 'deu', 'fra', 'spa', 'ita', 'por', 'pol', 'nld', 'ces', 'slk', 'tur', 'ron', 'hun',
         'bul', 'ell', 'swe', 'nor', 'dan', 'fin', 'lit', 'lav', 'est', 'hrv', 'srp', 'slv', 'bel', 'kaz', 'vie',
         'ind', 'heb', 'ara', 'hin', 'chi_sim', 'chi_tra', 'jpn', 'kor'}


def _sources(inp: dict) -> list[str]:
    urls = []
    for item in inp.get('sources') or []:
        url = item.get('url') if isinstance(item, dict) else item
        if isinstance(url, str) and url.strip():
            urls.append(url.strip())
    return urls


async def _save(store, key: str | None, pdf: SearchablePdf | None) -> None:
    if pdf is not None and pdf.pages:
        await store.set_value(key, await asyncio.to_thread(pdf.save), content_type='application/pdf')


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        urls = _sources(inp)
        if not urls:
            await Actor.fail(status_message='Input "sources" is empty: add at least one image or PDF URL.')
            return
        try:
            report = Report(inp)
        except ReportError as e:
            await Actor.fail(status_message=f'Input {e}.')
            return
        langs = [str(x).strip() for x in (inp.get('languages') or ['eng']) if str(x).strip()]
        unknown = [x for x in langs if x not in LANGS]
        if unknown or not langs:
            await Actor.fail(status_message=f'Unknown language code(s): {", ".join(unknown) or "none given"}.')
            return
        lang = '+'.join(langs)
        psm = str(inp.get('layout') or 'auto')
        pages = str(inp.get('pages') or '')
        with_lines = bool(inp.get('includeLines', True))
        with_words = bool(inp.get('includeWords', False))
        alphabet = str(inp.get('codeAlphabet') or 'auto')
        make_pdf = bool(inp.get('searchablePdf', False))
        store = await Actor.open_key_value_store() if make_pdf else None
        auto_rotate = bool(inp.get('autoRotate', False))
        with_codes = bool(inp.get('detectCodes', False))
        with_fields = bool(inp.get('extractFields', False))
        date_order = str(inp.get('dateOrder') or 'auto')
        replace_layer = bool(inp.get('replaceTextLayer', False))

        charging = Actor.get_charging_manager()
        ok = failed = done = 0
        with tempfile.TemporaryDirectory() as tmp:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=20),
                                         headers={'User-Agent': 'image-to-text-ocr (Apify Actor)'}) as client:
                for idx, url in enumerate(urls, 1):
                    left = charging.calculate_max_event_charge_count_within_limit(EVENT_IMAGE)
                    if left == 0:
                        Actor.log.warning('Maximum charge per run reached, remaining files were skipped.')
                        for rest in urls[idx - 1:]:
                            report.skipped(rest, 'maximum charge per run reached')
                        break
                    src = os.path.join(tmp, f'in-{idx:04d}')
                    pdf = key = pdf_url = None
                    read = 0
                    try:
                        name, _ = await download(client, url, src)
                        kind = await asyncio.to_thread(detect_kind, src)
                        page_iter = iter_pages(src, kind, pages, left)
                        if make_pdf:
                            stem = os.path.splitext(name or '')[0]
                            pdf = await asyncio.to_thread(SearchablePdf, src, kind, stem, replace_layer)
                            key = f'{idx:04d}-{re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.")[:60] or "scan"}.pdf'
                            pdf_url = await store.get_public_url(key)
                        while True:
                            nxt = await asyncio.to_thread(next, page_iter, None)
                            if nxt is None:
                                break
                            page, total, img = nxt
                            rotated = 0
                            if auto_rotate:
                                img, rotated = await asyncio.to_thread(rotate_upright, img)
                            started = time.monotonic()
                            res = await asyncio.to_thread(ocr, img, lang, psm, with_words or with_fields,
                                                          code_alphabet=alphabet, layer=make_pdf)
                            if not auto_rotate and (hint := await asyncio.to_thread(rotation_hint, img, res)):
                                res.setdefault('warnings', []).append(hint)
                            status = await asyncio.to_thread(judge, img, res, report.limit)
                            codes = await asyncio.to_thread(read_codes, img) if with_codes or with_fields else []
                            if with_codes:
                                res['codes'] = codes
                            if with_fields:
                                used = '+'.join(res.get('languagesUsed') or langs)
                                res['fields'], notes = await asyncio.to_thread(
                                    read_document, img, used, res['words'], codes, date_order, started)
                                if notes:
                                    res.setdefault('warnings', []).extend(notes)
                                if not with_words:
                                    res.pop('words')
                            if make_pdf:
                                own = await asyncio.to_thread(text_length, src, page) if kind == 'pdf' else 0
                                await asyncio.to_thread(pdf.add, page, img, rotated, res.pop('_layer'), own)
                                res['pdfUrl'] = pdf_url
                            item = {'url': url, 'fileName': name or None, 'kind': kind, 'page': page,
                                    'totalPages': total, 'languages': langs, 'status': status, **res}
                            if auto_rotate:
                                item['rotated'] = rotated
                            if not with_lines:
                                item.pop('lines')
                            await Actor.push_data(item)
                            # One event per OCR'd image or page, after the result is saved
                            await Actor.charge(EVENT_IMAGE)
                            done += 1
                            read += 1
                            report.page(url, page, status, res['meanConfidence'], res['text'])
                            if res.get('unreadAreas'):
                                report.unread_area(url, page, len(res['unreadAreas']))
                            if res.get('doubtfulNumbers'):
                                report.check_numbers(url, page, res['doubtfulNumbers'])
                        await _save(store, key, pdf)
                        if left is not None and read >= left:
                            wanted = await asyncio.to_thread(count_pages, src, kind, pages)
                            if wanted > read:
                                report.skipped(url, f'maximum charge per run reached: {read} of {wanted} pages were read')
                        report.end_of_file(url, name or '')
                    except (DownloadError, OcrError, httpx.HTTPError) as e:
                        await _save(store, key, pdf)      # the pages that were read before the error
                        failed += 1
                        report.error(url, str(e) or type(e).__name__)
                        await Actor.push_data({'url': url, 'status': 'error', 'error': str(e) or type(e).__name__})
                        continue
                    ok += 1
        result = report.result()
        await Actor.set_value('REPORT', result)
        message = f'OCR done: {done} image(s)/page(s) from {ok} file(s){report.summary()}, failed {failed}.'
        if report.fail and not result['passed']:        # everything is saved: only the state of the run tells CI to stop
            await Actor.fail(status_message=f'Check not passed, {result["problemCount"]} problem(s), see REPORT. {message}')
            return
        await Actor.set_status_message(message)
