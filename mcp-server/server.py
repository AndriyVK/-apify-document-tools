"""MCP server: document and media tools for AI agents, powered by the ai_admin Actors on Apify.

Tools: convert_document_to_markdown, convert_office_to_pdf, convert_pdf_or_images, transcribe_audio, ocr_images,
text_to_speech, screenshot_website, check_domains, extract_video_frames.
Each tool runs the matching Apify Actor synchronously with your own Apify API token (APIFY_TOKEN) and returns its
results. Usage is billed to your Apify account at the Actors' pay-per-event prices (see each Actor's Store page).

Run:  APIFY_TOKEN=... python server.py            (stdio transport)
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

API = 'https://api.apify.com/v2'
SYNC_TIMEOUT = 300  # Apify keeps synchronous runs open for up to 300 s

mcp = MCPServer(
    name='apify-document-tools',
    title='Document & media tools (Apify)',
    description='Convert PDFs, scans, Office files and images to Markdown, PDF/PDF-A or images, OCR, transcribe audio/video, '
                'text to speech, website screenshots, domain checks and video frames.',
    instructions='Give the tools public URLs of files. Results include Markdown text, JSON tables, download links '
                 'for produced files and transcripts. Requires the APIFY_TOKEN environment variable.',
    website_url='https://github.com/AndriyVK/-apify-document-tools',
    version='0.4.0',
)


async def _run_actor(actor: str, actor_input: dict[str, Any], max_charge_usd: float | None) -> list[dict]:
    token = os.environ.get('APIFY_TOKEN')
    if not token:
        raise RuntimeError('Set the APIFY_TOKEN environment variable (Apify Console → Settings → API & Integrations).')
    params = {'timeout': str(SYNC_TIMEOUT - 10), 'format': 'json', 'clean': '1'}
    if max_charge_usd:
        params['maxTotalChargeUsd'] = str(max_charge_usd)
    async with httpx.AsyncClient(timeout=SYNC_TIMEOUT + 30) as client:
        r = await client.post(f'{API}/acts/{actor.replace("/", "~")}/run-sync-get-dataset-items',
                              params=params, json=actor_input, headers={'Authorization': f'Bearer {token}'})
    if r.status_code >= 400:
        raise RuntimeError(f'Apify returned HTTP {r.status_code}: {r.text[:300]}')
    return r.json()


def _urls(urls: list[str]) -> list[dict[str, str]]:
    return [{'url': u} for u in urls if u and u.strip()]


@mcp.tool(description='Convert documents to Markdown for LLMs: PDF (text and scanned, OCR), images, DOCX/DOC, '
                      'XLSX/XLS, PPTX/PPT, ODT, RTF, HTML. Returns Markdown, tables as JSON rows and optional RAG chunks. '
                      'ocr_languages: e.g. ["eng", "ukr"]; page_range like "1-3, 5" (only those pages are charged); password '
                      'for protected PDFs; remove_headers_footers drops repeated page headers, footers and page numbers. '
                      'Price: $2 per 1,000 text pages, $4 per 1,000 OCR pages.')
async def convert_document_to_markdown(urls: list[str], ocr_languages: list[str] | None = None,
                                       chunk_size: int = 0, page_range: str = '', password: str = '',
                                       remove_headers_footers: bool = False,
                                       max_charge_usd: float = 1.0) -> list[dict]:
    inp = {'sources': _urls(urls), 'ocrLanguages': ocr_languages or ['eng'], 'chunkSize': chunk_size,
           'removeHeadersFooters': remove_headers_footers}
    if page_range:
        inp['pageRange'] = page_range
    if password:
        inp['password'] = password
    return await _run_actor('ai_admin/document-to-markdown', inp, max_charge_usd)


@mcp.tool(description='Convert Word, Excel, PowerPoint, OpenDocument, RTF, HTML and images to PDF, or to archival '
                      'PDF/A-2b with pdf_a=true; merge_into_one also returns a single merged PDF. Returns download links. '
                      'Price: from $8 per 1,000 documents.')
async def convert_office_to_pdf(urls: list[str], pdf_a: bool = False, merge_into_one: bool = False,
                                max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/office-to-pdf',
                            {'sources': _urls(urls), 'pdfA': pdf_a, 'mergeIntoOne': merge_into_one}, max_charge_usd)


@mcp.tool(description='Render PDF pages to png/jpg/webp/tiff (dpi, pages like "1-3,5"), convert images between '
                      'formats incl. iPhone HEIC, or turn images into PDF (output_format="pdf"). Returns download links. '
                      'Price: from $2 per 1,000 produced images or pages.')
async def convert_pdf_or_images(urls: list[str], output_format: str = 'png', dpi: int = 150, pages: str = '',
                                max_width: int = 0, max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/pdf-image-converter',
                            {'sources': _urls(urls), 'outputFormat': output_format, 'dpi': dpi, 'pages': pages,
                             'maxWidth': max_width}, max_charge_usd)


@mcp.tool(description='Transcribe audio or video files (MP3, WAV, M4A, MP4, MOV, WebM…) to text, timestamped '
                      'segments and SRT/VTT subtitle links with Whisper large-v3; 99 languages, language="" detects it. '
                      'podcast_feeds: RSS feed URLs (newest episodes); word_timestamps: start/end of every word; '
                      'translate_to (e.g. "uk", "en"): translated text and subtitles; summarize: summary, key points '
                      'and action items (free). Price: $6 per 1,000 audio minutes; translation adds one audio minute '
                      'per minute.')
async def transcribe_audio(urls: list[str] | None = None, language: str = '', vocabulary: str = '',
                           podcast_feeds: list[str] | None = None, max_episodes_per_feed: int = 1,
                           word_timestamps: bool = False, translate_to: str = '', summarize: bool = False,
                           max_charge_usd: float = 1.0) -> list[dict]:
    inp = {'sources': _urls(urls or []), 'language': language, 'vocabulary': vocabulary,
           'wordTimestamps': word_timestamps, 'summarize': summarize}
    if podcast_feeds:
        inp.update(podcastFeeds=podcast_feeds, maxEpisodesPerFeed=max_episodes_per_feed)
    if translate_to:
        inp['translateTo'] = translate_to
    return await _run_actor('ai_admin/audio-transcriber', inp, max_charge_usd)


@mcp.tool(description='OCR: extract text from images (PNG, JPG, WebP, TIFF, HEIC) and scanned PDF pages; returns text '
                      'per page plus lines with confidence and bounding boxes. languages: Tesseract codes, e.g. '
                      '["eng", "ukr"]; pages like "1-3". Price: from $4 per 1,000 images or pages.')
async def ocr_images(urls: list[str], languages: list[str] | None = None, pages: str = '', auto_rotate: bool = False,
                     max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/image-to-text-ocr',
                            {'sources': _urls(urls), 'languages': languages or ['eng'], 'pages': pages,
                             'autoRotate': auto_rotate}, max_charge_usd)


@mcp.tool(description='Text to speech: turn text, or the text of PDF/DOCX/HTML files (urls), into natural neural speech '
                      '(MP3/WAV/OGG) with SRT subtitles; 37 voices in 23 languages incl. 3 Ukrainian, e.g. '
                      '"uk_UA-tetiana-high", "en_US-john-medium", "de_DE-thorsten-high". Returns download links. '
                      'Price: from $8 per 1,000 audio minutes (from $40 for high-quality voices).')
async def text_to_speech(text: str = '', urls: list[str] | None = None, voice: str = 'en_US-john-medium',
                         speed: float = 1.0, audio_format: str = 'mp3', subtitles: bool = True,
                         max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/text-to-speech',
                            {'text': text, 'sources': _urls(urls or []), 'voice': voice, 'speed': speed,
                             'format': audio_format, 'subtitles': subtitles}, max_charge_usd)


@mcp.tool(description='Screenshot web pages (full page, desktop/tablet/mobile, png/jpeg/webp) or save them as PDF '
                      '(image_format="pdf"); html renders your own HTML instead of urls; selector captures one element. '
                      'Cookie banners are hidden. Returns download links. Price: from $4 per 1,000 pages.')
async def screenshot_website(urls: list[str] | None = None, html: str = '', image_format: str = 'png',
                             device: str = 'desktop', full_page: bool = True, selector: str = '',
                             max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/website-screenshot',
                            {'urls': _urls(urls or []), 'html': html, 'format': image_format, 'device': device,
                             'fullPage': full_page, 'selector': selector}, max_charge_usd)


@mcp.tool(description='Check domains in bulk: WHOIS/RDAP (registrar, creation and expiry dates, days left), DNS '
                      '(A, AAAA, MX, NS, TXT, CNAME, SOA) and the SSL certificate (issuer, valid to, days left). '
                      'Price: $3 per 1,000 domains.')
async def check_domains(domains: list[str], whois: bool = True, dns: bool = True, ssl: bool = True,
                        max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/domain-whois-dns-ssl',
                            {'domains': [d for d in domains if d and d.strip()], 'whois': whois, 'dns': dns,
                             'ssl': ssl}, max_charge_usd)


@mcp.tool(description='Extract frames from videos (MP4, MOV, WebM…) with timecodes: mode "count" (frame_count evenly '
                      'spaced), "interval" (every interval_seconds), "timestamps" (e.g. ["00:01:05", "90"]), "scenes" '
                      '(scene changes) or "keyframes"; start_time/end_time (e.g. "1:30") limit the part of the video; '
                      'skip_blank_frames drops black or single-colour frames; plus a free contact sheet. Good input for vision models. '
                      'Returns download links. Price: $2 per 1,000 frames.')
async def extract_video_frames(urls: list[str], mode: str = 'count', frame_count: int = 6,
                               interval_seconds: float = 10, timestamps: list[str] | None = None,
                               image_format: str = 'jpg', max_width: int = 0, start_time: str = '',
                               end_time: str = '', skip_blank_frames: bool = False,
                               max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/video-frame-extractor',
                            {'sources': _urls(urls), 'mode': mode, 'frameCount': frame_count,
                             'intervalSeconds': interval_seconds, 'timestamps': timestamps or [],
                             'format': image_format, 'maxWidth': max_width, 'startTime': start_time,
                             'endTime': end_time, 'skipBlankFrames': skip_blank_frames}, max_charge_usd)



@mcp.tool(description='Video transcripts and subtitles from links: YouTube (videos, Shorts), TikTok, Instagram Reels, '
                      'Facebook, X, Vimeo and 1,000+ sites. Uses the video\'s captions when it has them, otherwise '
                      'Whisper speech recognition; optional translation (translate_to, e.g. "uk", "en", "es"); '
                      'SRT/VTT subtitle links. Price: $6 per 1,000 videos (captions or up to 3 minutes of speech); '
                      'longer speech and translation are charged per minute.')
async def transcribe_video_links(video_urls: list[str], translate_to: str = '', language: str = '',
                                 use_captions: bool = True, max_duration_minutes: int = 60,
                                 max_charge_usd: float = 1.0) -> list[dict]:
    return await _run_actor('ai_admin/social-video-transcript',
                            {'videoUrls': [u for u in video_urls if u and u.strip()], 'translateTo': translate_to,
                             'language': language, 'useCaptions': use_captions,
                             'maxDurationMinutes': max_duration_minutes}, max_charge_usd)


if __name__ == '__main__':
    mcp.run()
