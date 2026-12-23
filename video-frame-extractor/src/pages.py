"""Video pages (TikTok, Facebook) -> the video file, with yt-dlp. Both sites answer without a proxy."""
from __future__ import annotations

import os
import re
import urllib.parse

from .download import DownloadError

MAX_PAGE_BYTES = 500 * 1024 * 1024
SITES = {'tiktok': ('tiktok.com',), 'facebook': ('facebook.com', 'fb.watch', 'fb.com')}
UNSUPPORTED = {'YouTube': ('youtube.com', 'youtu.be'), 'Instagram': ('instagram.com',),
               'X (Twitter)': ('x.com', 'twitter.com')}


def _on(host: str, hosts: tuple) -> bool:
    return any(host == h or host.endswith('.' + h) for h in hosts)


def site(url: str) -> str | None:
    """'tiktok' or 'facebook' for a page to open with yt-dlp, None for a file link; other video sites raise."""
    try:
        host = (urllib.parse.urlparse(url.strip()).hostname or '').lower()
    except ValueError as e:
        raise DownloadError('this is not a valid link') from e
    for name, hosts in SITES.items():
        if _on(host, hosts):
            return name
    for name, hosts in UNSUPPORTED.items():
        if _on(host, hosts):
            raise DownloadError(f'{name} pages are not supported (not charged): give a TikTok or Facebook video link, '
                                'a Google Drive or Dropbox share link, or a direct link to the video file')
    return None


class _Quiet:
    def debug(self, msg):
        pass

    info = warning = error = debug


def _clean(err: Exception) -> str:
    msg = re.sub(r'\x1b\[[0-9;]*m', '', str(err)).removeprefix('ERROR: ').split('; please report')[0].strip()
    if 'login' in msg.lower() or 'private' in msg.lower():
        return 'the video is private or needs a login'
    return msg[:300] or type(err).__name__


def download_page(url: str, dest: str) -> str:
    """Saves the page's video to dest (picture up to 1080p; sound is not needed) and returns a file name."""
    import yt_dlp   # only page links need it: file links start without its import time
    opts = {'quiet': True, 'no_warnings': True, 'noprogress': True, 'noplaylist': True, 'playlistend': 1,
            'extract_flat': 'in_playlist', 'socket_timeout': 30, 'retries': 2, 'logger': _Quiet(),
            'format': 'bv*/b', 'format_sort': ['res:1080'], 'max_filesize': MAX_PAGE_BYTES,
            'outtmpl': dest.replace('%', '%%') + '.page.%(ext)s'}
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            data = y.extract_info(url.strip(), download=True) or {}
    except Exception as e:  # noqa: BLE001 - yt-dlp raises many kinds; all mean "this video failed"
        raise DownloadError(_clean(e)) from e
    if data.get('_type') == 'playlist' or data.get('entries'):
        raise DownloadError('this is a profile or a playlist: give a link to a single video')
    folder, base = os.path.split(dest)
    files = [os.path.join(folder, f) for f in os.listdir(folder)
             if f.startswith(base + '.page.') and not f.endswith('.part')]
    if not files or not os.path.getsize(files[0]):
        raise DownloadError(f'no video file at this link (the limit is {MAX_PAGE_BYTES // (1024 * 1024)} MB)')
    os.replace(files[0], dest)
    return f"{data.get('id') or 'video'}.mp4"
