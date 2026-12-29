"""Local checks of src.shot against a local test site. Usage (from the Actor folder): python -m tests.check

Set LOCAL_CHROME to a Chromium binary if Playwright's own browser is not installed.
"""
import asyncio
import functools
import http.server
import io
import os
import sys
import tempfile
import threading

import pypdfium2 as pdfium
from PIL import Image
from playwright.async_api import async_playwright

from src.shot import ShotError, capture, device_options, merge_pdfs

PAGES = {
    '/long.html': """<html><body style="margin:0">
        <div id="hero" style="height:600px;background:#00f">hero</div>
        <div style="height:3000px;background:linear-gradient(#0f0,#ff0)"></div>
        <div id="cookie-banner" style="position:fixed;bottom:0;left:0;right:0;height:120px;background:#f00">We use cookies</div>
        <img id="lazy" loading="lazy" src="/pixel.png" style="width:50px;height:50px">
        </body></html>""",
    '/dark.html': """<html><head><style>body{background:#fff} @media (prefers-color-scheme: dark){body{background:#000}}
        </style></head><body style="height:400px"></body></html>""",
    '/embeds-private.html': """<html><body style="background:#0f0"><img src="http://10.0.0.1/x.png">
        <img src="http://169.254.169.254/latest/meta-data/"></body></html>""",
    '/locked.html': '<html style="height:100%;overflow:hidden"><body style="height:100%;margin:0;overflow:hidden">'
        '<div style="height:100%;overflow:hidden"><main style="height:100%;overflow-y:auto">'
        + ''.join(f'<p style="height:60px">Paragraph{n}</p>' for n in range(120)) + '</main></div></body></html>',
    '/floating.html': '<body style="margin:0"><header style="position:fixed;top:0;left:0;right:0;height:50px">TOPBAR</header>'
        '<div style="position:fixed;bottom:0;right:0;width:400px;height:400px;background:#fff">CHATBOX</div>'
        + ''.join(f'<p style="height:60px">Paragraph{n}</p>' for n in range(80)) + '<pre>' + 'word ' * 100 + 'ENDOFLINE</pre></body>',
    '/block.html': '<title>Just a moment...</title><body>Checking your browser</body>',
    '/empty.html': '<title>x</title><body></body>',
    '/jump.html': '<title>first</title><body style="height:9000px"><script>setTimeout(() => location.href = "/locked.html", 400)</script></body>',
    '/tail.html': '<title>t</title><body style="margin:0"><p>TEXT</p><div style="height:2500px"></div></body>',
}
FLAKY = {'left': 1}      # /flaky.html drops the first connection
PRIVATE = {'10.0.0.1', '169.254.169.254', 'private.test'}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/pixel.png':
            buf = io.BytesIO()
            Image.new('RGB', (1, 1), 'white').save(buf, 'PNG')
            body, ctype = buf.getvalue(), 'image/png'
        elif self.path == '/flaky.html' and FLAKY.pop('left', None):
            self.close_connection = True      # no answer at all: the browser reports an empty response
            return
        elif self.path == '/flaky.html':
            body, ctype = b'<title>ok</title>', 'text/html'
        elif self.path in PAGES:
            body, ctype = PAGES[self.path].encode(), 'text/html'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


async def host_ok(host):
    return host not in PRIVATE


OPTS = {'format': 'png', 'fullPage': True, 'selector': '', 'waitUntil': 'load', 'delayMs': 0, 'scroll': True,
        'hideBanners': True, 'css': '', 'quality': 85, 'timeoutSecs': 20, 'pdfFormat': 'A4', 'pdfLandscape': False,
        'pdfScreenMedia': False, 'pdfMargin': '10mm', 'pdfPageNumbers': False}


async def main():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    bad = 0

    def check(name, cond, info=''):
        nonlocal bad
        bad += not cond
        print(f"{'OK ' if cond else 'BAD'} {name} {info}")

    async with async_playwright() as pw:
        kw = {'executable_path': os.environ['LOCAL_CHROME']} if os.environ.get('LOCAL_CHROME') else {}
        browser = await pw.chromium.launch(**kw)
        desk = device_options(pw, 'desktop', 0, 0, False)
        shot = functools.partial(capture, browser, desk, host_ok=host_ok)
        img = lambda r: Image.open(io.BytesIO(r['data'])).convert('RGB')  # noqa: E731

        r = await shot({'url': base + '/long.html'}, OPTS)
        im = img(r)
        check('full page png', r['contentType'] == 'image/png' and im.height >= 3600 and im.width == 1920,
              f'{im.size}, status {r["status"]}')
        check('cookie banner hidden', r['bannersHidden'] == 1 and im.getpixel((960, 1020))[0] < 200,
              f'pixel {im.getpixel((960, 1020))}')
        r = await shot({'url': base + '/long.html'}, {**OPTS, 'fullPage': False, 'hideBanners': False})
        im = img(r)
        check('viewport only, banner kept', im.size == (1920, 1080) and im.getpixel((960, 1020)) == (255, 0, 0),
              f'{im.size} {im.getpixel((960, 1020))}')
        r = await shot({'url': base + '/long.html'}, {**OPTS, 'selector': '#hero', 'format': 'jpeg'})
        im = img(r)
        check('selector #hero as jpeg', r['contentType'] == 'image/jpeg' and im.size == (1920, 600), str(im.size))
        try:
            await shot({'url': base + '/long.html'}, {**OPTS, 'selector': '#nope'})
            check('missing selector -> error', False)
        except ShotError as e:
            check('missing selector -> error', True, str(e))
        r = await shot({'url': base + '/long.html'}, {**OPTS, 'format': 'webp', 'fullPage': False})
        check('webp', r['data'][:4] == b'RIFF' and r['data'][8:12] == b'WEBP')
        r = await shot({'url': base + '/long.html'}, {**OPTS, 'format': 'pdf'})
        pdf = pdfium.PdfDocument(r['data'])
        check('pdf A4, several pages', r['data'][:4] == b'%PDF' and len(pdf) >= 3
              and abs(pdf[0].get_width() - 595) < 2, f'{len(pdf)} pages, width {pdf[0].get_width():.0f}')
        def words(res):
            doc = pdfium.PdfDocument(res['data'])
            return [p.get_textpage().get_text_range() for p in doc]
        PDF = {**OPTS, 'format': 'pdf'}
        for screen in (False, True):
            t = words(await shot({'url': base + '/locked.html'}, {**PDF, 'pdfScreenMedia': screen}))
            check('page locked to the window is printed whole', all(f'Paragraph{n}' in ''.join(t) for n in range(120)), f'{len(t)} pages')
        t = words(await shot({'url': base + '/floating.html'}, PDF))
        check('floating blocks do not cover the sheets', ''.join(t).count('TOPBAR') == 1 and 'CHATBOX' not in ''.join(t)
              and all(f'Paragraph{n}' in ''.join(t) for n in range(80)), f'{len(t)} pages')
        check('long line of code is wrapped', 'ENDOFLINE' in ''.join(t) and ''.join(t).count('word') == 100)
        t = words(await shot({'url': base + '/floating.html'}, {**PDF, 'hideBanners': False}))
        check('floating blocks stay when asked', sum('CHATBOX' in x for x in t) == len(t))
        t = words(await shot({'html': PAGES['/floating.html']}, PDF))
        check('own HTML is printed as it is written', sum('TOPBAR' in x for x in t) == len(t) > 1)
        t = words(await shot({'url': base + '/tail.html'}, PDF))
        check('empty sheets at the end are dropped', len(t) == 1 and 'TEXT' in t[0], f'{len(t)}')
        t = words(await shot({'url': base + '/locked.html'}, {**PDF, 'pdfPageNumbers': True}))
        check('page numbers', all(f'{n + 1} / {len(t)}' in x for n, x in enumerate(t)))
        r = await shot({'url': base + '/jump.html'}, PDF)
        check('page that goes to another one', 'Paragraph119' in ''.join(words(r)), r['finalUrl'])
        for page, why in (('/block.html', 'block page'), ('/empty.html', 'empty'), ('/missing', '404')):
            r = await shot({'url': base + page}, OPTS)
            check(f'{page} -> warning', any(why in w for w in r.get('warnings', [])), str(r.get('warnings')))
        check('no warning for a usual page', 'warnings' not in await shot({'url': base + '/long.html'}, OPTS))
        with tempfile.TemporaryDirectory() as tmp:
            parts = []
            for n in ('/locked.html', '/tail.html'):
                parts.append((f'{tmp}/{len(parts)}.pdf', n))
                open(parts[-1][0], 'wb').write((await shot({'url': base + n}, PDF))['data'])
            total = merge_pdfs(parts, f'{tmp}/all.pdf')
            doc = pdfium.PdfDocument(f'{tmp}/all.pdf')
            check('one PDF with bookmarks', total == len(doc) and [b.get_title() for b in doc.get_toc()] == [n for _, n in parts], f'{total}')
        fonts = ''.join(f'<p style="font-family:{f}">API 123 Привіт <b>API Привіт</b></p>' for f in
                        ('system-ui', 'ui-monospace', 'sans-serif', 'serif', 'monospace', 'Roboto, sans-serif'))
        data = (await shot({'html': '<meta charset="utf-8">' + fonts}, {**OPTS, 'format': 'pdf'}))['data']
        check('Latin and Cyrillic in the same font', b'Liberation' in data and not any(
            f in data for f in (b'Loma', b'Tlwg', b'Kinnari')), 'run in the Actor image' if b'Loma' in data else '')
        r = await shot({'url': base + '/flaky.html'}, OPTS)
        check('passing network error -> retry', r['title'] == 'ok' and r['status'] == 200 and not FLAKY)
        mob = device_options(pw, 'mobile', 0, 0, False)
        r = await capture(browser, mob, {'url': base + '/long.html'}, {**OPTS, 'fullPage': False}, host_ok)
        check('mobile iPhone 15 Pro (393 css px x3)', img(r).width == 1179, str(img(r).size))
        dark = device_options(pw, 'desktop', 800, 600, True)
        r = await capture(browser, dark, {'url': base + '/dark.html'}, {**OPTS, 'fullPage': False}, host_ok)
        check('dark mode + custom viewport', img(r).getpixel((10, 10)) == (0, 0, 0) and img(r).size == (800, 600))
        r = await shot({'html': '<h1 style="color:#f00">Hello</h1><title>T1</title>'}, {**OPTS, 'fullPage': False})
        check('raw HTML input', r['title'] == 'T1' and r['status'] is None)
        r = await shot({'url': base + '/embeds-private.html'}, OPTS)
        check('private sub-requests blocked', r['blockedRequests'] == 2, f'{r["blockedRequests"]}')
        r = await shot({'html': '<img src="http://169.254.169.254/latest/meta-data/">'}, OPTS)
        check('private request from raw HTML blocked', r['blockedRequests'] == 1)
        for url, why in (('http://private.test/', 'private address'), (base + '/missing', None),
                         ('http://no-such-host.invalid/', 'did not load')):
            try:
                r = await shot({'url': url}, {**OPTS, 'timeoutSecs': 10})
                check(f'{url}', why is None and r['status'] == 404, f'status {r["status"]}')
            except ShotError as e:
                check(f'{url} -> error', why is not None and why in str(e), str(e)[:80])
        await browser.close()
    srv.shutdown()
    print('FAILED' if bad else 'ALL OK', bad)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    asyncio.run(main())
