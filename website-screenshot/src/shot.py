"""Website screenshots and PDFs with Playwright (Chromium)."""
from __future__ import annotations

import asyncio
import io
import re
import urllib.parse
from typing import Awaitable, Callable

from PIL import Image
from playwright.async_api import Browser, Error as PlaywrightError, Route
from pypdf import PdfReader, PdfWriter

DEVICES = {
    'desktop': {'viewport': {'width': 1920, 'height': 1080}},
    'laptop': {'viewport': {'width': 1366, 'height': 768}},
    'tablet': 'iPad Pro 11',
    'mobile': 'iPhone 15 Pro',
    'android': 'Galaxy S24',
}
# Cookie and consent banners: hidden only when they float over the page (fixed or sticky)
HIDE_BANNERS_JS = r"""
() => {
  const re = /(cookie|consent|gdpr|cmp|onetrust|cookiebot|didomi|usercentrics|privacy-banner|cc-window|qc-cmp)/i;
  let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el);
    if (s.position !== 'fixed' && s.position !== 'sticky') continue;
    const tag = `${el.id} ${typeof el.className === 'string' ? el.className : ''} ${el.getAttribute('aria-label') || ''}`;
    if (re.test(tag)) { el.style.setProperty('display', 'none', 'important'); n++; }
  }
  document.documentElement.style.overflow = 'auto';
  document.body && (document.body.style.overflow = 'auto');
  return n;
}
"""
SCROLL_JS = r"""
async (maxHeight) => {
  const step = Math.max(window.innerHeight * 0.8, 400);
  for (let y = 0; y < Math.min(document.body.scrollHeight, maxHeight); y += step) {
    window.scrollTo(0, y);
    await new Promise(r => setTimeout(r, 150));
  }
  window.scrollTo(0, 0);
  await new Promise(r => setTimeout(r, 300));
}
"""
MAX_FULL_HEIGHT = 20000
# A page for paper. One locked to the height of the window grows to its content, else only its first screen is printed. A floating block
# is printed on every sheet over the text: a bar at the top stays once, where the page has it, the others (chats, pop-ups) are left out.
# Long lines of code, scrolled on the screen, are wrapped: on paper they are cut
FOR_PAPER_JS = r"""
(hideFloating) => {
  const H = innerHeight, W = innerWidth, root = document.documentElement, body = document.body;
  const grow = [root, body], out = [], once = [], set = (el, k, v) => el.style.setProperty(k, v, 'important');
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.position === 'fixed' && s.display !== 'none' && r.width && r.height) (r.top <= 5 && r.height < H * 0.25 && r.width > W * 0.5 ? once : out).push(el);
    else if (s.position === 'sticky') once.push(el);
    else if (el.scrollHeight > el.clientHeight + 200 && el.clientHeight > H * 0.6 && el.clientWidth > W * 0.4 && /auto|scroll|hidden/.test(s.overflowY)) grow.push(el);
    if (el.tagName === 'PRE' && s.whiteSpace === 'pre') { set(el, 'white-space', 'pre-wrap'); set(el, 'overflow-wrap', 'anywhere'); }
  }
  if (hideFloating) {
    for (const el of out) set(el, 'display', 'none');
    for (const el of once) set(el, 'position', getComputedStyle(el).position === 'fixed' ? 'absolute' : 'static');
  }
  // blocks around the one that scrolls are locked to the window too
  for (const el of [...grow]) for (let p = el && el.parentElement; p && p !== body; p = p.parentElement)
    if (p.clientHeight <= H * 1.05) grow.push(p);
  for (const el of new Set(grow)) if (el) { set(el, 'overflow', 'visible'); set(el, 'height', 'auto'); set(el, 'max-height', 'none'); }
  return hideFloating ? out.length : 0;
}
"""
BLOCK_TITLES = re.compile(r'^(?:just a moment|attention required|access (?:to this page has been )?denied|are you a (?:human|robot)|'
                          r'robot or human|verify(?:ing)? you are (?:a )?human|security check|pardon our interruption|ddos-guard)', re.I)
CONTENT_JS = r"""
() => [(document.body ? document.body.innerText : '').trim().length,
       document.querySelectorAll('img, svg, canvas, video, iframe, picture, input, button').length]
"""
PAGE_NUMBERS = ('<div style="width:100%;font-size:8px;text-align:center;color:#555">'
                '<span class="pageNumber"></span> / <span class="totalPages"></span></div>')
# The network of a fresh container can still be settling when the first page opens: such errors go away on a retry
PASSING_ERRORS = ('ERR_NETWORK_CHANGED', 'ERR_CONNECTION_RESET', 'ERR_CONNECTION_CLOSED', 'ERR_EMPTY_RESPONSE',
                  'ERR_NETWORK_IO_SUSPENDED', 'ERR_INTERNET_DISCONNECTED')


class ShotError(Exception):
    pass


def device_options(playwright, device: str, width: int, height: int, dark: bool) -> dict:
    spec = DEVICES.get(device, DEVICES['desktop'])
    opts = dict(playwright.devices[spec]) if isinstance(spec, str) else dict(spec)
    opts.pop('default_browser_type', None)
    if device in ('desktop', 'laptop') and width:
        opts['viewport'] = {'width': width, 'height': height or opts['viewport']['height']}
    opts['color_scheme'] = 'dark' if dark else 'light'
    opts['ignore_https_errors'] = True
    return opts


async def _open(page, url: str, wait_until: str):
    """page.goto with up to two more attempts after a passing network error."""
    for pause in (1, 3, None):
        try:
            return await page.goto(url, wait_until=wait_until)
        except PlaywrightError as e:
            if pause is None or not any(x in str(e) for x in PASSING_ERRORS):
                raise
        await asyncio.sleep(pause)


def warnings_for(status: int | None, title: str, content: tuple[int, int]) -> list[str]:
    """What is saved may be not the page the user wanted: a block page looks like any other PDF."""
    out = []
    if BLOCK_TITLES.match(title.strip()):
        out.append(f'the site answered {status or "with"} "{title.strip()[:60]}": this is a block page, not the page itself')
    elif status in (401, 403, 429, 503):
        out.append(f'the site answered {status}: this may be a block page, not the page itself')
    elif status and status >= 400:
        out.append(f'the site answered {status}: this is its error page')
    if not out and content[0] == 0 and content[1] == 0:
        out.append('the page is empty')
    return out


def without_empty_end(data: bytes) -> bytes:
    """Sheets at the end with neither text nor pictures are dropped."""
    pages = PdfReader(io.BytesIO(data)).pages
    keep = len(pages)
    while keep > 1 and _empty(pages[keep - 1]):
        keep -= 1
    if keep == len(pages):
        return data
    writer = PdfWriter(clone_from=io.BytesIO(data))
    for n in range(len(pages) - 1, keep - 1, -1):
        writer.remove_page(n)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _empty(page) -> bool:
    resources = page.get('/Resources') or {}
    if (resources.get_object().get('/XObject') if resources else None) or page.extract_text().strip():
        return False
    contents = page.get_contents()
    # lines, curves and shadings are drawings; plain rectangles are the background
    return not contents or not re.search(rb'(?:^|\s)(?:l|c|v|y|sh|S|s)\s', contents.get_data())


def merge_pdfs(files: list[tuple[str, str]], dest: str) -> int:
    """(path, title) of every PDF -> one file with a bookmark for each. Returns the number of sheets."""
    writer = PdfWriter()
    for path, title in files:
        writer.append(path, outline_item=title[:120], import_outline=False)
    with open(dest, 'wb') as f:
        writer.write(f)
    return len(writer.pages)


async def _take(page, target: dict, opts: dict, status: int | None, answers: dict[str, int], blocked: list[str]) -> dict:
    """The page that is open -> the picture or PDF of it."""
    if opts['scroll']:
        await page.evaluate(SCROLL_JS, MAX_FULL_HEIGHT)
    hidden = await page.evaluate(HIDE_BANNERS_JS) if opts['hideBanners'] else 0
    if opts['css']:
        await page.add_style_tag(content=opts['css'])
    if opts['delayMs']:
        await asyncio.sleep(opts['delayMs'] / 1000)
    fmt = opts['format']
    if fmt == 'pdf':
        await page.emulate_media(media='screen' if opts['pdfScreenMedia'] else 'print')
        if 'url' in target:         # own HTML is printed as it is written: its floating header may be meant for every sheet
            hidden += await page.evaluate(FOR_PAPER_JS, opts['hideBanners'])
        margin = opts['pdfMargin']
        numbers = {'display_header_footer': True, 'header_template': '<span></span>', 'footer_template': PAGE_NUMBERS} \
            if opts['pdfPageNumbers'] else {}
        data = await page.pdf(format=opts['pdfFormat'], landscape=opts['pdfLandscape'], print_background=True,
                              margin={k: margin for k in ('top', 'right', 'bottom', 'left')}, **numbers)
        if 'url' in target and not numbers:
            data = await asyncio.to_thread(without_empty_end, data)
        ctype = 'application/pdf'
    else:
        shot_fmt = 'jpeg' if fmt == 'jpeg' else 'png'
        kw = {'type': shot_fmt}
        if shot_fmt == 'jpeg':
            kw['quality'] = opts['quality']
        if opts['selector']:
            el = await page.query_selector(opts['selector'])
            if not el:
                raise ShotError(f'selector "{opts["selector"]}" was not found on the page')
            data = await el.screenshot(**kw)
        else:
            full = opts['fullPage']
            if full:
                h = await page.evaluate('() => document.documentElement.scrollHeight')
                if h > MAX_FULL_HEIGHT:  # very long pages: clip instead of a giant image
                    vw = page.viewport_size['width']
                    kw['clip'] = {'x': 0, 'y': 0, 'width': vw, 'height': MAX_FULL_HEIGHT}
            data = await page.screenshot(full_page=full, **kw)
        ctype = f'image/{shot_fmt}'
        if fmt == 'webp':
            buf = io.BytesIO()
            Image.open(io.BytesIO(data)).save(buf, 'WEBP', quality=opts['quality'])
            data, ctype = buf.getvalue(), 'image/webp'
    size = None
    if fmt != 'pdf':
        with Image.open(io.BytesIO(data)) as im:
            size = im.size
    status = answers.get(page.url.split('#')[0], status)      # of the page that is saved: it can differ from the first one
    title = await page.title()
    notes = warnings_for(status, title, await page.evaluate(CONTENT_JS)) if 'url' in target else []
    return {'data': data, 'contentType': ctype, 'title': title, **({'warnings': notes} if notes else {}), 'finalUrl': page.url,
            'status': status, 'width': size[0] if size else None, 'height': size[1] if size else None,
            'bannersHidden': hidden, 'blockedRequests': len(blocked)}


async def capture(browser: Browser, ctx_opts: dict, target: dict, opts: dict,
                  host_ok: Callable[[str], Awaitable[bool]]) -> dict:
    """target: {'url': ...} or {'html': ...}. Returns {'data': bytes, 'contentType', 'title', 'finalUrl', 'status',
    'width', 'height', 'bannersHidden'}."""
    context = await browser.new_context(**ctx_opts)
    blocked = []

    async def guard(route: Route) -> None:
        url = route.request.url
        scheme = urllib.parse.urlparse(url).scheme
        if scheme in ('data', 'blob', 'about'):
            return await route.continue_()
        host = urllib.parse.urlparse(url).hostname or ''
        if scheme not in ('http', 'https') or not await host_ok(host):
            blocked.append(url[:200])
            return await route.abort('blockedbyclient')
        await route.continue_()

    await context.route('**/*', guard)
    page = await context.new_page()
    answers: dict[str, int] = {}
    page.on('response', lambda r: answers.update({r.url: r.status}) if r.request.is_navigation_request() and r.frame == page.main_frame else None)
    page.set_default_timeout(opts['timeoutSecs'] * 1000)
    try:
        status = None
        if 'url' in target:
            try:
                resp = await _open(page, target['url'], opts['waitUntil'])
            except PlaywrightError as e:
                if blocked and blocked[0].split('#')[0] == target['url'].split('#')[0]:
                    raise ShotError('the URL points to a private address') from e
                if 'Timeout' in str(e) and opts['waitUntil'] == 'networkidle':
                    resp = None  # pages that never go idle (chat widgets, analytics) still get captured
                else:
                    raise ShotError('page did not load: ' + str(e).splitlines()[0][:200]) from e
            status = resp.status if resp else None
        else:
            await page.set_content(target['html'], wait_until='load')
        if 'url' in target and status in (403, 503):      # "Just a moment...": many sites open the page itself in a few seconds
            for _ in range(12):
                try:
                    if not BLOCK_TITLES.match((await page.title()).strip()):
                        break
                except PlaywrightError:
                    pass        # it is going there right now
                await asyncio.sleep(0.5)
        for left in (3, 2, 1, 0):
            try:
                return await _take(page, target, opts, status, answers, blocked)
            except PlaywrightError as e:        # the page went to another one by itself, for example after "Loading"
                if not left or 'context was destroyed' not in str(e):
                    raise
                await page.wait_for_load_state('load')
                await asyncio.sleep(1)
    except PlaywrightError as e:
        raise ShotError(str(e).splitlines()[0][:300]) from e
    finally:
        await context.close()
