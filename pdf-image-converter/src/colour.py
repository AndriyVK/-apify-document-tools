"""Colours of a picture with its own profile (photos of an iPhone are in Display P3) for formats that are saved without one:
without this step JPG, WebP and PDF come out paler than the photo."""
from __future__ import annotations

import io
from functools import lru_cache

from PIL import Image, ImageChops, ImageCms

MODES = {'RGB': 'RGB', 'CMYK': 'CMYK', 'GRAY': 'L'}
SAMPLE = Image.new('RGB', (125, 1))
SAMPLE.putdata([(r, g, b) for r in range(0, 256, 63) for g in range(0, 256, 63) for b in range(0, 256, 63)])


@lru_cache(maxsize=16)
def _transform(icc: bytes, mode: str):
    """From the profile to sRGB; None when there is nothing to do or the profile is damaged or for another kind of picture."""
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        if MODES.get(source.profile.xcolor_space.strip()) != mode:
            return None
        change = ImageCms.buildTransform(source, ImageCms.createProfile('sRGB'), mode, 'RGB',
                                         renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                         flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
        if mode == 'RGB':       # sRGB under any name: seen by the colours, a wide profile can have "sRGB" in its name too
            after = ImageCms.applyTransform(SAMPLE, change)
            if max(hi for _, hi in ImageChops.difference(SAMPLE, after).getextrema()) <= 3:
                return None
        return change
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return None


def to_srgb(img: Image.Image) -> Image.Image:
    icc = img.info.get('icc_profile')
    if not icc:
        return img
    if img.mode in ('P', 'PA'):
        img = img.convert('RGBA' if img.mode == 'PA' or 'transparency' in img.info else 'RGB')
    base = {'RGBA': 'RGB', 'LA': 'L'}.get(img.mode, img.mode)
    change = _transform(icc, base) if base in ('RGB', 'CMYK', 'L') else None
    if change is None:
        return img
    out = ImageCms.applyTransform(img if img.mode == base else img.convert(base), change)
    if img.mode in ('RGBA', 'LA'):
        out.putalpha(img.getchannel('A'))
    out.info = {k: v for k, v in img.info.items() if k != 'icc_profile'}
    return out
