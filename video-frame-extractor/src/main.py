"""Apify Actor: extract still frames from videos (ffmpeg) with timecodes, metadata and a contact sheet."""
from __future__ import annotations

import asyncio
import math
import mimetypes
import os
import re
import tempfile
from functools import partial

import httpx
from apify import Actor

from .download import DownloadError, download
from .frames import (FORMATS, FrameError, contact_sheet, grab, is_blank, measure, plan_times, probe, select_frames,
                     timecode, window, with_index)
from .pages import download_page, site as page_site

EVENT_FRAME = 'frame'
EVENT_SCENE_MINUTE = 'scene-minute'  # scene detection decodes the whole video
MODES = ('count', 'interval', 'timestamps', 'scenes', 'keyframes')


def _sources(inp: dict) -> list[str]:
    urls = []
    for item in inp.get('sources') or []:
        url = item.get('url') if isinstance(item, dict) else item
        if isinstance(url, str) and url.strip():
            urls.append(url.strip())
    return urls


def _stem(name: str, idx: int) -> str:
    stem = re.sub(r'[^A-Za-z0-9._-]+', '-', os.path.splitext(name or '')[0]).strip('-.')[:50]
    return f'{idx:04d}-{stem or "video"}'


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        urls = _sources(inp)
        if not urls:
            await Actor.fail(status_message='Input "sources" is empty: add at least one video URL.')
            return
        mode = str(inp.get('mode') or 'count')
        fmt = str(inp.get('format') or 'jpg').lower()
        if mode not in MODES or fmt not in FORMATS:
            await Actor.fail(status_message=f'mode must be one of {", ".join(MODES)}; format one of jpg, png, webp.')
            return
        interval = max(float(inp.get('intervalSeconds') or 10), 0.1)
        count = min(max(int(inp.get('frameCount') or 10), 1), 2000)
        stamps = [str(t) for t in (inp.get('timestamps') or []) if str(t).strip()]
        threshold = min(max(float(inp.get('sceneThreshold') or 0.3), 0.01), 1.0)
        max_frames = min(max(int(inp.get('maxFramesPerVideo') or 100), 1), 2000)
        max_width = int(inp.get('maxWidth') or 0)
        sheet = bool(inp.get('contactSheet', True))
        start_in, end_in = inp.get('startTime'), inp.get('endTime')
        skip_blank = bool(inp.get('skipBlankFrames', False))
        if mode == 'timestamps' and not stamps:
            await Actor.fail(status_message='mode "timestamps" needs a list of timestamps.')
            return

        charging = Actor.get_charging_manager()
        store = await Actor.open_key_value_store()
        ok = failed = total_frames = 0
        with tempfile.TemporaryDirectory() as tmp:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20),
                                         headers={'User-Agent': 'video-frame-extractor (Apify Actor)'}) as client:
                for idx, url in enumerate(urls, 1):
                    left = charging.calculate_max_event_charge_count_within_limit(EVENT_FRAME)
                    if left == 0:
                        Actor.log.warning('Maximum charge per run reached, remaining videos were skipped.')
                        break
                    limit = max_frames if left is None else min(max_frames, left)
                    src = os.path.join(tmp, f'in-{idx:04d}')
                    outdir = os.path.join(tmp, f'out-{idx:04d}')
                    os.makedirs(outdir)
                    try:
                        if page_site(url):
                            name = await asyncio.to_thread(download_page, url, src)
                        else:
                            name, _ = await download(client, url, src)
                        stem = _stem(name, idx)
                        meta = await asyncio.to_thread(probe, src)
                        if not meta['duration'] and mode not in ('scenes', 'keyframes'):
                            meta['duration'] = await asyncio.to_thread(measure, src)
                        _, container = await asyncio.to_thread(with_index, src, meta['formatName'])
                        cut = partial(grab, container=container)
                        ext, _ = FORMATS[fmt]
                        t0, t1 = window(meta['duration'], start_in, end_in)
                        skipped = 0
                        cuts, scene_of = [], []   # scene starts (cut times) and the scene of each kept frame
                        if mode in ('scenes', 'keyframes'):
                            got = await asyncio.to_thread(select_frames, src, outdir, stem, fmt, max_width, mode,
                                                          threshold, limit, t0, t1)
                            cuts = [t for t, _ in got]
                            scene_of = list(range(len(got)))
                            if skip_blank:
                                kept, scene_of = [], []
                                for i, (t, f) in enumerate(got):
                                    if not is_blank(f):
                                        kept.append((t, f))
                                        scene_of.append(i)
                                        continue
                                    # a fade-in or a black gap: look a little later, before the next scene starts
                                    nxt = got[i + 1][0] if i + 1 < len(got) else (t1 if t1 != math.inf
                                                                                 else meta['duration'])
                                    for dt in (0.7, 2.0):
                                        t2 = t + dt
                                        if t2 < nxt - 0.05 and await asyncio.to_thread(cut, src, t2, f, fmt,
                                                                                        max_width) \
                                                and not is_blank(f):
                                            kept.append((round(t2, 3), f))
                                            scene_of.append(i)
                                            break
                                    else:
                                        skipped += 1
                                got = kept
                        else:
                            times = plan_times(mode, meta['duration'], interval=interval, count=count,
                                               timestamps=stamps, max_frames=limit, start=t0, end=t1)
                            got = []
                            for n, t in enumerate(times, 1):
                                dest = os.path.join(outdir, f'{stem}-{n:05d}.{ext}')
                                if not await asyncio.to_thread(cut, src, t, dest, fmt, max_width):
                                    continue
                                if skip_blank and is_blank(dest):
                                    # a fade or a black gap: try a little later, inside the window, once
                                    t2 = min(t + 0.7, (t1 if t1 != math.inf else t + 0.7) - 0.05)
                                    ok2 = t2 > t and await asyncio.to_thread(cut, src, t2, dest, fmt, max_width)
                                    if not ok2 or is_blank(dest):
                                        skipped += 1
                                        continue
                                    t = t2
                                got.append((round(t, 3), dest))
                        if not got and skipped:
                            raise FrameError(f'all {skipped} extracted frame(s) were blank (black or one flat colour); '
                                             'the video may have no picture there. Turn off skipBlankFrames to get '
                                             'them anyway')
                        if not got:
                            raise FrameError('no frames could be extracted (check the timestamps or the threshold)')
                    except (DownloadError, FrameError, httpx.HTTPError) as e:
                        failed += 1
                        await Actor.push_data({'url': url, 'error': str(e) or type(e).__name__})
                        continue
                    frames = []
                    for n, (t, path) in enumerate(got, 1):
                        key = f'{stem}-{n:05d}.{ext}'
                        with open(path, 'rb') as f:
                            await store.set_value(key, f.read(), content_type=mimetypes.guess_type(path)[0])
                        frames.append({'index': n, 'time': t, 'timecode': timecode(t), 'key': key,
                                       'url': await store.get_public_url(key), 'bytes': os.path.getsize(path)})
                    item = {'url': url, 'fileName': name or None, 'mode': mode, **meta,
                            'frameCount': len(frames), 'frames': frames}
                    if start_in not in (None, '') or end_in not in (None, ''):
                        item['window'] = {'start': t0, 'end': None if t1 == math.inf else round(t1, 3)}
                    if skip_blank:
                        item['blankFramesSkipped'] = skipped
                    if mode == 'scenes' and cuts:
                        # Scene boundaries come from the cuts themselves, not from the (possibly shifted) frame times.
                        # When maxFramesPerVideo stopped the search, the end of the last scene is unknown.
                        stop = (min(t1, meta['duration']) if t1 != math.inf else meta['duration']) or None
                        truncated = len(cuts) >= limit
                        frame_at = {sc: frames[n] for n, sc in enumerate(scene_of)}
                        scenes = []
                        for i, c in enumerate(cuts):
                            end = cuts[i + 1] if i + 1 < len(cuts) else (None if truncated else stop)
                            f = frame_at.get(i)
                            scenes.append({'index': i + 1, 'start': c, 'end': None if end is None else round(end, 3),
                                           'duration': None if end is None else round(end - c, 3),
                                           'frameIndex': f['index'] if f else None,
                                           'frameTime': f['time'] if f else None})
                            if f:
                                f['scene'] = i + 1
                        item['sceneCount'] = len(scenes)
                        item['scenes'] = scenes
                        if truncated:
                            item['scenesTruncated'] = True
                    span_s = (min(t1, meta['duration']) if t1 != math.inf else meta['duration']) - t0
                    if mode == 'scenes' and len(frames) <= 1 and span_s > 30:
                        item['note'] = (f'Only {len(frames)} scene found at sceneThreshold {threshold:g}: the video '
                                        'has no hard cuts here (interview, lecture, screen recording?). Lower '
                                        'sceneThreshold (e.g. 0.1) or use mode "interval".')
                        Actor.log.warning(f'{url}: {item["note"]}')
                    if sheet:
                        key = f'{stem}-contact-sheet.jpg'
                        dest = os.path.join(tmp, key)
                        await asyncio.to_thread(contact_sheet, got, dest)
                        with open(dest, 'rb') as f:
                            await store.set_value(key, f.read(), content_type='image/jpeg')
                        item['contactSheetUrl'] = await store.get_public_url(key)
                    await Actor.push_data(item)
                    # One event per extracted frame, after the files are saved; the contact sheet is free
                    await Actor.charge(EVENT_FRAME, count=len(frames))
                    if mode == 'scenes':
                        span = (min(t1, meta['duration']) if t1 != math.inf else meta['duration']) - t0
                        await Actor.charge(EVENT_SCENE_MINUTE, count=max(1, math.ceil(span / 60)))
                    total_frames += len(frames)
                    ok += 1
        await Actor.set_status_message(f'Extracted {total_frames} frame(s) from {ok} video(s), failed {failed}.')
