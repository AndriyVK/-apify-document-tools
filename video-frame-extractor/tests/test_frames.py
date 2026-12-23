"""Frames must come from the asked moment in every container, also without a length or an index in the file."""
import subprocess

import pytest
from PIL import Image

from src.frames import grab, measure, probe, with_index

# One flat grey a second: the brightness of a frame tells its second. Key frames 3 s apart.
SOURCE = ['-f', 'lavfi', '-i', "nullsrc=s=160x90:r=10:d=12,format=yuv420p,geq=lum='30+floor(T)*16':cb=128:cr=128"]
H264 = ['-c:v', 'libx264', '-g', '30', '-sc_threshold', '0', '-bf', '2']


def _make(path, codec, *extra):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *SOURCE, *codec, *extra, path], check=True)


def _second(path, t, tmp_path, container):
    out = str(tmp_path / 'f.png')
    assert grab(path, t, out, 'png', 0, container)
    with Image.open(out) as im:
        y = im.convert('L').getpixel((80, 45)) * 219 / 255 + 16
    return round((y - 30) / 16)


@pytest.mark.parametrize('name,codec,extra', [
    ('a.mp4', H264, []), ('a.mkv', H264, []), ('a.avi', H264, []), ('a.flv', H264, []),
    ('a.ts', H264, []), ('a.ts', H264, ['-output_ts_offset', '100']),
    ('a.mpg', ['-c:v', 'mpeg2video', '-g', '30', '-q:v', '2'], ['-r', '25'])])
@pytest.mark.parametrize('remux', [True, False])   # False: the disk was full, frames are decoded from the beginning
def test_frame_is_from_the_asked_moment(tmp_path, name, codec, extra, remux):
    f = str(tmp_path / name)
    _make(f, codec, *extra)
    container = probe(f)['formatName']
    if remux:
        f, container = with_index(f, container)
    assert [_second(f, t, tmp_path, container) for t in (0, 1.5, 4.5, 7.5, 10.5)] == [0, 1, 4, 7, 10]


def test_length_from_frames(tmp_path):
    f = str(tmp_path / 'a.webm')
    with open(f, 'wb') as out:   # a pipe cannot be rewound, so the header stays without the length
        subprocess.run(['ffmpeg', '-v', 'error', *SOURCE, '-c:v', 'libvpx-vp9', '-f', 'webm', 'pipe:1'], stdout=out,
                       check=True)
    assert probe(f)['duration'] == 0 and measure(f) == pytest.approx(12, abs=0.2)
    assert _second(f, 7.5, tmp_path, 'matroska,webm') == 7


def test_nothing_after_the_end(tmp_path):
    f = str(tmp_path / 'a.mp4')
    _make(f, H264)
    assert not grab(f, 60.0, str(tmp_path / 'c.jpg'), 'jpg', 0)
