"""One request to a speech recognition service, and where to go when it is at its limit. Every Groq model has a limit of its
own (requests a day, seconds of audio an hour), so a limited model hands over to the next one at once: first Whisper on
Cloudflare (when its key is set; a free amount of its own), then the other Groq model. The same file is used by audio-transcriber and social-video-transcript."""
from __future__ import annotations

import base64
import os
import time

import httpx

GROQ_URL = 'https://api.groq.com/openai/v1/audio/transcriptions'
MODELS = {'accurate': 'whisper-large-v3', 'fast': 'whisper-large-v3-turbo'}
CLOUDFLARE = 'cloudflare/whisper-large-v3-turbo'
SHORT_WAIT = 8.0       # seconds worth waiting for the chosen model instead of taking another one
MAX_WAIT = 60.0        # seconds a request may wait in all: a run that only waits costs more than it brings
_blocked: dict[str, float] = {}     # model -> monotonic time it may be used again


class TranscriptionError(Exception):
    pass


class ServiceLimit(TranscriptionError):
    """Every service is at its limit for longer than it is worth waiting."""


def order(model: str, only: bool = False) -> list[str]:
    if only:
        return [model]
    spare = [CLOUDFLARE] if os.environ.get('CLOUDFLARE_API_TOKEN') and os.environ.get('CLOUDFLARE_ACCOUNT_ID') else []
    return [model] + spare + [m for m in MODELS.values() if m != model]


def _groq(client: httpx.Client, path: str, model: str, language, prompt, words: bool) -> httpx.Response:
    data = {'model': model, 'response_format': 'verbose_json', 'temperature': '0'}
    if words:
        data['timestamp_granularities[]'] = ['word', 'segment']
    if language:
        data['language'] = language
    if prompt:
        data['prompt'] = prompt[:1200]   # user vocabulary (400) + place names (~350) + the previous chunk's end (200)
    headers = {}
    if os.environ.get('GROQ_API_KEY'):  # on Apify; locally a proxy may add the header instead
        headers['Authorization'] = 'Bearer ' + os.environ['GROQ_API_KEY']
    with open(path, 'rb') as f:
        return client.post(GROQ_URL, data=data, files={'file': (os.path.basename(path), f, 'audio/mpeg')}, headers=headers)


def _cloudflare(client: httpx.Client, path: str, language, prompt) -> httpx.Response:
    with open(path, 'rb') as f:
        body = {'audio': base64.b64encode(f.read()).decode(), 'condition_on_previous_text': False}
    if language:
        body['language'] = language
    if prompt:
        body['initial_prompt'] = prompt[:1200]
    url = f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID']}/ai/run/@cf/openai/whisper-large-v3-turbo"
    return client.post(url, json=body, headers={'Authorization': 'Bearer ' + os.environ['CLOUDFLARE_API_TOKEN']})


def _from_cloudflare(data: dict) -> dict:
    """The answer in the form Groq gives it."""
    res = data.get('result') or {}
    segments = res.get('segments') or []
    return {'text': res.get('text') or '', 'language': (res.get('transcription_info') or {}).get('language'),
            'segments': segments, 'words': [w for s in segments for w in s.get('words') or []]}


def _retry_after(headers) -> float | None:
    try:
        return float(headers.get('retry-after') or 0) or None
    except ValueError:
        return None


def recognise(client: httpx.Client, path: str, *, model: str, language: str | None, prompt: str | None,
              words: bool = False, only: bool = False) -> dict:
    """Whisper's answer with segments, and 'model': the one that gave it. `only`: no other model (for a cross-check)."""
    models, waited, tries = order(model, only), 0.0, dict.fromkeys(order(model, only), 0)
    last = 'did not respond'
    while True:
        now = time.monotonic()
        until = {m: max(_blocked.get(m, 0) - now, 0) for m in models if tries[m] < 6}
        if not until:
            raise TranscriptionError(f'the speech service {last}, try again later')
        ready = [m for m, left in until.items() if left <= 0]
        if until.get(model, 1e9) <= SHORT_WAIT:
            pick = model
        else:
            pick = ready[0] if ready else min(until, key=until.get)
        wait = until[pick]
        if waited + wait > MAX_WAIT:
            raise ServiceLimit('the speech service is at its usage limit right now; try again in '
                               f'{max(1, round(wait / 60))} min')
        if wait > 0:
            time.sleep(wait)
            waited += wait
        tries[pick] += 1
        try:
            r = _cloudflare(client, path, language, prompt) if pick == CLOUDFLARE else _groq(client, path, pick, language, prompt, words)
        except httpx.TransportError as e:
            last = f'did not respond ({type(e).__name__})'
            _blocked[pick] = time.monotonic() + min(30, 3 * 2 ** tries[pick])
            continue
        if r.status_code == 200:
            return {**(_from_cloudflare(r.json()) if pick == CLOUDFLARE else r.json()), 'model': pick}
        if r.status_code == 429:
            last = 'is at its usage limit'
            # Cloudflare's free amount is per day and has no retry-after: not asked again in this run
            _blocked[pick] = time.monotonic() + (_retry_after(r.headers) or (3600 if pick == CLOUDFLARE else 5 * 2 ** tries[pick]))
        elif r.status_code >= 500:
            last = f'answered HTTP {r.status_code}'
            _blocked[pick] = time.monotonic() + (_retry_after(r.headers) or min(30, 3 * 2 ** tries[pick]))
        elif pick == CLOUDFLARE:            # a spare way must not spoil the run
            last = f'answered HTTP {r.status_code}'
            models = [m for m in models if m != CLOUDFLARE]
        elif r.status_code in (401, 403):
            raise TranscriptionError('speech service authorisation failed (Actor configuration problem)')
        else:
            raise TranscriptionError(f'speech service error HTTP {r.status_code}: {r.text[:200]}')
