"""Safe download of user-supplied URLs (same rules as the other Actors in this repo)."""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
import urllib.parse

import httpx

from .links import direct_url, file_name, google_busy, not_shared

MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_REDIRECTS = 5


class DownloadError(Exception):
    pass


def _is_public_host(host: str) -> bool:
    """False if the host resolves to a private address. Unresolvable hosts are left to the HTTP client to fail
    (behind an HTTP proxy only the proxy resolves names)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


async def download(client: httpx.AsyncClient, url: str, dest: str) -> tuple[str, str]:
    """Returns (file name hint, content type). Redirects are followed by hand so every hop is checked."""
    url = direct_url(url)
    waits = [2, 5, 10]
    for _ in range(MAX_REDIRECTS + 1 + len(waits)):
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise DownloadError('only http(s) URLs are supported')
        if not await asyncio.to_thread(_is_public_host, parsed.hostname):
            raise DownloadError('the URL points to a private address')
        resp = await client.send(client.build_request('GET', url), stream=True)
        if resp.is_redirect and resp.headers.get('location'):
            await resp.aclose()
            url = urllib.parse.urljoin(url, resp.headers['location'])
            continue
        h = resp.headers
        if waits and google_busy(url, resp.status_code, h.get('content-type', ''), h.get('content-disposition', '')):
            await resp.aclose()
            await asyncio.sleep(waits.pop(0))
            continue
        break
    else:
        raise DownloadError('too many redirects')
    async with contextlib.aclosing(resp) as r:
        disposition = r.headers.get('content-disposition', '')
        problem = not_shared(str(r.url), r.status_code, r.headers.get('content-type', ''), disposition)
        if problem:
            raise DownloadError(problem)
        if r.status_code >= 400:
            raise DownloadError(f'download failed: HTTP {r.status_code}')
        size = 0
        with open(dest, 'wb') as f:
            async for chunk in r.aiter_bytes(1 << 16):
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise DownloadError(f'file is larger than {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB')
                f.write(chunk)
        return file_name(disposition, str(r.url.path)), r.headers.get('content-type', '')
