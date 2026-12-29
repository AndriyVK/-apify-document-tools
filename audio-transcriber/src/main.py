"""Apify Actor: transcribe audio and video files to text, timestamped segments, SRT and VTT subtitles."""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time

import httpx
from apify import Actor

from .crosscheck import compare
from .cues import short_cues
from .download import DownloadError, download
from .podcast import FeedError, episodes
from .report import Report, ReportError, state, unclear_part
from .speech import MODELS
from .transcribe import TranscriptionError, iso_language as _iso, to_srt, to_vtt, transcribe
from .translate import LANGUAGES, summarize, translate

EVENT_MINUTE = 'audio-minute'
EXAMPLE_SOURCE = 'https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/speech-en.mp3'  # schema default


def _sources(inp: dict) -> list[str]:
    urls = []
    for item in inp.get('sources') or []:
        url = item.get('url') if isinstance(item, dict) else item
        if isinstance(url, str) and url.strip():
            urls.append(url.strip())
    return urls


def _stem(name: str, idx: int) -> str:
    stem = re.sub(r'[^A-Za-z0-9._-]+', '-', os.path.splitext(name or '')[0]).strip('-.')[:60]
    return f'{idx:04d}-{stem or "audio"}'


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        jobs = [{'url': u} for u in _sources(inp)]
        feeds = [str(f).strip() for f in inp.get('podcastFeeds') or [] if str(f).strip()]
        if feeds and [j['url'] for j in jobs] == [EXAMPLE_SOURCE]:
            # the platform fills "sources" with the schema's example when only feeds were given: not wanted, not charged
            jobs = []
        if not jobs and not feeds:
            await Actor.fail(status_message='Add at least one audio or video URL in "sources" or a podcast feed.')
            return
        target_in = target = (inp.get('translateTo') or '').strip().lower() or None
        if target and target not in LANGUAGES:
            await Actor.fail(status_message=f'Unknown "translateTo" language "{target}". '
                                            f'Use one of: {", ".join(sorted(LANGUAGES))}.')
            return
        try:
            report = Report(inp)
        except ReportError as e:
            await Actor.fail(status_message=f'Input {e}.')
            return
        want_summary = bool(inp.get('summarize'))
        want_words = bool(inp.get('wordTimestamps'))
        line_chars = int(inp.get('maxSubtitleChars') or 0) if inp.get('subtitles', True) else 0
        max_episodes = min(max(int(inp.get('maxEpisodesPerFeed') or 3), 1), 100)
        if not os.environ.get('GROQ_API_KEY') and os.environ.get('APIFY_IS_AT_HOME'):
            await Actor.fail(status_message='The Actor is not configured (speech service key missing). '
                                            'Please report this issue to the Actor author.')
            return
        quality = inp.get('quality', 'accurate')
        language = (inp.get('language') or '').strip().lower() or None
        prompt = (inp.get('vocabulary') or '').strip() or None
        want_subs = inp.get('subtitles', True)
        cross_check = bool(inp.get('crossCheck'))

        charging = Actor.get_charging_manager()
        store = await Actor.open_key_value_store()
        ok = failed = 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20),
                                     headers={'User-Agent': 'audio-transcriber (Apify Actor)'}) as client:
            for feed in feeds:
                try:
                    title, eps = await episodes(client, feed, max_episodes)
                    jobs += [{**e, 'podcastTitle': title, 'feedUrl': feed} for e in eps]
                    Actor.log.info(f'{feed}: {len(eps)} episode(s)')
                except FeedError as e:
                    failed += 1
                    await Actor.push_data({'feedUrl': feed, 'status': 'error', 'error': str(e)})
                    report.error(feed, str(e))
            for idx, job in enumerate(jobs, 1):
                target = target_in
                url = job['url']
                item = dict(job)
                left = charging.calculate_max_event_charge_count_within_limit(EVENT_MINUTE)
                if left == 0:
                    Actor.log.warning('Maximum charge per run reached, remaining files were skipped.')
                    for rest in jobs[idx - 1:]:
                        report.skipped(rest['url'], 'maximum charge per run reached')
                    break
                started = time.monotonic()
                with tempfile.TemporaryDirectory() as tmp:
                    src = os.path.join(tmp, 'input.bin')
                    try:
                        name, _ = await download(client, url, src)
                        res = await asyncio.to_thread(transcribe, src, tmp, quality=quality, language=language,
                                                      prompt=prompt, max_minutes=left,
                                                      word_timestamps=want_words or line_chars > 0)
                    except (DownloadError, TranscriptionError, httpx.HTTPError) as e:
                        failed += 1
                        item.update(status='error', error=str(e) or type(e).__name__)
                        report.error(url, item['error'])
                        Actor.log.warning(f'{url}: {item["error"]}')
                        await Actor.push_data(item)
                        continue
                    checked, warnings, minutes = None, [], res['minutes']
                    if cross_check and res['segments']:
                        # the second model on the same audio, charged like the first recognition
                        second = MODELS['fast' if quality == 'accurate' else 'accurate']
                        if second in res['model']:
                            warnings.append('cross-check skipped: the first transcript already needed the second model')
                        elif left is None or left >= 2 * minutes:
                            try:
                                res2 = await asyncio.to_thread(
                                    transcribe, src, tmp, quality='fast' if quality == 'accurate' else 'accurate',
                                    language=language, prompt=prompt, max_minutes=minutes, only=True)
                                checked = {'model': res2['model'], **compare(res['segments'], res2['segments']),
                                           'text': res2['text']}
                                minutes *= 2
                            except Exception as e:  # noqa: BLE001 - the first transcript is still good
                                warnings.append(f'cross-check failed: {e}')
                        else:
                            warnings.append('cross-check skipped: maximum charge per run')
                status = state(res['segments'], res['confidence'], res['truncated'], res['sound'], report.limit)
                item.update(fileName=name or None, status=status, confidence=res['confidence'], language=res['language'] if res['segments'] else None, durationSeconds=res['duration'],
                            billedMinutes=minutes, model=res['model'], text=res['text'],
                            segments=res['segments'], seconds=round(time.monotonic() - started, 1))
                if res.get('gaps'):
                    item['gaps'] = res['gaps']
                if want_words:
                    item['words'] = res.get('words') or []
                translated = None
                spoken = _iso(res.get('language'))
                if target and res['segments'] and spoken == target.split('-')[0]:
                    # translating into the language that is spoken would only copy the text: skip it, free
                    item['translation'] = {'language': target, 'skipped': True,
                                           'note': f'the audio is already in "{target}": no translation, not charged'}
                    target = None
                if target and res['segments']:
                    # translation is charged like one more transcribed minute per minute of audio
                    if left is None or left >= minutes + res['minutes']:
                        try:
                            translated = await asyncio.to_thread(translate, res['segments'], target)
                            item['translation'] = {'language': target,
                                                   'text': ' '.join(s['text'] for s in translated),
                                                   'segments': translated}
                            minutes += res['minutes']
                        except Exception as e:  # noqa: BLE001 - the transcript is still good
                            warnings.append(f'translation failed: {e}')
                    else:
                        warnings.append('translation skipped: maximum charge per run')
                if want_summary and res['text'].strip():
                    try:  # free: a few thousand tokens per file
                        item['summary'] = await asyncio.to_thread(summarize, res['text'])
                    except Exception as e:  # noqa: BLE001
                        warnings.append(f'summary failed: {e}')
                if checked:
                    item['crossCheck'] = checked
                for note in warnings:       # something that was asked for and not done
                    report.skipped(url, note)
                report.file(url, status, res['confidence'], res['text'], f"{name}\n{item.get('title') or ''}")
                if res['segments'] and (unclear := unclear_part(res.get('gaps'), res['duration'])):
                    report.unclear(url, unclear)
                    warnings.append(f'{unclear:g} seconds have sound but no clear speech (see "gaps"): listen to them')
                if status == 'low_confidence':
                    warnings.append(f"the speech was recognised with low confidence ({res['confidence']:g} of 100): listen to it")
                if res['truncated']:
                    warnings.insert(0, f"only the first {res['minutes']} minutes were transcribed: "
                                       + (res['stopped'] or 'maximum charge per run reached'))
                if MODELS.get(quality, MODELS['accurate']) != res['model']:
                    warnings.append(f"recognised by {res['model']}: the chosen model was at its usage limit")
                if warnings:
                    item['warnings'] = warnings
                if want_subs and res['segments']:
                    stem = _stem(name, idx)
                    cues = short_cues(res['segments'], line_chars, res.get('words'))
                    for ext, body, ctype in (('srt', to_srt(cues), 'application/x-subrip'),
                                             ('vtt', to_vtt(cues), 'text/vtt')):
                        key = f'{stem}.{ext}'
                        await store.set_value(key, body, content_type=f'{ctype}; charset=utf-8')
                        item[f'{ext}Url'] = await store.get_public_url(key)
                    if translated:
                        cues = short_cues(translated, line_chars)
                        for ext, body, ctype in ((f'{target}.srt', to_srt(cues), 'application/x-subrip'),
                                                 (f'{target}.vtt', to_vtt(cues), 'text/vtt')):
                            key = f'{stem}.{ext}'
                            await store.set_value(key, body, content_type=f'{ctype}; charset=utf-8')
                            item['translation'][ext.split('.')[-1] + 'Url'] = await store.get_public_url(key)
                await Actor.push_data(item)
                # Charge per started minute of transcribed audio, after the result is saved
                await Actor.charge(EVENT_MINUTE, count=minutes)
                ok += 1
                Actor.log.info(f"{url}: {res['duration']:.0f}s, {res['language']}, {len(res['segments'])} segments")
        result = report.result()
        if report.wanted:
            await Actor.set_value('REPORT', result)
        message = f'Transcribed {ok} file(s){report.summary()}, failed {failed}.'
        if report.fail and not result['passed']:        # everything is saved: only the state of the run tells CI to stop
            await Actor.fail(status_message=f'Check not passed, {result["problemCount"]} problem(s), see REPORT. {message}')
            return
        await Actor.set_status_message(message)
