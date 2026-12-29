"""What a Word document says and what LibreOffice prints: tracked changes, fields linked to a property, a contents field that starts
inside its own heading. Only files that have one of these are rewritten; every other file stays as it is, byte for byte."""
from __future__ import annotations

import html
import re
import struct
import zipfile
from xml.etree import ElementTree

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
PARTS = re.compile(r'word/(?:document\d*|header\d*|footer\d*|footnotes\d*|endnotes\d*)\.xml')
MAX_PART = 80_000_000       # bytes of one unpacked part
CHANGE = re.compile(rb'<w:(?:ins|del|moveFrom|moveTo|cellIns|cellDel|cellMerge|rPrChange|pPrChange|tblPrChange|trPrChange|tcPrChange|sectPrChange) ')
HIDDEN = 'the document has tracked changes: the PDF shows the final text (insertions kept, deletions left out); set showChanges to print them'
SHOWN = 'the document has tracked changes: the PDF shows insertions and deletions together, as showChanges asks'
NOT_HIDDEN = 'the document has tracked changes: the PDF shows insertions and deletions together'
SETTINGS = 'word/settings.xml'
NS = b'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
KIND = b'application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml'
LINK = b'http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings'
EMPTY_RELS = b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'


def _view(z: zipfile.ZipFile, show: bool) -> dict[str, bytes]:
    """The parts that tell LibreOffice to print the changes or the final text."""
    flag = b'1' if show else b'0'
    tag = b'<w:revisionView w:insDel="' + flag + b'" w:formatting="' + flag + b'"/>'
    names = z.namelist()
    if SETTINGS in names:
        data = re.sub(rb'<w:revisionView\b[^>]*?(?:/>|>\s*</w:revisionView>)', b'', z.read(SETTINGS))
        new, n = re.subn(rb'<w:settings\b[^>]*?(/?)>', lambda m: m[0][:-2] + b'>' + tag + b'</w:settings>' if m[1] else m[0] + tag, data, count=1)
        return {SETTINGS: new} if n else {}
    # A file made by a program may have no settings at all: they are added
    main = next((n for n in names if re.fullmatch(r'word/document\d*\.xml', n)), None)
    if not main:
        return {}
    rels = f'word/_rels/{main[5:]}.rels'
    links = z.read(rels) if rels in names else EMPTY_RELS
    types = z.read('[Content_Types].xml')
    if b'</Relationships>' not in links:
        links = EMPTY_RELS
    return {SETTINGS: b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:settings ' + NS + b'>' + tag + b'</w:settings>',
            rels: links.replace(b'</Relationships>', b'<Relationship Id="rIdView" Type="' + LINK + b'" Target="settings.xml"/></Relationships>'),
            '[Content_Types].xml': types.replace(b'</Types>', b'<Override PartName="/' + SETTINGS.encode() + b'" ContentType="' + KIND + b'"/></Types>')}


# LibreOffice 26 stops hiding every deletion of the document when a changed text also has a record about its look: without such records the
# last look stays as it is
LOOK = re.compile(rb'<w:(\w+Change)\b(?:[^>]*/>|.*?</w:\1>)', re.S)
# Insertions are accepted by taking their marks away: text inserted by one person and deleted by another would be printed otherwise
ACCEPTED = re.compile(rb'</?w:(?:ins|moveTo)(?=[ >/])[^>]*>')
LOOK_ODT = re.compile(rb'<text:format-change\b(?:[^>]*/>|.*?</text:format-change>)', re.S)
EMPTY_ODT = re.compile(rb'<text:changed-region\b([^>]*)>\s*</text:changed-region>')


def _no_look_odt(data: bytes) -> bytes:
    """Content of an OpenDocument text without the records about changed look and their marks in the text."""
    data = LOOK_ODT.sub(b'', data)
    empty = {m[1] for r in EMPTY_ODT.finditer(data) for m in re.finditer(rb'(?:xml|text):id="([^"]+)"', r[1])}
    data = EMPTY_ODT.sub(b'', data)
    return re.sub(rb'<text:change(?:-start|-end)?\b[^>]*text:change-id="([^"]+)"[^>]*/>', lambda m: b'' if m[1] in empty else m[0], data) \
        if empty else data


PARAGRAPH = re.compile(rb'<w:p(?:>| [^>]*[^/]>)')
RUN = re.compile(rb'<w:r(?:>| [^>]*[^/]>)')
WORDS = re.compile(rb'<w:t(?: [^>]*)?>[^<]*[^<\s][^<]*</w:t>')


def _contents(data: bytes) -> bytes:
    """«Table of Contents» + start of the field in one paragraph, the entries from the next one on: LibreOffice tears the last letter of
    the heading off to another page. The start of the field goes to the first entry, where Word itself puts it."""
    for field in reversed(list(re.finditer(rb'<w:instrText[^>]*>\s*TOC\b', data))):
        start = max((m.start() for m in PARAGRAPH.finditer(data, max(0, field.start() - 100_000), field.start())), default=-1)
        end = data.find(b'</w:p>', field.start())
        if start < 0 or end < 0 or data.find(b'</w:p>', start, field.start()) >= 0:
            continue
        follow = PARAGRAPH.match(data, end + 6)
        marks = [m for m in re.finditer(rb'<w:fldChar [^>]*w:fldCharType="(\w+)"', data[start:end])]
        if not follow or [m[1] for m in marks] != [b'begin', b'separate']:
            continue
        runs = [m.start() for m in RUN.finditer(data, start, start + marks[0].start())]
        close = data.find(b'</w:r>', start + marks[1].start(), end)
        if not runs or close < 0:
            continue
        a, b = runs[-1], close + 6
        if not WORDS.search(data, start, a) or WORDS.search(data, a, end) or b'<w:drawing' in data[a:end] or b'<w:pict' in data[a:end]:
            continue
        piece = data[a:b]
        if piece.count(b'<w:r>') + piece.count(b'<w:r ') != piece.count(b'</w:r>') or re.search(rb'</?w:(?:ins|del|hyperlink|sdt|smartTag)\b', piece):
            continue
        place = follow.end()
        own = re.compile(rb'\s*<w:pPr(?:/>|>.*?</w:pPr>)', re.S).match(data, place)
        if own and b'<w:pPrChange' in own[0]:
            continue
        if own:
            place = own.end()
        data = data[:a] + data[b:place] + piece + data[place:]
    return data


def _stored(z: zipfile.ZipFile) -> list:
    """Roots of the parts a field may be linked to: the properties of the document and the data parts inside it."""
    roots = []
    for info in z.infolist():
        if re.fullmatch(r'docProps/(?:core|app)\.xml|customXml/item\d+\.xml', info.filename) and info.file_size < 5_000_000:
            data = z.read(info)
            if b'<!DOCTYPE' in data[:2000]:
                continue
            try:
                roots.append(ElementTree.fromstring(data))
            except ElementTree.ParseError:
                continue
    return roots


def _value(path: str, prefixes: str, roots: list) -> str | None:
    names = dict(re.findall(r"xmlns:([\w.-]+)=['\"]([^'\"]+)['\"]", prefixes))
    steps = re.findall(r'/(?:([\w.-]+):)?([\w.-]+)(?:\[(\d+)\])?', path)
    if not steps or ''.join(f'/{p + ":" if p else ""}{n}{f"[{i}]" if i else ""}' for p, n, i in steps) != path:
        return None
    tags = [(f'{{{names.get(p, "")}}}{n}' if p else n, int(i or 1)) for p, n, i in steps]
    for root in roots:
        if root.tag != tags[0][0]:
            continue
        e = root
        for tag, i in tags[1:]:
            found = e.findall(tag)
            e = found[i - 1] if 0 < i <= len(found) else None
            if e is None:
                break
        if e is not None:
            return ''.join(e.itertext())
    return None


def _linked(data: bytes, roots) -> list[tuple[str, str]]:
    """(text saved on the page, value of the property) of the linked text fields where the two differ."""
    out = []
    for field in ElementTree.fromstring(data).iter(W + 'sdt'):
        props, content = field.find(W + 'sdtPr'), field.find(W + 'sdtContent')
        link = props.find(W + 'dataBinding') if props is not None else None
        if link is None or content is None or any(props.find(W + k) is not None for k in (
                'showingPlcHdr', 'date', 'dropDownList', 'comboBox', 'richText', 'picture')):
            continue
        page = ' '.join(''.join(t.text or '' for t in content.iter(W + 't')).split())
        value = ' '.join((_value(link.get(W + 'xpath') or '', link.get(W + 'prefixMappings') or '', roots()) or '').split())
        if page and value and page.replace(' ', '') != value.replace(' ', ''):
            out.append((page, value))
    return out


def _times(data: bytes, roots) -> bytes:
    """A date with an hour, linked to a property: LibreOffice 26.8 prints 12:00 AM for any hour. The text Word saved on the page is printed
    instead, when the property still holds the same moment."""
    def field(m):
        day = re.search(rb'<w:date\b[^>]*?w:fullDate="([\d-]+T(\d\d:\d\d))', m[0])
        link = re.search(rb'<w:dataBinding\b[^>]*?/>', m[0])
        if not day or not link or day[2] == b'00:00':
            return m[0]
        at = {k: html.unescape(v) for k, _, v in re.findall(r'w:(\w+)=(["\'])(.*?)\2', link[0].decode('utf-8', 'replace'))}
        value = (_value(at.get('xpath', ''), at.get('prefixMappings', ''), roots()) or '').strip()
        return m[0].replace(link[0], b'') if value[:16].encode() == day[1] else m[0]
    return re.sub(rb'<w:sdtPr>.*?</w:sdtPr>', field, data, flags=re.S)


def _short(s: str) -> str:
    return s if len(s) <= 60 else s[:57] + '...'


def settle_docx(path: str, dest: str, show: bool = False) -> tuple[bool, list[str]]:
    """Writes a corrected copy when one is needed. Returns (is there a copy, warnings)."""
    changed, warnings, linked, tracked = {}, [], [], False
    with zipfile.ZipFile(path) as z:
        kept = []

        def roots():
            if not kept:
                kept.append(_stored(z))
            return kept[0]
        for info in z.infolist():
            if not PARTS.fullmatch(info.filename) or info.file_size > MAX_PART:
                continue
            data = z.read(info)
            tracked = tracked or bool(CHANGE.search(data))
            if b'<w:dataBinding' in data and b'<!DOCTYPE' not in data[:2000]:
                try:
                    linked += _linked(data, roots)
                except ElementTree.ParseError:
                    pass
            new = data if show else ACCEPTED.sub(b'', LOOK.sub(b'', data))
            if info.filename.startswith('word/document'):
                new = _contents(new)
            if b'<w:dataBinding' in new and b'<w:date ' in new:
                new = _times(new, roots)
            if new != data:
                changed[info.filename] = new
        if tracked:
            changed.update(_view(z, show))
            warnings.append(SHOWN if show else HIDDEN)
        for page, value in list(dict.fromkeys(linked))[:5]:
            warnings.append(f'a field linked to a document property has two values: "{_short(page)}" is saved on the page, "{_short(value)}" in the '
                            'property. The PDF shows the property, as the DOCX standard requires: check which one is right')
        if changed:
            with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as out:
                for info in z.infolist():
                    out.writestr(info, changed.pop(info.filename) if info.filename in changed else z.read(info))
                for name, data in changed.items():
                    out.writestr(name, data)
            return True, warnings
    return False, warnings


def settle_odt(path: str, dest: str, show: bool = False) -> tuple[bool, list[str]]:
    """The same for OpenDocument text; a copy only when the file has changes and its own view is the other one."""
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in ('content.xml', 'styles.xml', 'settings.xml') if n in z.namelist()}
        if 'content.xml' not in parts or not any(b'<text:changed-region' in parts.get(n, b'') for n in ('content.xml', 'styles.xml')):
            return False, []
        warnings = [SHOWN if show else HIDDEN]
        item = b'<config:config-item config:name="ShowRedlineChanges" config:type="boolean">'
        data = parts.get('settings.xml', b'')
        new = re.sub(re.escape(item) + rb'\w+<', item + (b'true' if show else b'false') + b'<', data)
        if item not in data:
            group = rb'(<config:config-item-set config:name="ooo:configuration-settings">)'
            new, n = re.subn(group, lambda m: m[1] + item + (b'true' if show else b'false') + b'</config:config-item>', data, count=1)
            if not n:       # no place for the setting: LibreOffice prints the changes
                return False, [SHOWN if show else NOT_HIDDEN]
        changed = {'settings.xml': new}
        if not show:
            changed |= {n: _no_look_odt(parts[n]) for n in ('content.xml', 'styles.xml') if n in parts}
        if all(parts[n] == v for n, v in changed.items()):
            return False, warnings
        with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as out:
            for info in z.infolist():
                out.writestr(info, changed.get(info.filename) or z.read(info))
    return True, warnings


def _bare(data: bytes) -> str:
    """The words of a piece of XML without tags and spaces."""
    return ''.join(html.unescape(re.sub(rb'<[^>]+>', b'', data).decode('utf-8', 'replace')).split())


def deleted_left(path: str, pdf: str) -> bool:
    """Is a deleted text of this DOCX or OpenDocument file still on the pages? LibreOffice hides it, and each version does that its own way."""
    with zipfile.ZipFile(path) as z:
        data = b'\n'.join(z.read(n) for n in z.namelist() if PARTS.fullmatch(n) or n in ('content.xml', 'styles.xml'))
    data = re.sub(rb'<office:change-info>.*?</office:change-info>', b'', data, flags=re.S)
    gone = {_bare(m[0]) for m in re.finditer(rb'<w:del [^>]*[^/>]>.*?</w:del>|<text:deletion>.*?</text:deletion>', data, re.S)}
    kept = _bare(re.sub(rb'<w:del [^>]*[^/>]>.*?</w:del>|<text:tracked-changes.*?</text:tracked-changes>', b' ', data, flags=re.S))
    gone = {t for t in gone if len(t) >= 6 and t not in kept}
    if not gone:
        return False
    from pypdf import PdfReader
    pages = ''.join(''.join((p.extract_text() or '').split()) for p in PdfReader(pdf).pages)
    return any(t in pages for t in gone)


def may_have_changes(path: str, ext: str) -> bool:
    """DOC and RTF: is it worth looking inside with LibreOffice? A document nobody edited with tracking says no at once."""
    if ext == '.rtf':
        with open(path, 'rb') as f:
            return re.search(rb'\\(?:deleted|revised)(?![a-z0-9])', f.read()) is not None
    if ext not in ('.doc', '.dot'):
        return False
    import olefile
    if not olefile.isOleFile(path):
        return False
    with olefile.OleFileIO(path) as ole:
        if not ole.exists('WordDocument'):
            return False
        head = ole.openstream('WordDocument').read(0x23A)
        if len(head) < 0x23A or struct.unpack_from('<H', head, 2)[0] < 193:      # before Word 97
            return False
        table = '1Table' if struct.unpack_from('<H', head, 10)[0] & 0x200 else '0Table'
        at, size = struct.unpack_from('<II', head, 0x232)       # names of those who made changes
        if size < 6 or not ole.exists(table):
            return False
        stream = ole.openstream(table)
        stream.seek(at)
        names = stream.read(4)
        return len(names) == 4 and struct.unpack('<HH', names)[1] > 1       # the first name is always «Unknown»
