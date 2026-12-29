"""A check of the whole run for CI: record REPORT with "passed" and a list of problems. The same file is used by
document-to-markdown and image-to-text-ocr."""
from __future__ import annotations

import re

LOW = 60            # confidence below which a page is worth a look when the user gave no limit
MAX_PROBLEMS = 1000
NAMES = {'unread': 'without text but not blank', 'low_confidence': 'with low confidence', 'blank': 'blank'}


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
    """'Total' or {"word": "Total", "count": 3, "page": 2, "file": "part of the URL or name"}; "min" and "max" instead of "count"."""
    out = []
    for item in items or []:
        item = {'word': item} if isinstance(item, (str, int, float)) else item
        if not isinstance(item, dict) or not _phrase(item.get('word') or ''):
            raise ReportError('"expectedWords": every item is a word or an object with "word"')
        rule = {'word': _phrase(item['word'])}
        for k in ('count', 'min', 'max', 'page'):
            if item.get(k) is not None:
                if isinstance(item[k], bool) or not isinstance(item[k], int) or item[k] < (k == 'page'):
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


class Report:
    def __init__(self, inp: dict):
        self.least = float(inp.get('minConfidence') or 0) or None
        self.expected = parse_expected(inp.get('expectedWords'))
        self.absent = [w for w in map(_phrase, inp.get('absentWords') or []) if w]
        self.fail = bool(inp.get('failOnProblems', False))
        self.counts = {'ok': 0, 'blank': 0, 'low_confidence': 0, 'unread': 0}
        self.errors = self.found = 0
        self.problems: list[dict] = []
        self.texts: list[tuple[int | None, str]] = []       # pages of the current file
        self.used: set[int] = set()

    @property
    def limit(self) -> float:
        return self.least or LOW

    def _add(self, **problem) -> None:
        self.found += 1
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)

    def page(self, url: str, page: int | None, status: str, confidence: float | None, text: str) -> None:
        self.counts[status] += 1
        self.texts.append((page, text))
        if status in ('unread', 'low_confidence'):
            self._add(url=url, page=page, status=status, confidence=confidence, characters=len(text.strip()))

    def unread_area(self, url: str, page: int | None, areas: int) -> None:
        self._add(url=url, page=page, status='unread_area', areas=areas, message='lines of text were not read or were read with doubt')

    def check_numbers(self, url: str, page: int | None, numbers: list[str]) -> None:
        self._add(url=url, page=page, status='check_numbers', numbers=list(dict.fromkeys(numbers))[:50],
                  message='numbers that may be read wrong: from pale lines or beside rows of dots')

    def error(self, url: str, message: str) -> None:
        self.errors += 1
        self.texts = []
        self._add(url=url, page=None, status='error', message=message)

    def skipped(self, url: str, message: str) -> None:
        """A part of the input that was not processed: a run that lost it has not passed."""
        self._add(url=url, page=None, status='not_processed', message=message)

    def end_of_file(self, url: str, name: str = '') -> None:
        """Expected and absent words of a file whose pages were all given."""
        pages, self.texts = self.texts, []
        whole = '\n'.join(t for _, t in pages)
        for n, rule in enumerate(self.expected):
            if 'file' in rule and rule['file'].lower() not in f'{url}\n{name}'.lower():
                continue
            page = rule.get('page')
            if page is not None and page not in [p for p, _ in pages]:
                continue        # another file or a page that was not asked for; never met at all: see `result`
            self.used.add(n)
            got = count_words(whole if page is None else '\n'.join(t for p, t in pages if p == page), rule['word'])
            least, most, wanted = wanted_number(rule)
            if not least <= got <= most:
                self._add(url=url, page=page, status='word_count', word=rule['word'], expected=wanted, found=got)
        for word in self.absent:
            for page, text in pages:
                if got := count_words(text, word):
                    self._add(url=url, page=page, status='unexpected_word', word=word, expected=0, found=got)

    def result(self) -> dict:
        problems, found = list(self.problems), self.found
        for n, rule in enumerate(self.expected):
            if n not in self.used:
                found += 1
                problems.append({'url': None, 'page': rule.get('page'), 'status': 'word_not_checked', 'word': rule['word'],
                                 'message': 'no such page or file was read in this run'})
        return {'passed': not found, 'pages': sum(self.counts.values()), 'ok': self.counts['ok'], 'blank': self.counts['blank'],
                'lowConfidence': self.counts['low_confidence'], 'unread': self.counts['unread'], 'failedFiles': self.errors,
                'minConfidence': self.limit, 'problemCount': found, 'problems': problems}

    def summary(self) -> str:
        """', 1 blank, 2 with low confidence' for the status message."""
        return ''.join(f', {self.counts[k]} {name}' for k, name in NAMES.items() if self.counts[k])
