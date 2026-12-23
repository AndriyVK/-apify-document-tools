from src.links import direct_url as d, file_name as n, google_busy as b, not_shared as s

I = '1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms'
G = 'https://drive.usercontent.google.com/download?id=' + I + '&export=download&confirm=t'


def test_share_links():
    assert d(f'https://drive.google.com/file/d/{I}/view?usp=sharing') == G
    assert d(f'https://drive.google.com/open?id={I}') == G
    assert d(f'https://drive.google.com/uc?export=download&id={I}') == G
    assert d(f'https://drive.google.com/file/d/{I}/view?resourcekey=0-ab') == G + '&resourcekey=0-ab'
    assert d(f'https://docs.google.com/document/d/{I}/edit#heading=h.1') == f'https://docs.google.com/document/d/{I}/export?format=docx'
    assert d(f'https://docs.google.com/spreadsheets/d/{I}/edit#gid=0').endswith(f'{I}/export?format=xlsx')
    assert d(f'https://docs.google.com/presentation/u/0/d/{I}/edit').endswith(f'{I}/export/pptx')
    assert d('https://www.dropbox.com/scl/fi/abc/a.pdf?rlkey=k1&st=x&dl=0') == 'https://www.dropbox.com/scl/fi/abc/a.pdf?rlkey=k1&st=x&dl=1'
    assert d('https://github.com/o/r/blob/main/docs/a.pdf') == 'https://github.com/o/r/raw/main/docs/a.pdf'


def test_other_urls_stay():
    for u in ('https://example.com/a.pdf?dl=0', f'https://docs.google.com/spreadsheets/d/{I}/export?format=csv',
              'https://drive.google.com/drive/folders/' + I, 'https://github.com/o/r', 'ftp://x', 'not a url',
              'https://api.apify.com/v2/key-value-stores/x/records/a%20b.pdf'):
        assert d(u) == u


def test_names():
    assert n('attachment; filename="ab.xlsx"; filename*=UTF-8\'\'%D0%97%D0%B2%D1%96%D1%82%201.xlsx', '/x') == 'Звіт 1.xlsx'
    assert n('attachment; filename="a; b.pdf"', '/x') == 'a; b.pdf'
    assert n('attachment; filename=a.pdf', '/x') == 'a.pdf'
    assert n('attachment; filename="../../etc/p.pdf"', '/x') == 'p.pdf'
    assert n('', '/dir/a%20b.pdf') == 'a b.pdf' and n('inline', '/q.pdf') == 'q.pdf'


def test_not_shared():
    assert s('https://drive.usercontent.google.com/download?id=1', 404, 'text/html', '')
    assert s('https://accounts.google.com/v3/signin', 200, 'text/html', '')
    assert not s(G, 200, 'application/octet-stream', 'attachment; filename="a"')
    assert not s('https://example.com/a.html', 200, 'text/html', '')


def test_busy():
    assert b(G, 429, 'text/html', '') and b(G, 503, '', '')
    assert not b(G, 404, 'text/html', '') and not b(G, 200, 'text/html', '') and not b('https://example.com', 500, '', '')


def test_advice():
    assert 'private' in s('https://accounts.google.com/v3/signin', 200, 'text/html', '')
    assert 'copy' in s(G, 200, 'text/html; charset=utf-8', '') and 'no such' in s(G, 404, 'text/html', '')


def test_dropbox_page():
    assert s('https://www.dropbox.com/scl/fi/x/a.pdf?dl=1', 200, 'text/html; charset=utf-8', '')
    assert not s('https://uc1.dl.dropboxusercontent.com/cd/0/get/x', 200, 'application/binary', 'attachment; filename="a.pdf"')
    assert not s('https://uc1.dl.dropboxusercontent.com/x', 200, 'text/html', 'attachment; filename="page.html"')
