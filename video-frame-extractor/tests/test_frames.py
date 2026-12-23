"""Files that gave no frames before 23.12.2026: no length in the header, or no key frame after the asked moment."""
import subprocess

import pytest

from src.frames import grab, measure, probe


def _make(path, *codec):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', *codec, path], check=True)


def test_length_from_frames(tmp_path):
    f = str(tmp_path / 'a.webm')
    with open(f, 'wb') as out:   # a pipe cannot be rewound, so the header stays without the length
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-c:v', 'libvpx-vp9',
                        '-f', 'webm', 'pipe:1'], stdout=out, check=True)
    assert probe(f)['duration'] == 0 and measure(f) == pytest.approx(4, abs=0.1)
    assert grab(f, 2.0, str(tmp_path / 'a.jpg'), 'jpg', 0)


def test_one_key_frame_and_shifted_time(tmp_path):
    f = str(tmp_path / 'b.ts')
    _make(f, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-output_ts_offset', '100')
    assert grab(f, 3.0, str(tmp_path / 'b.jpg'), 'jpg', 0)
    assert not grab(f, 60.0, str(tmp_path / 'c.jpg'), 'jpg', 0)
