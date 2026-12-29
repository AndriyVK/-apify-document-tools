"""Colours, private data and the date of photos."""
import io
import os

import numpy as np
import pytest
from PIL import Image, ImageCms

from src.convert import BRANDS, convert_image, detect_kind, images_to_one_pdf


def p3() -> bytes:
    """An RGB profile with primaries wider than sRGB, made from the sRGB one: red, green and blue change places a little,
    the name still has "sRGB" in it, as on photos of Samsung."""
    data = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
    n = int.from_bytes(data[128:132], 'big')
    tags = {bytes(data[132 + i * 12:136 + i * 12]): int.from_bytes(data[136 + i * 12:140 + i * 12], 'big') for i in range(n)}
    for tag, xyz in {b'rXYZ': (.5151, .2412, -.0011), b'gXYZ': (.2920, .6922, .0419), b'bXYZ': (.1571, .0666, .7841)}.items():
        at = tags[tag] + 8
        data[at:at + 12] = b''.join(int(round(v * 65536)).to_bytes(4, 'big', signed=True) for v in xyz)
    at, size = next((int.from_bytes(data[136 + i * 12:140 + i * 12], 'big'), int.from_bytes(data[140 + i * 12:144 + i * 12], 'big'))
                    for i in range(n) if bytes(data[132 + i * 12:136 + i * 12]) == b'desc')
    data[at:at + size] = bytes(data[at:at + size]).replace('built-in'.encode('utf-16-be'), 'DCI-P3  '.encode('utf-16-be'))
    return bytes(data)


def photo(mode='RGB') -> Image.Image:
    y, x = np.mgrid[0:120, 0:160]
    img = Image.fromarray(np.dstack([x * 255 // 159, y * 255 // 119, 255 - x * 255 // 159]).astype('uint8'))
    if mode == 'RGBA':
        img.putalpha(Image.fromarray((y * 2).astype('uint8')))
    return img


def convert(img, tmp_path, fmt, name='a.png', **save):
    path = str(tmp_path / name)
    img.save(path, **save)
    out = convert_image(path, str(tmp_path), 'out', fmt=fmt, quality=95, max_width=0)
    assert len(out) == 1
    return out[0]


def right(img, icc):
    return np.asarray(ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile('sRGB'),
                                                renderingIntent=1, outputMode='RGB'), int)


@pytest.mark.parametrize('fmt', ['JPEG', 'WEBP', 'PDF', 'PNG', 'TIFF', 'one pdf'])
def test_colours_of_a_wide_profile_stay(tmp_path, fmt):
    img, icc = photo(), p3()
    want = right(img, icc)
    assert np.abs(want - np.asarray(img, int)).max() > 25         # without the step the colours differ
    if fmt == 'one pdf':
        img.save(tmp_path / 'a.png', icc_profile=icc)
        out = str(tmp_path / 'm.pdf')
        images_to_one_pdf([str(tmp_path / 'a.png')], out, 0)
    else:
        out = convert(img, tmp_path, fmt, icc_profile=icc)
    if out.endswith('.pdf'):
        import pypdfium2 as pdfium
        got = pdfium.PdfDocument(out)[0].render(scale=150 / 72).to_pil().convert('RGB').resize(img.size)
    else:
        with Image.open(out) as res:
            kept = res.info.get('icc_profile')
            assert bool(kept) == (fmt in ('PNG', 'TIFF'))
            got = Image.fromarray(right(res.convert('RGB'), kept).astype('uint8')) if kept else res.convert('RGB')
    assert np.percentile(np.abs(np.asarray(got, int) - want), 95) <= 8


@pytest.mark.parametrize('fmt', ['JPEG', 'WEBP', 'PNG', 'TIFF'])
@pytest.mark.parametrize('icc', [None, b'damaged profile', ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()])
def test_other_pictures_do_not_change(tmp_path, monkeypatch, fmt, icc):
    save = {'icc_profile': icc} if icc else {}
    new = open(convert(photo(), tmp_path, fmt, **save), 'rb').read()
    monkeypatch.setattr('src.convert.to_srgb', lambda img: img)
    assert new == open(convert(photo(), tmp_path, fmt, **save), 'rb').read()


def test_transparency_and_other_kinds_of_pictures(tmp_path):
    with Image.open(convert(photo('RGBA'), tmp_path, 'WEBP', icc_profile=p3())) as res:
        assert res.mode == 'RGBA' and np.abs(np.asarray(res.getchannel('A'), int) - np.asarray(photo('RGBA').getchannel('A'), int)).max() <= 2
    for fmt in ('JPEG', 'PNG', 'WEBP', 'TIFF', 'PDF'):
        for mode, name in (('CMYK', 'a.jpg'), ('CMYK', 'a.tif'), ('L', 'a.png'), ('LA', 'a.png'), ('P', 'a.gif'), ('1', 'a.png'), ('I;16', 'a.png')):
            img = Image.fromarray(np.full((40, 60), 40000, 'uint16')) if mode == 'I;16' else photo().convert(mode)
            out = convert(img, tmp_path, fmt, name=name, **({'icc_profile': p3()} if name != 'a.gif' and mode != 'I;16' else {}))
            if fmt != 'PDF':
                with Image.open(out) as res:
                    assert res.size == img.size and (mode != 'I;16' or np.asarray(res.convert('L') if fmt != 'PNG' and fmt != 'TIFF' else res).max() not in (0, 255)), (fmt, mode)


def test_place_is_never_copied_and_the_date_on_request(tmp_path):
    exif = Image.Exif()
    exif[271], exif[306], exif[274] = 'SecretCamera', '2026:12:01 10:00:00', 6
    exif.get_ifd(0x8769)[36867] = '2026:12:01 10:00:00'
    exif.get_ifd(0x8769)[42032] = 'SecretOwner'
    exif.get_ifd(0x8825)[1], exif.get_ifd(0x8825)[2] = 'N', (50.0, 27.0, 1.0)
    for name in ('a.jpg', 'a.heic', 'a.png', 'a.tif', 'a.webp'):
        path = str(tmp_path / name)
        photo().save(path, exif=exif.tobytes())
        for fmt in ('JPEG', 'PNG', 'WEBP', 'TIFF', 'PDF'):
            for keep in (False, True):
                out = convert_image(path, str(tmp_path), 'out', fmt=fmt, quality=85, max_width=0, keep_date=keep)[0]
                raw = open(out, 'rb').read()
                assert b'Secret' not in raw, (name, fmt)
                if fmt != 'PDF':
                    with Image.open(out) as res:
                        got = res.getexif()
                        assert not got.get_ifd(0x8825) and got.get(274, 1) == 1 and (name == 'a.heic' or res.size == (120, 160)), (name, fmt)
                        assert (got.get_ifd(0x8769).get(36867) == '2026:12:01 10:00:00') == keep, (name, fmt, keep)
                os.remove(out)


def test_all_brands_of_heif(tmp_path):
    path = tmp_path / 'a.heic'
    photo().save(path, 'HEIF')
    data = path.read_bytes()
    for brand in BRANDS:
        path.write_bytes(data[:8] + brand + data[12:])
        assert detect_kind(str(path)) == 'image'
