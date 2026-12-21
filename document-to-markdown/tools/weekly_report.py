"""Weekly health report for the published Actors (read-only, plus one default-input run each).

Usage: python tools/weekly_report.py [--positions-only]
--positions-only: catalogue data and search positions only, no default-input runs (free).
For every Actor: build/notice status, users (7/30/90 days), store search positions, rating, x402 eligibility,
public run outcomes over 30 days, and a fresh run on the default input (the same check as Apify's daily auto-test).
Exit code 1 if any Actor has a notice or a failing default-input run. Auth as in deploy.py.
"""
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deploy import call  # noqa: E402

ACTORS = {
    'rjJ9rgDEj2QDspQ0M': ['document to markdown', 'pdf to markdown', 'docx to markdown', 'pdf ocr', 'ocr ukrainian',
                          'excel to markdown', 'Document to Markdown for AI', 'extract tables from pdf',
                          'pdf to json', 'rag chunks', 'scanned pdf', 'word to markdown'],
    'gwRuM7Y7jiidFkCRC': ['office to pdf', 'docx to pdf', 'word to pdf', 'excel to pdf', 'pdf/a',
                          'Office to PDF & PDF/A', 'pdfa', 'document to pdf', 'pdf converter', 'pptx to pdf',
                          'xlsx to pdf'],
    'l9zg7OIxw7cNXE8Fx': ['pdf to image', 'pdf to png', 'pdf to jpg', 'heic to jpg', 'image converter',
                          'image to pdf', 'PDF to Image & Image Converter', 'pdf thumbnail', 'pdf preview',
                          'compress images', 'image resize', 'webp to jpg'],
    'tTTOPBHdN4zAQBFNq': ['audio transcription', 'speech to text', 'mp3 to text', 'video to text', 'srt subtitles',
                          'ukrainian transcription', 'Audio & Video Transcriber', 'audio to text', 'transcribe audio',
                          'podcast transcription', 'mp4 to text'],
    'lcAfhM4QO9m0EPyjq': ['image to text', 'ocr', 'ocr ukrainian', 'extract text from image', 'Image to Text OCR',
                          'invoice ocr', 'table ocr', 'extract table from image', 'cyrillic ocr', 'ocr tesseract'],
    'oEbOsViJ6a0qEL1bp': ['text to speech', 'tts', 'ukrainian text to speech', 'text to mp3', 'Text to Speech',
                          'russian text to speech', 'polish text to speech', 'speech synthesis', 'voice generator'],
    '9qKqnDJhNhXyABJ3T': ['website screenshot', 'screenshot', 'html to pdf', 'html to image', 'Website Screenshot',
                          'url to pdf', 'screenshot api', 'webpage to pdf', 'web page screenshot', 'url to image'],
    'Shg1h0yVMsZRc6w0x': ['whois', 'dns lookup', 'ssl certificate', 'domain checker', 'Domain WHOIS DNS SSL',
                          'ssl checker', 'whois lookup', 'domain expiry', 'bulk whois', 'mx records'],
    'KVtLbTPknEOj0543A': ['video frames', 'extract frames', 'video thumbnail', 'scene detection', 'Video Frame Extractor',
                          'keyframes', 'video to images', 'frame extraction', 'video screenshots'],
    'schj3W39co6dWaBaP': ['youtube transcript', 'video transcript', 'tiktok transcript', 'youtube subtitles',
                          'translate video', 'Video Transcript & Translation', 'youtube translation',
                          'video translation', 'translate youtube video', 'reels to text', 'instagram transcript'],
    'xFyXgsGKGKPeM2kU2': ['google news', 'google news scraper', 'news scraper', 'news', 'news api', 'headlines',
                          'ukrainian news', 'news monitoring'],
}


def report(actor_id, queries) -> bool:
    act = call('GET', f'/acts/{actor_id}')
    full = f"{act['username']}/{act['name']}"
    s = act['stats']
    print(f"\n=== {full}: public={act['isPublic']} notice={act.get('notice')} "
          f"build={act['taggedBuilds']['latest']['buildNumber']}")
    print(f"users: 7d={s.get('totalUsers7Days')} 30d={s.get('totalUsers30Days')} 90d={s.get('totalUsers90Days')} "
          f"all={s.get('totalUsers')}; runs all={s.get('totalRuns')}")
    # Runs by other accounts (paying users and Apify's daily test) over 30 days. The Store listing does not carry
    # this field, so it was always empty there; a jump here is the first sign of a real user (frames, 10.12.2026).
    pub = s.get('publicActorRunStats30Days') or {}
    print(f"other accounts' runs 30d: total={pub.get('TOTAL', 0)} failed={pub.get('FAILED', 0)} "
          f"aborted={pub.get('ABORTED', 0)} timed-out={pub.get('TIMED-OUT', 0)}")

    listing = None
    # Since 30.11.2026 the Store API returns at most 100 items per page and `total` is only the page size:
    # walk up to 3 pages (top 300) and report the position among them.
    print('store search positions (top 300):')
    for q in queries:
        pos, seen = None, 0
        for off in (0, 100, 200):
            d = call('GET', f'/store?limit=100&offset={off}&search=' + urllib.parse.quote(q))
            for i, x in enumerate(d['items']):
                if pos is None and f"{x['username']}/{x['name']}".lower() == full.lower():
                    pos, listing = off + i + 1, x
            seen += len(d['items'])
            if pos or len(d['items']) < 100:
                break
        print(f"  {q!r}: {pos or '-'} of {'300+' if seen >= 300 else seen}")
    if listing:
        print(f"store listing: rating={listing.get('actorReviewRating')} ({listing.get('actorReviewCount')} reviews), "
              f"bookmarks={listing.get('bookmarkCount')}, x402={listing.get('isWhiteListedForAgenticPayments')}")

    if '--positions-only' in sys.argv:   # catalogue only: no runs, nothing charged
        return True
    run = call('POST', f'/acts/{actor_id}/runs?waitForFinish=120')
    while run['status'] in ('READY', 'RUNNING'):
        time.sleep(5)
        run = call('GET', f"/actor-runs/{run['id']}?waitForFinish=60")
    items = call('GET', f"/datasets/{run['defaultDatasetId']}/items?clean=1") or []
    ok = run['status'] == 'SUCCEEDED' and bool(items) and not items[0].get('error')
    print(f"default-input run: {run['status']}, {(run.get('stats') or {}).get('runTimeSecs', 0):.0f}s, "
          f"items={len(items)} -> {'OK' if ok else 'PROBLEM'} (run {run['id']})")
    return ok and act.get('notice') in (None, 'NONE')


def main():
    results = [report(a, q) for a, q in ACTORS.items()]
    if not all(results):
        sys.exit(1)


if __name__ == '__main__':
    main()
