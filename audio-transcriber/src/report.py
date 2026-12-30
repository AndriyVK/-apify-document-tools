"""A check of the whole run for CI: the state of every file and the record REPORT with "passed" and a list of problems.
The same file is used by audio-transcriber and social-video-transcript."""
from __future__ import annotations

import re

LOW = 50            # clean speech has 75-90, speech under loud noise about 60, made-up text 40 and less
MAX_PROBLEMS = 1000
NAMES = {'no_speech': 'with sound but no speech', 'silent': 'silent', 'low_confidence': 'with low confidence',
         'incomplete': 'not transcribed to the end'}
KEYS = {'no_speech': 'noSpeech', 'silent': 'silent', 'low_confidence': 'lowConfidence', 'incomplete': 'incomplete'}


class ReportError(ValueError):
    pass


def _phrase(text) -> str:
    return ' '.join(str(text).split())


def count_words(text: str, word: str) -> int:
    """How many times a word or a phrase stands in the text: whole words, any case, any spaces or line breaks between."""
    parts = [re.escape(p) for p in word.split()]
    return len(re.findall(r'(?<!\w)' + r'\s+'.join(parts) + r'(?!\w)', text, re.I)) if parts else 0


def wanted_number(rule: dict) -> tuple[int, float, int | str]:
    """The least and the most times a word may be found, and how that is written in the report."""
    if 'count' in rule:
        return rule['count'], rule['count'], rule['count']
    least, most = rule.get('min'), rule.get('max')
    if least is None and most is None:
        return 1, float('inf'), 'at least 1'
    if most is None:
        return least, float('inf'), f'at least {least}'
    if least is None:
        return 0, most, f'at most {most}'
    return least, most, least if least == most else f'{least}-{most}'


def parse_expected(items) -> list[dict]:
    """'invoice' or {"word": "invoice", "count": 3, "file": "part of the URL, name or title"}; "min" and "max" instead of "count"."""
    out = []
    for item in items or []:
        item = {'word': item} if isinstance(item, (str, int, float)) else item
        if not isinstance(item, dict) or not _phrase(item.get('word') or ''):
            raise ReportError('"expectedWords": every item is a word or an object with "word"')
        rule = {'word': _phrase(item['word'])}
        for k in ('count', 'min', 'max'):
            if item.get(k) is not None:
                if isinstance(item[k], bool) or not isinstance(item[k], int) or item[k] < 0:
                    raise ReportError(f'"expectedWords": "{k}" of "{rule["word"]}" is not a whole number')
                rule[k] = item[k]
        if 'count' in rule and ('min' in rule or 'max' in rule):
            raise ReportError(f'"expectedWords": "{rule["word"]}" has "count" together with "min" or "max"; "count" is an exact number')
        if rule.get('min', 0) > rule.get('max', rule.get('min', 0)):
            raise ReportError(f'"expectedWords": "min" of "{rule["word"]}" is greater than "max"')
        if item.get('file'):
            rule['file'] = str(item['file'])
        out.append(rule)
    return out


def state(segments: list, confidence: float | None, truncated: bool, sound: float, least: float) -> str:
    """'ok', 'silent' (nothing to hear), 'no_speech' (music, noise), 'incomplete' (stopped by the charge limit) or
    'low_confidence'. `sound`: seconds of sound in a file without segments."""
    if not segments:
        return 'silent' if sound < 2 else 'no_speech'
    if truncated:
        return 'incomplete'
    return 'low_confidence' if confidence is not None and confidence < least else 'ok'


def unclear_part(gaps: list | None, duration: float | None) -> float:
    """Seconds of sound without clear speech, when they are a fifth of the recording and more; otherwise 0."""
    seconds = sum(g['end'] - g['start'] for g in gaps or [] if g['status'] == 'unclear')
    return round(seconds, 1) if duration and seconds >= max(5, 0.2 * duration) else 0.0


class Report:
    def __init__(self, inp: dict):
        self.least = float(inp.get('minConfidence') or 0) or None
        self.expected = parse_expected(inp.get('expectedWords'))
        self.absent = [w for w in map(_phrase, inp.get('absentWords') or []) if w]
        self.fail = bool(inp.get('failOnProblems', False))
        # an ordinary run does not pay for one more record
        self.wanted = bool(self.least or self.expected or self.absent or self.fail)
        self.counts = dict.fromkeys(('ok', *KEYS), 0)
        self.errors = self.found = 0
        self.problems: list[dict] = []
        self.used: set[int] = set()

    @property
    def limit(self) -> float:
        return self.least or LOW

    def _add(self, **problem) -> None:
        self.found += 1
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)

    def file(self, url: str, status: str, confidence: float | None, text: str, name: str = '') -> None:
        self.counts[status] += 1
        if status not in ('ok', 'silent'):
            self._add(url=url, status=status, confidence=confidence, characters=len(text.strip()))
        for n, rule in enumerate(self.expected):
            if 'file' in rule and rule['file'].lower() not in f'{url}\n{name}'.lower():
                continue
            self.used.add(n)
            got, (least, most, wanted) = count_words(text, rule['word']), wanted_number(rule)
            if not least <= got <= most:
                self._add(url=url, status='word_count', word=rule['word'], expected=wanted, found=got)
        for word in self.absent:
            if got := count_words(text, word):
                self._add(url=url, status='unexpected_word', word=word, expected=0, found=got)

    def unclear(self, url: str, seconds: float) -> None:
        self._add(url=url, status='unclear_parts', seconds=seconds, message='sound without clear speech, see "gaps"')

    def error(self, url: str, message: str) -> None:
        self.errors += 1
        self._add(url=url, status='error', message=message)

    def skipped(self, url: str, message: str) -> None:
        """A part of the work that was asked for and not done: a run that lost it has not passed."""
        self._add(url=url, status='not_processed', message=message)

    def result(self) -> dict:
        problems, found = list(self.problems), self.found
        for n, rule in enumerate(self.expected):
            if n not in self.used:
                found += 1
                problems.append({'url': None, 'status': 'word_not_checked', 'word': rule['word'],
                                 'message': 'no such file was transcribed in this run'})
        return {'passed': not found, 'files': sum(self.counts.values()), 'ok': self.counts['ok'],
                **{name: self.counts[k] for k, name in KEYS.items()}, 'failedFiles': self.errors,
                'minConfidence': self.limit, 'problemCount': found, 'problems': problems}

    def summary(self) -> str:
        """', 1 silent, 2 with low confidence' for the status message."""
        return ''.join(f', {self.counts[k]} {name}' for k, name in NAMES.items() if self.counts[k])
