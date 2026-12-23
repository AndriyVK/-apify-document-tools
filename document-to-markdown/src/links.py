"""Share links -> direct downloads: Google Drive, Docs, Sheets, Slides, Dropbox and GitHub.

People paste the address from the browser or the "Copy link" button; it opens a viewer page, not the file.
The same file is used by every Actor in this repo that downloads user files.
"""
from __future__ import annotations

import os
import re
import urllib.parse

_ID = r'([A-Za-z0-9_-]{15,})'
_GOOGLE_EXPORT = {'document': 'export?format=docx', 'spreadsheets': 'export?format=xlsx', 'presentation': 'export/pptx'}
_GOOGLE_HOSTS = ('drive.google.com', 'docs.google.com', 'drive.usercontent.google.com')


def direct_url(url: str) -> str:
    """The download address behind a share link; any other URL comes back unchanged."""
    try:
        p = urllib.parse.urlparse(url.strip())
        host = (p.hostname or '').lower().removeprefix('www.')
    except ValueError:
        return url
    q = urllib.parse.parse_qs(p.query)
    if host in ('drive.google.com', 'docs.google.com'):
        m = re.match(rf'/(document|spreadsheets|presentation)/(?:u/\d+/)?d/{_ID}', p.path)
        if m and not re.search(r'/(export|pub)(/|$)', p.path):
            return f'https://docs.google.com/{m.group(1)}/d/{m.group(2)}/{_GOOGLE_EXPORT[m.group(1)]}'
        m = re.match(rf'/file/(?:u/\d+/)?d/{_ID}', p.path)
        file_id = m.group(1) if m else (q.get('id') or [''])[0] if p.path in ('/open', '/uc') else ''
        if re.fullmatch(_ID, file_id):
            args = {'id': file_id, 'export': 'download', 'confirm': 't'}
            if q.get('resourcekey'):
                args['resourcekey'] = q['resourcekey'][0]
            return 'https://drive.usercontent.google.com/download?' + urllib.parse.urlencode(args)
    elif host == 'dropbox.com' and re.match(r'/(s|scl/fi)/', p.path):
        keep = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if k not in ('dl', 'raw')]
        return urllib.parse.urlunparse(p._replace(query=urllib.parse.urlencode(keep + [('dl', '1')])))
    elif host == 'github.com':
        m = re.match(r'/([^/]+)/([^/]+)/blob/(.+)', p.path)
        if m:
            return f'https://github.com/{m.group(1)}/{m.group(2)}/raw/{m.group(3)}'
    return url


def not_shared(url: str, status: int, content_type: str, disposition: str) -> str | None:
    """Google or Dropbox answers with a web page instead of the file: why, and what the user can do about it."""
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    if host == 'accounts.google.com':
        return 'the Google file is private: open Share and set "Anyone with the link" to Viewer'
    if host in _GOOGLE_HOSTS and not disposition and (status >= 400 or content_type.startswith('text/html')):
        if status == 200:   # the page "Quota exceeded": only files that very many people download (22.12.2026)
            return ('Google limits downloads of this file because too many people download it: make a copy in your '
                    'own Google Drive, share it and use the link of the copy')
        if status in (401, 403, 404, 410):
            return (f'Google has no such public file (HTTP {status}): check that it still exists and that Share is '
                    'set to "Anyone with the link"')
        return f'Google Drive did not answer (HTTP {status}): try again later'
    if (host == 'dropbox.com' or host.endswith('.dropbox.com')) and not disposition and (
            status >= 400 or content_type.startswith('text/html')):   # a deleted file: its page comes with HTTP 200
        return 'Dropbox has no such public file: check that it still exists and that the link is open to anyone'
    return None


def google_busy(url: str, status: int, content_type: str, disposition: str) -> bool:
    """A passing refusal of Google's servers: worth another try in some seconds."""
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    return host in _GOOGLE_HOSTS and (status == 429 or status >= 500)


def file_name(disposition: str, path: str) -> str:
    """Name from Content-Disposition (RFC 6266: filename* wins over filename), else the last part of the URL path."""
    m = re.search(r"filename\*\s*=\s*([\w-]*)'[^']*'([^;]+)", disposition, re.I)
    if m:
        try:
            name = urllib.parse.unquote(m.group(2).strip(' "'), encoding=m.group(1) or 'utf-8')
        except LookupError:
            name = urllib.parse.unquote(m.group(2).strip(' "'))
    else:
        m = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))', disposition, re.I)
        name = (m.group(1) or m.group(2) or '').strip(' \'"') if m else ''
    return os.path.basename(name.replace('\\', '/')) or os.path.basename(urllib.parse.unquote(path))
