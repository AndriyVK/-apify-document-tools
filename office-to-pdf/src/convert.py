"""Office/HTML/image -> PDF with LibreOffice, one soffice call per document family."""
from __future__ import annotations

import mmap
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time

from .changes import HIDDEN, NOT_HIDDEN, deleted_left, may_have_changes, settle_docx, settle_odt
from .docx_rows import free_rows
from .letters import FONTS, rare_arabic
from .notes import lost_separators

# Family -> LibreOffice PDF export filter
FAMILIES = {
    'writer': ('writer_pdf_Export', {'.doc', '.docx', '.docm', '.dot', '.dotx', '.odt', '.ott', '.rtf', '.txt',
                                     '.wpd', '.html', '.htm', '.xhtml', '.md'}),
    'calc': ('calc_pdf_Export', {'.xls', '.xlsx', '.xlsm', '.xlsb', '.ods', '.ots', '.csv'}),
    'impress': ('impress_pdf_Export', {'.ppt', '.pptx', '.pptm', '.pps', '.ppsx', '.odp', '.otp'}),
    'draw': ('draw_pdf_Export', {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp', '.svg', '.odg',
                                 '.vsd', '.vsdx'}),
}
EXT_FAMILY = {ext: fam for fam, (_, exts) in FAMILIES.items() for ext in exts}
SUPPORTED_EXT = set(EXT_FAMILY)

BY_CONTENT_TYPE = {
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': '.docx',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': '.xlsx',
    'application/vnd.openxmlformats-officedocument.presentationml.presentation': '.pptx',
    'application/msword': '.doc', 'application/vnd.ms-excel': '.xls', 'application/vnd.ms-powerpoint': '.ppt',
    'application/vnd.oasis.opendocument.text': '.odt', 'application/vnd.oasis.opendocument.spreadsheet': '.ods',
    'application/vnd.oasis.opendocument.presentation': '.odp', 'application/rtf': '.rtf', 'text/rtf': '.rtf',
    'text/html': '.html', 'text/plain': '.txt', 'text/csv': '.csv', 'image/png': '.png', 'image/jpeg': '.jpg',
    'image/tiff': '.tiff', 'image/gif': '.gif', 'image/webp': '.webp', 'image/svg+xml': '.svg',
}

PER_FILE = 180      # seconds without a new file after which LibreOffice is stopped
SLOW = 'conversion timed out (file too large or damaged)'
MEDIA = 'sound or video of the presentation was left out: PDF/A does not allow it'
MEDIA_LEFT = 'sound or video may be left inside: check this file before you archive it as PDF/A'
UNREADABLE = 'LibreOffice could not open this file (damaged, password-protected or not the stated format)'


class ConversionError(Exception):
    pass


def detect_ext(path: str, name_hint: str = '', content_type: str = '') -> str:
    for candidate in (name_hint, path):
        ext = os.path.splitext(candidate.split('?')[0])[1].lower()
        if ext in SUPPORTED_EXT:
            return ext
    ct = content_type.split(';')[0].strip().lower()
    if ct in BY_CONTENT_TYPE:
        return BY_CONTENT_TYPE[ct]
    with open(path, 'rb') as f:
        head = f.read(8)
    if head.startswith(b'%PDF'):
        raise ConversionError('the file is already a PDF')
    if head.startswith(b'\x89PNG'):
        return '.png'
    if head.startswith(b'\xff\xd8'):
        return '.jpg'
    if head.startswith(b'{\\rtf'):
        return '.rtf'
    if head.startswith(b'\xd0\xcf\x11\xe0'):
        return '.doc'  # OLE container (doc/xls/ppt): LibreOffice detects the real type itself
    raise ConversionError(f'unsupported file type (name {name_hint!r}, content type {content_type!r})')


ZIP_EXT = {'.docx', '.docm', '.dotx', '.xlsx', '.xlsm', '.xlsb', '.pptx', '.pptm', '.ppsx', '.odt', '.ott', '.ods',
           '.ots', '.odp', '.otp', '.odg', '.vsdx'}
OLE_EXT = {'.doc', '.dot', '.xls', '.ppt', '.pps', '.vsd'}


def check_signature(path: str, ext: str) -> None:
    """LibreOffice imports unreadable binaries as plain text; refuse them instead of producing (and charging for) junk."""
    with open(path, 'rb') as f:
        head = f.read(8)
    if ext in ZIP_EXT and not head.startswith(b'PK'):
        raise ConversionError(f'not a valid {ext} file (damaged or wrong extension)')
    if ext in OLE_EXT and not head.startswith(b'\xd0\xcf\x11\xe0') and not head.startswith(b'PK'):
        raise ConversionError(f'not a valid {ext} file (damaged or wrong extension)')
    if ext == '.rtf' and not head.startswith(b'{\\rtf'):
        raise ConversionError('not a valid .rtf file (damaged or wrong extension)')


def _filter(family: str, pdfa: bool) -> str:
    name = FAMILIES[family][0]
    if pdfa:  # PDF/A-2b; without ExportNotes=false the comments of reviewers get into the file, and it is not valid PDF/A
        return f'pdf:{name}:{{"SelectPdfVersion":{{"type":"long","value":"2"}},"ExportNotes":{{"type":"boolean","value":"false"}}}}'
    return f'pdf:{name}'


def _made(path: str, outdir: str, suffix: str = '.pdf') -> bool:
    out = _out(path, outdir, suffix)
    return os.path.exists(out) and os.path.getsize(out) > 0


def _soffice(paths: list[str], target: str, outdir: str, per_file: float = PER_FILE, fonts: str | None = None) -> bool:
    """One LibreOffice for all the paths, in their order; `fonts` is a file of font settings. True when it was stopped because one file took longer than `per_file` seconds."""
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not soffice:
        raise ConversionError('LibreOffice is not available')
    suffix = '.' + target.split(':')[0]
    profile = tempfile.mkdtemp(prefix='lo-profile-')
    process = subprocess.Popen([soffice, f'-env:UserInstallation=file://{profile}', '--headless', '--norestore',
                                '--convert-to', target, '--outdir', outdir, *paths],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                               env={**os.environ, 'FONTCONFIG_FILE': fonts} if fonts else None)
    try:
        ready, since = 0, time.monotonic()
        while True:
            try:
                process.wait(timeout=1)
                return False
            except subprocess.TimeoutExpired:
                now = sum(_made(p, outdir, suffix) for p in paths)
                if now != ready:
                    ready, since = now, time.monotonic()
                elif time.monotonic() - since > per_file:
                    return True
    finally:
        try:        # soffice is a script: the program itself is its child, and all of them must go
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        shutil.rmtree(profile, ignore_errors=True)


def _run(paths: list[str], target: str, outdir: str, fonts: str | None = None) -> dict[str, ConversionError]:
    """Converts all the paths; one that crashes or hangs LibreOffice does not take the others with it. Returns path -> error."""
    suffix = '.' + target.split(':')[0]
    errors: dict[str, ConversionError] = {}

    def alone(path: str) -> None:
        slow = _soffice([path], target, outdir, fonts=fonts)
        if not _made(path, outdir, suffix):
            errors[path] = ConversionError(SLOW if slow else UNREADABLE)

    todo = list(paths)
    while todo:
        slow = _soffice(todo, target, outdir, fonts=fonts)
        last = max((i for i, p in enumerate(todo) if _made(p, outdir, suffix)), default=-1)
        for p in todo[:max(last, 0)]:       # passed over while the others were converted
            if not _made(p, outdir, suffix):
                alone(p)
        if last + 1 == len(todo):
            break
        suspect, todo = todo[last + 1], todo[last + 2:]     # LibreOffice stopped here
        if slow:
            errors[suspect] = ConversionError(SLOW)
        else:
            alone(suspect)
    return errors


def _prepare(path: str, ext: str, show: bool = False) -> list[str]:
    """Places LibreOffice would print wrong are corrected before the conversion. On any trouble the file stays as it is."""
    warnings: list[str] = []
    steps = {'.docx': (free_rows, settle_docx), '.odt': (settle_odt,), '.ott': (settle_odt,)}
    copy = path + '.fixed'
    if ext in ('.docx', '.docm', '.dotx'):
        try:
            warnings += lost_separators(path)
        except Exception:  # noqa: BLE001 - only a note
            pass
    for step in steps.get('.docx' if ext in ('.docm', '.dotx') else ext, ()):
        try:
            if step is free_rows:
                done = step(path, copy)
            else:
                done, found = step(path, copy, show)
                warnings += found
            if done:
                os.replace(copy, path)
        except Exception:  # noqa: BLE001 - an odd file is converted as before
            pass
        finally:
            if os.path.exists(copy):
                os.remove(copy)
    return warnings


def _older(inputs: list[tuple[str, str]], workdir: str, show: bool, notes: dict[str, list[str]]) -> dict[str, str]:
    """DOC and RTF with tracked changes go through OpenDocument, where the changes can be hidden. path -> file to print instead."""
    def suspicious(path: str, ext: str) -> bool:
        try:
            return may_have_changes(path, ext)
        except Exception:  # noqa: BLE001 - an odd file is converted as before
            return False
    paths = [p for p, ext in inputs if suspicious(p, ext)]
    if not paths:
        return {}
    _run(paths, 'odt', workdir)
    out = {}
    for p in paths:
        odt = _out(p, workdir, '.odt')
        if _made(p, workdir, '.odt'):
            notes[p] = _prepare(odt, '.odt', show)
            if HIDDEN in notes[p]:
                out[p] = odt
    return out


def convert_all(inputs: list[tuple[str, str]], outdir: str, *, pdfa: bool = False, show_changes: bool = False,
                notes: dict[str, list[str]] | None = None) -> dict[str, str | ConversionError]:
    """inputs: (path, ext) with unique base names. Returns path -> output PDF path or ConversionError; notes gets path -> warnings."""
    notes = {} if notes is None else notes
    with tempfile.TemporaryDirectory() as workdir:
        for path, ext in inputs:
            notes[path] = _prepare(path, ext, show_changes)
        instead = _older(inputs, workdir, show_changes, notes)
        results = _convert(inputs, instead, outdir, pdfa)
        for path, result in results.items():
            try:
                if HIDDEN in notes[path] and isinstance(result, str) and deleted_left(instead.get(path, path), result):
                    notes[path] = [NOT_HIDDEN if n == HIDDEN else n for n in notes[path]]
            except Exception:  # noqa: BLE001 - the PDF itself is ready
                pass
    for path, result in results.items() if pdfa else ():
        try:
            if isinstance(result, str) and drop_media(result):
                notes[path].append(MEDIA)
        except Exception:  # noqa: BLE001 - the PDF itself is ready
            notes[path].append(MEDIA_LEFT)
    return results


def _fonts(path: str, ext: str) -> str | None:
    """Other font settings for a file with Arabic letters that the usual ones would take from two fonts."""
    try:
        return FONTS if os.path.exists(FONTS) and rare_arabic(path, ext) else None
    except Exception:  # noqa: BLE001 - an odd file is converted as before
        return None


def _convert(inputs: list[tuple[str, str]], instead: dict[str, str], outdir: str, pdfa: bool) -> dict[str, str | ConversionError]:
    results: dict[str, str | ConversionError] = {}
    groups: dict[tuple[str, str | None], list[str]] = {}
    for path, ext in inputs:
        groups.setdefault((EXT_FAMILY[ext], _fonts(path, ext)), []).append(path)
    for (family, fonts), paths in groups.items():
        errors = _run([instead.get(p, p) for p in paths], _filter(family, pdfa), outdir, fonts)
        for p in paths:
            results[p] = errors.get(instead.get(p, p)) or _out(p, outdir)
    return results


def _out(path: str, outdir: str, suffix: str = '.pdf') -> str:
    return os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + suffix)


def drop_media(path: str) -> int:
    """PDF/A does not allow sound and video, LibreOffice puts them in from presentations. Takes them out, the picture on the page stays."""
    with open(path, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if re.search(rb'/Subtype\s*/Screen\b', data) is None:
            return 0
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, NameObject
    reader, dropped = PdfReader(path), 0
    writer = PdfWriter(clone_from=reader)
    writer.pdf_header = reader.pdf_header
    for page in writer.pages:
        old = page.get('/Annots')
        old = old.get_object() if old is not None else []
        new = ArrayObject(a for a in old if a.get_object().get('/Subtype') != '/Screen')
        if len(new) != len(old):
            dropped += len(old) - len(new)
            for a in old:
                if a.get_object().get('/Subtype') == '/Screen':     # the tree of tags still points here: the file itself must go
                    for key in ('/A', '/AA', '/MK'):
                        a.get_object().pop(key, None)
            if new:
                page[NameObject('/Annots')] = new
            else:
                del page['/Annots']
    writer.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)
    copy = path + '.tmp'
    with open(copy, 'wb') as f:
        writer.write(f)
    os.replace(copy, path)
    return dropped


def pdf_pages(path: str) -> int:
    from pypdf import PdfReader
    return len(PdfReader(path).pages)


def merge(paths: list[str], dest: str) -> int:
    from pypdf import PdfWriter
    writer = PdfWriter()
    for p in paths:
        writer.append(p)
    with open(dest, 'wb') as f:
        writer.write(f)
    return len(writer.pages)
