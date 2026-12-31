"""A file that crashes, hangs or cannot be read does not take the other files of the batch with it."""
import os
import stat
import subprocess
import time

import pytest

from src import convert as c
from tests.test_changes import docx, par, run

FAKE = '''#!/bin/bash
# "LibreOffice" that dies on crash*, hangs on hang*, dies once on once* and says nothing about bad*
trap '' TERM
while [ "$1" != "--outdir" ]; do shift; done
out=$2; shift 2
echo x >> "{log}"
for f in "$@"; do
  n=$(basename "$f"); n=${{n%.*}}
  case $n in
    crash*) exit 1;;
    once*) if [ ! -e "{log}.$n" ]; then touch "{log}.$n"; exit 1; fi;;
    hang*) sleep 300 & echo $! >> "{log}.pids"; wait; exit 0;;
    bad*) continue;;
  esac
  echo pdf > "$out/$n.pdf"
done
'''


@pytest.mark.parametrize('names,failed,runs', [
    ('a b c d', {}, 1),
    ('a crash b c', {'crash': c.UNREADABLE}, 3),
    ('crash1 crash2 a', {'crash1': c.UNREADABLE, 'crash2': c.UNREADABLE}, 5),
    ('a once b', {}, 3),
    ('a hang b c', {'hang': c.SLOW}, 2),
    ('hang', {'hang': c.SLOW}, 1),
    ('a bad b', {'bad': c.UNREADABLE}, 2),
    ('bad a hang b', {'bad': c.UNREADABLE, 'hang': c.SLOW}, 3)])
def test_the_others_are_converted(tmp_path, monkeypatch, names, failed, runs):
    log, fake = tmp_path / 'log', tmp_path / 'soffice'
    fake.write_text(FAKE.format(log=log))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv('PATH', f'{tmp_path}:{os.environ["PATH"]}')
    monkeypatch.setattr(c._soffice, '__defaults__', (2, None))
    paths = [str(tmp_path / f'{n}.txt') for n in names.split()]
    os.mkdir(tmp_path / 'out')
    started = time.monotonic()
    result = c.convert_all([(p, '.txt') for p in paths], str(tmp_path / 'out'))
    assert {os.path.basename(p)[:-4]: str(r) for p, r in result.items() if isinstance(r, Exception)} == failed
    assert list(result) == paths and log.read_text().count('x') == runs and time.monotonic() - started < 8
    for pid in (tmp_path / 'log.pids').read_text().split() if 'hang' in names else []:       # nothing is left behind
        state = subprocess.run(['ps', '-o', 'stat=', '-p', pid], capture_output=True, text=True).stdout.strip()
        assert not state or state.startswith('Z')


def test_real_libreoffice_with_a_damaged_file(tmp_path):
    good = [docx(tmp_path / f'{n}.docx', par(run(f'Text {n}'))) for n in 'ab']
    bad = tmp_path / 'broken.docx'
    bad.write_bytes(open(good[0], 'rb').read()[:300])
    result = c.convert_all([(p, '.docx') for p in (good[0], str(bad), good[1])], str(tmp_path / 'out'))
    assert [isinstance(r, Exception) for r in result.values()] == [False, True, False]
