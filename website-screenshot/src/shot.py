"""Website screenshots and PDFs with Playwright (Chromium)."""
from __future__ import annotations

import asyncio
import io
import re
import urllib.parse
from typing import Awaitable, Callable

from PIL import Image
from playwright.async_api import Browser, Error as PlaywrightError, Page, Route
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
# Long lines of code, scrolled on the screen, are wrapped: on paper they are cut. A site that opens a window over the page may fix the page itself
# in place: the block with most of the text is not floating, it is what the user wants
FOR_PAPER_JS = r"""
(hideFloating) => {
  const H = innerHeight, W = innerWidth, root = document.documentElement, body = document.body;
  const grow = [root, body], out = [], once = [], set = (el, k, v) => el.style.setProperty(k, v, 'important');
  // in its place, and still the frame for its own background: with 'static' that background would cover the page
  const stay = el => { set(el, 'position', 'relative'); set(el, 'inset', 'auto'); };
  const all = body ? body.innerText.length : 0;
  // widgets keep their parts in a shadow tree, which an ordinary search does not enter
  const deep = root => [...root.querySelectorAll('*')].flatMap(el => el.shadowRoot ? [el, ...deep(el.shadowRoot)] : [el]);
  for (const el of body ? deep(body) : []) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.position === 'fixed' && r.height > H && all > 400 && (el.innerText || '').length > all * 0.5) { stay(el); grow.push(el); }
    else if (s.position === 'fixed' && s.display !== 'none' && r.width && r.height) (r.top <= 5 && r.height < H * 0.25 && r.width > W * 0.5 ? once : out).push(el);
    else if (s.position === 'sticky') once.push(el);
    else if (el.scrollHeight > el.clientHeight + 200 && el.clientHeight > H * 0.6 && el.clientWidth > W * 0.4 && /auto|scroll|hidden/.test(s.overflowY)) grow.push(el);
    // a tall block that may scroll is not printed to its end
    if (r.height > H * 1.5 && /auto|scroll/.test(s.overflowY)) set(el, 'overflow', 'visible');
    if (/^pre(-wrap)?$/.test(s.whiteSpace) && el.closest('pre')) { set(el, 'white-space', 'pre-wrap'); set(el, 'overflow-wrap', 'anywhere'); set(el, 'min-width', '0'); set(el, 'max-width', '100%'); }
  }
  if (hideFloating) {
    for (const el of out) set(el, 'display', 'none');
    for (const el of once) if (getComputedStyle(el).position === 'fixed') set(el, 'position', 'absolute'); else stay(el);
  }
  // blocks around the one that scrolls are locked to the window too
  for (const el of [...grow]) for (let p = el && el.parentElement; p && p !== body; p = p.parentElement)
    if (p.clientHeight <= H * 1.05) grow.push(p);
  for (const el of new Set(grow)) if (el) { set(el, 'overflow', 'visible'); set(el, 'height', 'auto'); set(el, 'max-height', 'none'); }
  // Chromium loses the height of nested flex blocks on paper, and the footer lands on the text: a wrapper with one block in sight needs no flex
  for (const el of document.querySelectorAll('body *')) {
    if (el.getBoundingClientRect().height < H * 2 || !/flex|grid/.test(getComputedStyle(el).display)) continue;
    const seen = [...el.children].filter(c => { const r = c.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
    if (seen.length < 2) set(el, 'display', 'block');
  }
  return hideFloating ? out.length : 0;
}
"""
PRINT_SECS = 60        # for printing, besides timeoutSecs
PAPER = {'A3': (297, 420), 'A4': (210, 297), 'A5': (148, 210), 'Letter': (215.9, 279.4), 'Legal': (215.9, 355.6)}      # mm
MM = {'mm': 1, 'cm': 10, 'in': 25.4, 'px': 25.4 / 96}


def sheet_size(fmt: str, landscape: bool, margin: str) -> tuple[int, int]:
    """The part of a sheet inside its margins, in CSS pixels: the page is laid out in it, not in the width of the window."""
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(mm|cm|in|px)?\s*', str(margin))
    edges = 2 * (float(m[1]) * MM[m[2] or 'px'] if m else 10)
    width, height = PAPER.get(fmt, PAPER['A4'])[::-1 if landscape else 1]
    return tuple(max(200, round((side - edges) * 96 / 25.4)) for side in (width, height))


async def _for_paper(page: Page, sheet: tuple[int, int], hide: bool, media: str = 'print') -> int:
    """The page is prepared at the size of the sheet: a site has other bars there than in a wide window, and its side panels are out of
    sight. The scripts of the page are stopped for that moment: they would rebuild it for a phone, and the window is wide again after it."""
    window = page.viewport_size
    session = await page.context.new_cdp_session(page)
    try:
        await session.send('Emulation.setScriptExecutionDisabled', {'value': True})
        await page.set_viewport_size({'width': sheet[0], 'height': sheet[1]})
        await asyncio.sleep(0.2)
        return await page.evaluate(FOR_PAPER_JS, hide)
    finally:
        await page.set_viewport_size(window)
        await asyncio.sleep(0.1)
        await session.send('Emulation.setScriptExecutionDisabled', {'value': False})
        await session.detach()
        # the end of the session drops the media too; the same value is not sent twice, so another one goes first
        await page.emulate_media(media='print' if media == 'screen' else 'screen')
        await page.emulate_media(media=media)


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
            hidden += await _for_paper(page, sheet_size(opts['pdfFormat'], opts['pdfLandscape'], opts['pdfMargin']),
                                       opts['hideBanners'], 'screen' if opts['pdfScreenMedia'] else 'print')
        margin = opts['pdfMargin']
        numbers = {'display_header_footer': True, 'header_template': '<span></span>', 'footer_template': PAGE_NUMBERS} \
            if opts['pdfPageNumbers'] else {}
        limit = PRINT_SECS + opts['timeoutSecs']
        try:        # Playwright has no limit of its own here, and a page with dozens of huge photos is printed for minutes
            data = await asyncio.wait_for(page.pdf(
                format=opts['pdfFormat'], landscape=opts['pdfLandscape'], print_background=True,
                margin={k: margin for k in ('top', 'right', 'bottom', 'left')}, **numbers), limit)
        except asyncio.TimeoutError as e:
            raise ShotError(f'printing took longer than {limit} s: the page is too heavy (a larger timeoutSecs gives it more time)') from e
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
        try:
            await asyncio.wait_for(context.close(), 20)
        except (asyncio.TimeoutError, PlaywrightError):
            pass        # it is still printing; it goes with the browser
