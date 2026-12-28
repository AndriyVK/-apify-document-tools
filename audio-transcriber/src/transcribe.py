"""Audio/video -> text with Groq's Whisper API: ffmpeg prepares speech-quality chunks, Groq transcribes them."""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import subprocess

import httpx

from .speech import MODELS, ServiceLimit, TranscriptionError
from .speech import recognise as transcribe_chunk

CHUNK_SECONDS = 600          # 10-minute chunks: ~2.4 MB each at 32 kbit/s, far below the 25 MB API limit


def probe_duration(path: str) -> float:
    """Duration of the first audio stream in seconds; raises if the file has no audio."""
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=duration:format=duration',
                          '-of', 'json', path], capture_output=True, text=True, timeout=120)
    try:
        info = json.loads(out.stdout or '{}')
    except json.JSONDecodeError:
        info = {}
    if not info.get('streams'):
        raise TranscriptionError('no audio track found (not an audio/video file, damaged or unsupported)')
    for value in (info['streams'][0].get('duration'), info.get('format', {}).get('duration')):
        try:
            if value and float(value) > 0:
                return float(value)
        except ValueError:
            pass
    raise TranscriptionError('cannot read the audio duration')


def make_chunks(path: str, outdir: str, duration: float) -> list[tuple[str, float]]:
    """Speech-quality mono MP3 chunks (16 kHz, 32 kbit/s). Returns (chunk path, start offset)."""
    chunks = []
    for i in range(math.ceil(duration / CHUNK_SECONDS)):
        start = i * CHUNK_SECONDS
        dest = os.path.join(outdir, f'chunk-{i:04d}.mp3')
        length = min(CHUNK_SECONDS, duration - start)  # never decode (and pay for) audio past the limit
        # no -ss for the first chunk: seeking to 0 in an MP3 drops its first frames, and with them the first sound of
        # the speech ("Склад" heard as "Клад"; audio-transcriber run HxUWrS0QWeej1pDsX, 26.11.2026)
        seek = ['-ss', str(start)] if start > 0 else []
        res = subprocess.run(['ffmpeg', '-v', 'error', '-y', *seek, '-t', f'{length:.3f}', '-i', path,
                              '-vn', '-ac', '1', '-ar', '16000', '-b:a', '32k', dest],
                             capture_output=True, text=True, timeout=900)
        if res.returncode != 0 or not os.path.exists(dest):
            raise TranscriptionError(f'cannot decode the audio: {res.stderr.strip()[:200]}')
        if os.path.getsize(dest) > 1000:  # skip an empty tail
            chunks.append((dest, float(start)))
    if not chunks:
        raise TranscriptionError('the audio track is empty')
    return chunks


def _silence(seg: dict) -> bool:
    """Whisper's own rule for music or silence it filled with made-up words ("Thank you", "We'll be right back")."""
    return float(seg.get('no_speech_prob') or 0) > 0.6 and float(seg.get('avg_logprob') or 0) < -1


# Phrases Whisper makes up over music, noise or silence (from its training on subtitled videos). A segment made only of
# them is dropped when the audio gives other signs that nobody speaks there (see _made_up).
_STOCK = [
    "thank you", "thanks for watching", "thank you for watching", "we'll be right back", "we will be right back",
    "please subscribe", "subscribe to my channel", "like and subscribe", "see you next time", "see you in the next video",
    "bye", "you", "music", "applause", "subtitles by the amara.org community", "transcribed by", "subtitles by",
    "дякую за перегляд", "дякую", "підписуйтесь на канал", "продовження буде", "субтитри", "редактор субтитрів",
    "спасибо", "спасибо за просмотр", "продолжение следует", "подписывайтесь на канал", "субтитры", "редактор субтитров",
    "untertitel", "untertitel im auftrag des zdf", "sous-titres", "sous-titrage", "merci", "gracias", "subtítulos",
]
_STOCK_RE = re.compile(r'^(?:(?:' + '|'.join(re.escape(p) for p in sorted(_STOCK, key=len, reverse=True))
                       + r')[\s.,!?…]*)+$', re.IGNORECASE)


# The credit of a subtitle maker ("Undertexter av ...", "Napisy: ..."): nobody says it, but it closes many training videos
_CREDIT_RE = re.compile(r'^(?:undertexter|undertekster|teksting|tekstet|napisy|legendas|sottotitoli|ondertiteling|ondertiteld|'
                        r'titulky|titlovi|altyazı|untertitel|untertitelung|sous-titrage|sous-titres|subtítulos|subtitrare|'
                        r'subtitrarea|субтитры|субтитри|редактор субтитров|редактор субтитрів|subtitles|captions|transcribed)'
                        r'\b.{0,60}$', re.IGNORECASE)


def _flickers(segments: list[dict]) -> set[int]:
    """Numbers of segments that belong to a list Whisper writes over knocks and clicks: "18." "19." "20.", many of them
    lasting almost no time. A person who counts aloud needs a third of a second for every number."""
    short = [float(s.get('end') or 0) - float(s.get('start') or 0) < 0.12 for s in segments]
    digits = [not re.search(r'[^\W\d_]', s.get('text') or '') for s in segments]

    def runs(flags):
        start = None
        for i, flag in enumerate([*flags, False]):
            if flag and start is None:
                start = i
            elif not flag and start is not None:
                yield range(start, i)
                start = None
    out = {i for r in runs(short) if len(r) >= 5 for i in r}
    return out | {i for r in runs(digits) if len(r) >= 5 and sum(short[k] for k in r) >= 3 for i in r}


def _made_up(seg: dict, text: str) -> bool:
    """A stock phrase where the audio shows no clear speech, or one stretched over a long stretch of audio."""
    plain = re.sub(r'[\[\]()♪*#~-]', ' ', text).strip()
    if not re.search(r'\w', plain):
        return True                                   # "(music)", "♪♪", "."
    length = float(seg.get('end') or 0) - float(seg.get('start') or 0)
    if length > 20 and len(plain) < length:          # under 1 character a second for 20+ s: speech runs 10-15 a second
        return True
    if not _STOCK_RE.match(plain) and not _CREDIT_RE.match(plain):
        return False
    return (float(seg.get('no_speech_prob') or 0) > 0.3 or float(seg.get('avg_logprob') or 0) < -0.7
            or length > 3 + len(plain) / 4)            # a few words over many seconds: nobody is saying them


# Ukrainian place names Whisper often mishears ("Lviv" -> "Elvive"). Passed as part of the prompt, spelled the way the
# output language writes them; only when the language is set: with automatic detection Whisper sometimes wrote the
# list out instead of the speech (audio-transcriber run fqodYm9Ivps9fXH5B, 7.11.2026).
GLOSSARY = {
    'en': 'Kyiv, Lviv, Kharkiv, Odesa, Dnipro, Zaporizhzhia, Vinnytsia, Mykolaiv, Kherson, Chernihiv, Poltava, '
          'Ivano-Frankivsk, Ternopil, Lutsk, Rivne, Uzhhorod, Chernivtsi, Zhytomyr, Sumy, Cherkasy, Kryvyi Rih, Mariupol.',
    'uk': 'Київ, Львів, Харків, Одеса, Дніпро, Запоріжжя, Вінниця, Миколаїв, Херсон, Чернігів, Полтава, '
          'Івано-Франківськ, Тернопіль, Луцьк, Рівне, Ужгород, Чернівці, Житомир, Суми, Черкаси, Кривий Ріг, Маріуполь.',
    'ru': 'Киев, Львов, Харьков, Одесса, Днепр, Запорожье, Винница, Николаев, Херсон, Чернигов, Полтава, '
          'Ивано-Франковск, Тернополь, Луцк, Ровно, Ужгород, Черновцы, Житомир, Сумы, Черкассы, Кривой Рог, Мариуполь.',
}


def iso_language(name: str | None) -> str | None:
    """Whisper reports the language by name ("ukrainian"); the two-letter code, or None."""
    name = (name or '').strip().lower()
    return name if len(name) == 2 else _ISO.get(name)


def _misheard_names(text: str, language: str | None) -> bool:
    """With automatic language detection the place-name hint is not sent; a word close to (but not) one of the names
    ("Lvi", "Elvive" for Lviv) means the chunk is worth a second pass with the language and the hint."""
    names = {n.strip().lower() for n in GLOSSARY.get(language or '', '').rstrip('.').split(',')}
    names = {n for n in names if len(n) >= 4 and ' ' not in n and '-' not in n}
    for w in set(re.findall(r'\w{3,}', text.lower())):
        if w in names:
            continue
        for n in names:
            if w[:2] == n[:2] or w[-2:] == n[-2:] or n in w:
                if difflib.SequenceMatcher(None, w, n).ratio() >= 0.75:
                    return True
    return False


def _prompt(vocabulary: str | None, language: str | None) -> str:
    """The user's own vocabulary first, then the place names for the spoken language (none when it is detected)."""
    names = GLOSSARY.get(language, '') if language else ''
    return ' '.join(p for p in ((vocabulary or '').strip()[:400], names) if p)


def _prompt_words(prompt: str) -> set[str]:
    return {w for w in re.findall(r'\w+', prompt.lower()) if len(w) >= 3}


_LATIN_SCRIPT = {'english', 'german', 'french', 'spanish', 'portuguese', 'italian', 'polish', 'dutch', 'turkish', 'czech',
                 'romanian', 'swedish', 'indonesian', 'vietnamese', 'danish', 'norwegian', 'finnish', 'hungarian',
                 'slovak', 'croatian', 'lithuanian', 'latvian', 'estonian', 'malay', 'tagalog', 'swahili'}


def _echoed(res: dict, words: set[str]) -> bool:
    """Whisper sometimes writes out its prompt instead of the speech ("Київ, Львів, Харків..." over an English
    recording, with the names misspelled). Signs: a segment or most of the chunk made of prompt words, or text in
    Cyrillic where Whisper itself detected a Latin-script language."""
    if not words:
        return False
    text = ' '.join(s.get('text') or '' for s in res.get('segments') or [])
    letters = re.findall(r'[^\W\d_]', text)
    cyrillic = sum(1 for c in letters if '\u0400' <= c <= '\u04ff')
    if (res.get('language') or '').lower() in _LATIN_SCRIPT and letters and cyrillic > 0.5 * len(letters):
        return True

    def hits(part):
        found = re.findall(r'\w+', part.lower())
        return len(found), sum(1 for w in found if w in words or difflib.get_close_matches(w, words, 1, 0.7))
    total = hit = 0
    for s in res.get('segments') or []:
        n, h = hits(s.get('text') or '')
        if n >= 4 and h >= 0.5 * n:
            return True
        items = [p.strip() for p in re.split(r'[,.;]', s.get('text') or '') if p.strip()]
        if (len(items) >= 6 and all(len(p.split()) <= 2 and p[0].isupper() for p in items)
                and h >= 0.3 * n):            # "Кијов, Львів, Карків, Суми, ...": a list of names, not speech
            return True
        total, hit = total + n, hit + h
    return total >= 3 and hit >= 0.5 * total


_ISO = {'english': 'en', 'ukrainian': 'uk', 'russian': 'ru', 'german': 'de', 'french': 'fr', 'spanish': 'es',
        'portuguese': 'pt', 'italian': 'it', 'polish': 'pl', 'dutch': 'nl', 'turkish': 'tr', 'czech': 'cs',
        'romanian': 'ro', 'swedish': 'sv', 'arabic': 'ar', 'hindi': 'hi', 'indonesian': 'id', 'vietnamese': 'vi',
        'chinese': 'zh', 'japanese': 'ja', 'korean': 'ko'}
GAP_SECONDS = 5.0      # a stretch this long with no text, or almost none, is checked for missed speech
MIN_SPEECH = 2.0       # ...and re-recognised when it holds at least this many seconds of sound
MAX_GAPS = 8           # checks per file at most: every one is a request, and the day has a limit of them


def _sure(seg: dict) -> float:
    """How sure Whisper is of a segment, 0-100."""
    return 100 * math.exp(min(float(seg.get('avg_logprob') or 0), 0))


def _mean(segments: list[dict]) -> float | None:
    """Average confidence, long segments count more. Takes the working field out of the segments."""
    marks = [(s.pop('_sure', None), len(s['text'])) for s in segments]
    marks = [(c, n) for c, n in marks if c is not None and n]
    return round(sum(c * n for c, n in marks) / sum(n for _, n in marks), 1) if marks else None


def _sound_seconds(path: str, start: float, length: float) -> float:
    """Seconds of sound (not silence) in a stretch of the file, by ffmpeg's silencedetect."""
    res = subprocess.run(['ffmpeg', '-v', 'info', '-nostats', '-ss', f'{start:.3f}', '-t', f'{length:.3f}', '-i', path,
                          '-vn', '-af', 'silencedetect=noise=-35dB:d=0.6', '-f', 'null', '-'],
                         capture_output=True, text=True, timeout=300)
    silent, opened = 0.0, None
    for line in res.stderr.splitlines():
        m = re.search(r'silence_start: (-?[\d.]+)', line)
        if m:
            opened = max(0.0, float(m.group(1)))
        m = re.search(r'silence_duration: ([\d.]+)', line)
        if m:
            silent, opened = silent + float(m.group(1)), None
    if opened is not None:
        silent += max(0.0, length - opened)
    return max(0.0, length - silent)


def _candidates(segments: list[dict], duration: float) -> list[tuple[float, float, int | None]]:
    """(start, end, index of the near-empty segment or None for a gap between segments) where speech may be missing."""
    out, prev_end = [], 0.0
    for i, s in enumerate(segments):
        if s['start'] - prev_end >= GAP_SECONDS:
            out.append((prev_end, s['start'], None))
        length = s['end'] - s['start']
        if length >= GAP_SECONDS and len(s['text']) < 2 * length:    # speech runs 10-15 characters a second
            out.append((s['start'], s['end'], i))
        prev_end = max(prev_end, s['end'])
    if duration - prev_end >= GAP_SECONDS:
        out.append((prev_end, duration, None))
    return out


def _fill_gaps(client, path: str, workdir: str, segments: list[dict], duration: float, *, model: str,
               language: str | None) -> tuple[list[dict], list[dict]]:
    """Re-recognises stretches where Whisper wrote nothing or one word over seconds of sound (it sometimes skips a
    sentence or two). Returns the segments with the found speech put in, and the list of such places."""
    gaps, replace, add = [], set(), []
    asked = 0
    for n, (start, end, idx) in enumerate(_candidates(segments, duration)[:60]):
        if _sound_seconds(path, start, end - start) < MIN_SPEECH:
            continue
        place = {'start': round(start, 2), 'end': round(end, 2), 'status': 'unclear',
                 'text': segments[idx]['text'] if idx is not None else ''}
        if asked >= MAX_GAPS:       # named, but not listened to again
            gaps.append(place)
            continue
        asked += 1
        cut = os.path.join(workdir, f'gap-{n:03d}.mp3')
        lo, hi = start, min(duration, end + 0.3)   # no margin before: it brought back the previous sentence's end
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{lo:.3f}', '-t', f'{hi - lo:.3f}', '-i', path,
                            '-vn', '-ac', '1', '-ar', '16000', '-b:a', '32k', cut], capture_output=True, timeout=300)
        if r.returncode != 0 or not os.path.exists(cut):
            continue
        try:
            res = transcribe_chunk(client, cut, model=model, language=language, prompt=None)
        except TranscriptionError:      # an extra check must not cost the transcript
            gaps.append(place)
            asked = MAX_GAPS
            continue
        found = []
        for s in res.get('segments') or []:
            text = (s.get('text') or '').strip()
            if (text and not _silence(s) and not _made_up(s, text) and float(s.get('no_speech_prob') or 0) < 0.5
                    and float(s.get('avg_logprob') or 0) > -1.0):
                found.append({'start': round(lo + float(s['start']), 2), 'end': round(min(lo + float(s['end']), hi), 2),
                              'text': text, '_sure': _sure(s)})
        old = segments[idx]['text'] if idx is not None else ''
        new = ' '.join(s['text'] for s in found)
        if len(new) >= max(20, 3 * len(old)):
            gaps.append({'start': round(start, 2), 'end': round(end, 2), 'status': 'filled', 'text': new})
            add += found
            if idx is not None:
                replace.add(idx)
        else:
            gaps.append({'start': round(start, 2), 'end': round(end, 2), 'status': 'unclear', 'text': old})
    if add:
        segments = sorted([s for i, s in enumerate(segments) if i not in replace] + add, key=lambda s: s['start'])
    return segments, gaps


def transcribe(path: str, workdir: str, *, quality: str = 'accurate', language: str | None = None,
               prompt: str | None = None, max_minutes: int | None = None, media_seconds: float | None = None,
               word_timestamps: bool = False, only: bool = False) -> dict:
    """Returns {'text', 'segments', 'language', 'duration', 'minutes', 'truncated', 'model', 'gaps'}. media_seconds: the video's own
    length from the site; audio past it (a longer music track) is not transcribed."""
    duration = probe_duration(path)
    if media_seconds and media_seconds > 0:
        duration = min(duration, media_seconds + 1)
    truncated, stopped, used = False, None, []
    if max_minutes is not None and duration > max_minutes * 60:
        duration, truncated = max_minutes * 60.0, True
    model = MODELS.get(quality, MODELS['accurate'])
    segments, texts, detected, all_words = [], [], None, []
    prompt = _prompt(prompt, language)
    words = _prompt_words(prompt)
    with httpx.Client(timeout=httpx.Timeout(300, connect=30)) as client:
        for chunk, offset in make_chunks(path, workdir, duration):
            tail = texts[-1][-200:] if texts else ''
            ask = dict(model=model, only=only, words=word_timestamps)
            try:
                res = transcribe_chunk(client, chunk, language=language, prompt=(prompt + ' ' + tail).strip(), **ask)
                if _echoed(res, words):          # the prompt came back instead of the speech: again without it
                    res = transcribe_chunk(client, chunk, language=language, prompt=tail or None, **ask)
            except ServiceLimit as e:
                if offset == 0:
                    raise
                # the part that is ready is worth more than an error: only it is returned and charged
                duration, truncated, stopped = offset, True, str(e)
                break
            used.append(res.get('model') or model)
            spoken = iso_language(res.get('language'))
            if not language and spoken in GLOSSARY and _misheard_names(res.get('text') or '', spoken):
                # detected language with a place name that looks misheard: once more with the language and the names
                hint = _prompt(None, spoken)
                try:
                    again = transcribe_chunk(client, chunk, language=spoken, prompt=(hint + ' ' + tail).strip(), **ask)
                except ServiceLimit:
                    again = {}
                if (again.get('text') or '').strip() and not _echoed(again, _prompt_words(hint)):
                    again.setdefault('language', res.get('language'))
                    res = again
            for w in res.get('words') or []:
                if offset + float(w.get('start', 0)) < duration and str(w.get('word', '')).strip():
                    all_words.append({'start': round(offset + float(w['start']), 2),
                                      'end': round(min(offset + float(w['end']), duration), 2),
                                      'word': str(w['word']).strip()})
            detected = detected or res.get('language')
            texts.append((res.get('text') or '').strip())
            flickers = _flickers(res.get('segments') or [])
            for k, s in enumerate(res.get('segments') or []):
                text = (s.get('text') or '').strip()
                if k in flickers or _silence(s) or _made_up(s, text):
                    continue
                if segments and segments[-1]['text'] == text and offset + float(s['start']) - segments[-1]['end'] < 2:
                    continue                          # Whisper's repetition loop: the same line again and again
                if text and offset + float(s['start']) < duration:
                    segments.append({'start': round(offset + float(s['start']), 2),
                                     'end': round(min(offset + float(s['end']), duration), 2), 'text': text,
                                     '_sure': _sure(s)})
        segments, gaps = _fill_gaps(client, path, workdir, segments, duration, model=model,
                                    language=language or _ISO.get((detected or '').lower()))
    # the full text is rebuilt from the kept segments, so dropped made-up lines do not come back through it
    texts = [' '.join(s['text'] for s in segments)] if segments else []
    confidence = _mean(segments)
    sound = 0.0 if segments else _sound_seconds(path, 0.0, duration)     # nothing found: silence or music
    out = {'text': '\n'.join(t for t in texts if t), 'segments': segments, 'language': detected,
           'duration': round(duration, 2), 'minutes': max(1, math.ceil(duration / 60)), 'truncated': truncated,
           'model': ' + '.join(dict.fromkeys(used)) or model, 'stopped': stopped,
           'gaps': gaps, 'confidence': confidence, 'sound': sound}
    if word_timestamps:
        # words of dropped (made-up, silent) segments are dropped too
        out['words'] = [w for w in all_words
                        if any(s['start'] - 0.3 <= w['start'] <= s['end'] + 0.3 for s in segments)]
    return out


def _ts(seconds: float, sep: str) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}'


def to_srt(segments: list[dict]) -> str:
    return '\n'.join(f"{i}\n{_ts(s['start'], ',')} --> {_ts(s['end'], ',')}\n{s['text']}\n"
                     for i, s in enumerate(segments, 1))


def to_vtt(segments: list[dict]) -> str:
    return 'WEBVTT\n\n' + '\n'.join(f"{_ts(s['start'], '.')} --> {_ts(s['end'], '.')}\n{s['text']}\n" for s in segments)
