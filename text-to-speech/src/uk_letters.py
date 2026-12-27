"""Ukrainian text for the voice (uk_stress). Copied by tools/sync_uk_text.py; edit the original."""
from __future__ import annotations

import os
import re
import unicodedata

import numpy as np

STRESS = '́'
TEXT_VOWELS = set('аеєиіїоуюяАЕЄИІЇОУЮЯ')
IPA_VOWELS = set('aɑɐeɛəiɪɨoɔuʊyʉæ')
WORD = re.compile(r"[\w'’ʼ́-]+")
_stressifier = None
_trie = None
LITE_WORD = re.compile("[А-Яа-яІіЇїЄєҐґ'’ʼ]+")


COMMON = {'була': 'була́', 'його': 'його́', 'завжди': 'завжди́', 'воду': 'во́ду', 'зиму': 'зи́му',
          'вона': 'вона́', 'вони': 'вони́', 'коли': 'коли́', 'тому': 'тому́', 'прошу': 'прошу́',
          'роботу': 'робо́ту', 'роботи': 'робо́ти', 'усі': 'усі́', 'виходять': 'вихо́дять',
          'мішок': 'мішо́к', 'кермо': 'кермо́', 'колеса': 'коле́са',
          'йому': 'йому́', 'її': 'її́', 'нами': 'на́ми', 'вами': 'ва́ми', 'ними': 'ни́ми', 'також': 'тако́ж',
          'років': 'рокі́в', 'роки': 'ро́ки'}
_TECH_STEMS = {
    'сервопри́від': ('',), 'сервопри́вод': ('и', 'ів', 'ам', 'ами', 'ах', 'у', 'а', 'ом', 'і'),
    'випро́буван': ('ня', 'ня', 'ню', 'ням', 'ні', 'ь', 'ням', 'нями', 'нях'),
    'проши́вк': ('а', 'и', 'і', 'у', 'ою', 'ам', 'ами', 'ах'), 'проши́вок': ('',),
    'мікроконтро́лер': ('', 'а', 'у', 'ом', 'і', 'и', 'ів', 'ам', 'ами', 'ах'),
    'контро́лер': ('', 'а', 'у', 'ом', 'і', 'и', 'ів', 'ам', 'ами', 'ах'),
    'перетво́рювач': ('', 'а', 'у', 'ем', 'і', 'і', 'ів', 'ам', 'ами', 'ах'),
    'кронште́йн': ('', 'а', 'у', 'ом', 'і', 'и', 'ів', 'ам', 'ами', 'ах'),
}
COMMON.update({(stem + e).replace('\u0301', ''): stem + e for stem, ends in _TECH_STEMS.items() for e in ends
               if '\u0301' in stem})
for _pre in ('дізна́', 'узна́', 'впізна́'):
    COMMON.update({(_pre + e).replace('\u0301', ''): _pre + e for e in (
        'ю', 'єш', 'є', 'ємо', 'єте', 'ють', 'юсь', 'юся', 'єшся', 'ється', 'ємось', 'ємося', 'єтесь', 'єтеся',
        'ються')})
COMMON.update({w.replace('\u0301', ''): w for w in (
    'користува́ч', 'користувача́', 'користувачі́', 'користувачі́в', 'користувачу́', 'користувачеві́', 'користуваче́м',
    'користувача́м', 'користувача́ми', 'користувача́х', 'клі́кніть', 'клі́кни', 'клі́кнути', 'клі́кніте', 'клі́кнувши',
    'клі́кнув', 'клі́кнула', 'клі́кнемо', 'клі́кнете', 'клі́кну', 'клі́кне')})
COMMON.update({('користува́' + e).replace('\u0301', ''): 'користува́' + e for e in (
    'тися', 'тись', 'ти', 'вся', 'лася', 'лась', 'лися', 'лись', 'лося', 'лось', 'в', 'ла', 'ли', 'ло',
    'тиметься', 'тимуться', 'тимешся', 'тимемося', 'тиметеся', 'тимуся', 'ння', 'ння', 'нні', 'нням')})


def _trie_values(w: str):
    global _trie
    import marisa_trie
    import ukrainian_word_stress.stressify_ as sm
    if _trie is None:
        _trie = marisa_trie.BytesTrie()
        _trie.load(os.path.join(os.path.dirname(sm.__file__), 'data', 'stress.trie'))
    return sm, sm._trie_value(_trie, w)


MEANING = {'за́мок': 'castle', 'замо́к': 'lock', 'за́мку': 'castle', 'замку́': 'lock', 'за́мки': 'castles',
           'замки́': 'locks', 'му́ки': 'torment', 'муки́': 'flour', 'му́ку': 'torment', 'муку́': 'flour',
           "сі́м'я": 'seed', "сім'я́": 'family', 'жи́ла': 'vein', 'жила́': 'she lived', 'о́рган': 'body organ',
           'орга́н': 'pipe organ', 'а́тлас': 'atlas (maps)', 'атла́с': 'satin', 'пра́вило': 'rule',
           'прави́ло': 'it ruled'}


VOWELS = 'аеєиіїоуюяАЕЄИІЇОУЮЯ'


def unstressed(text: str) -> dict[str, dict[str, list[str]]]:
    out = {}
    for m in LITE_WORD.finditer(text):
        w = m.group(0).lower()
        n = sum(c in VOWELS for c in w)
        if w in out or w in COMMON or n < 2 or n > 6 or not CYRILLIC.search(w):
            continue
        s = stressed_text(w)
        marks = [i for i, c in enumerate(s) if c == STRESS]
        if len(marks) == 1:
            continue
        plain = s.replace(STRESS, '')
        if marks:
            at = [i - k for k, i in enumerate(marks)]
        else:
            at = [i + 1 for i, c in enumerate(plain) if c in VOWELS]
        out[w] = {plain[:i] + STRESS + plain[i:]: [plain[:i] + STRESS + plain[i:]] for i in at}
    return out


def readings(text: str) -> dict[str, dict[str, list[str]]]:
    """Words of the text whose stress depends on the meaning or the form («за́мок» / «замо́к», «ру́ки» / «руки́»):
    lower-case word -> {variant with a combining acute accent: its dictionary tags ('Case=Gen Number=Sing NOUN', ...)}.
    Frequent words of COMMON and vocative-only readings are left out."""
    out = {}
    for m in LITE_WORD.finditer(text):
        w = m.group(0).lower()
        if w in out or w in COMMON:
            continue
        sm, values = _trie_values(w)
        if not values:
            continue
        opts = {}
        for tags, accents in sm._parse_dictionary_value(values[0]):
            if accents and len(accents) == 1 and accents[0] <= len(w):
                v = w[:accents[0]] + STRESS + w[accents[0]:]
                opts.setdefault(v, []).append(' '.join(t.replace('upos=', '') for t in tags)
                                              + (f' meaning={MEANING[v]}' if v in MEANING else ''))
        opts = {v: t for v, t in opts.items() if not all('Case=Voc' in x for x in t)} or opts
        if len(opts) > 1:
            out[w] = opts
    return out


def variants(text: str) -> dict[str, list[str]]:
    """readings() without the tags: word -> its stressed variants."""
    return {w: list(o) for w, o in readings(text).items()}


GEN_BEFORE = set('з із зі від до біля без для після коло край серед навколо поблизу вздовж замість крім окрім проти '
                 'позаду попереду всередині ні немає нема бракує багато мало кілька'.split())
LOC_BEFORE = set('на в у по при'.split())
SUBJECT = set('я ти він вона воно ми ви вони'.split())


def by_grammar(text: str, guess: bool = True) -> dict[str, str]:
    """Ambiguous words decided by the word before them, without a language model (checked 28.10.2026 on
    video-dub/tests/stress): a genitive preposition or «ні» / «немає» -> the genitive; a personal pronoun -> the verb;
    «на» / «в» -> the locative; otherwise (guess=True, when no language model decides the rest) a noun is not in the
    genitive singular (subject or object: «ру́ки», «во́ди»; wrong for a genitive after a noun or a verb: «вершину
    гори́»). Words the rules cannot decide (both readings in the same case: «за́мок» / «замо́к») are left out."""
    words = [m.group(0).lower() for m in LITE_WORD.finditer(text)]
    found = readings(text)
    out = {}
    for i, w in enumerate(words):
        if w not in found or w in out:
            continue
        prev = words[i - 1] if i else ''
        prev2 = words[i - 2] if i > 1 else ''
        opts = found[w]

        def having(*need):
            return [v for v, tags in opts.items() if any(all(n in t for n in need) for t in tags)]
        if (prev in GEN_BEFORE or prev2 in GEN_BEFORE and prev.endswith(('ого', 'ої', 'її', 'єї'))
                or prev2 == 'не' and prev in ('було', 'буде', 'стало', 'має')):
            pick = having('Case=Gen', 'Number=Sing') or having('Case=Gen')
        elif prev in SUBJECT:
            pick = having('VERB')
        elif prev in LOC_BEFORE:
            pick = having('Case=Loc', 'Gender=Fem') or having('Case=Loc') or having('Case=Acc')
        elif not guess:
            continue
        else:
            nouns = {v: [t for t in tags if 'NOUN' in t or 'PRON' in t] for v, tags in opts.items()}
            pick = [v for v, t in nouns.items() if t and not all('Case=Gen' in x and 'Number=Sing' in x for x in t)]
        if len(pick) == 1:
            out[w] = pick[0]
    return out


def _stressify_lite(text: str) -> str:
    """Dictionary lookup without stanza's grammar parse (~30 MB instead of ~900 MB of memory). Ambiguous words get
    the dictionary's first variant; measured 27.10.2026: 2.8% of words differ from the full mode, about two thirds
    of them in the full mode's favour."""
    from ukrainian_word_stress import OnAmbiguity
    out, last = [], 0
    for m in LITE_WORD.finditer(text):
        w = m.group(0)
        out.append(text[last:m.start()])
        last = m.end()
        sm, values = _trie_values(w)
        accents = sm._accent_positions_from_values(values, {'text': w}, OnAmbiguity.First) if values else []
        out.append(w[:accents[0]] + STRESS + w[accents[0]:] if accents else w)
    out.append(text[last:])
    return ''.join(out)


def _stressify(text: str) -> str:
    """Dictionary stress; for words with several possible stresses the dictionary's first variant (skipping them
    would leave espeak's guess, which is wrong far more often). UK_STRESS_MODE=lite skips the grammar parse."""
    global _stressifier
    if True:
        return _stressify_lite(text)
    if _stressifier is None:
        from ukrainian_word_stress import OnAmbiguity, StressSymbol, Stressifier
        _stressifier = Stressifier(stress_symbol=StressSymbol.CombiningAcuteAccent, on_ambiguity=OnAmbiguity.First)
    return _stressifier(text)


def stressed_vowel_index(word: str) -> int | None:
    """Index of the stressed vowel among the word's vowels, from a word with a combining acute accent."""
    n = 0
    for i, ch in enumerate(word):
        if ch in TEXT_VOWELS:
            if i + 1 < len(word) and word[i + 1] == STRESS:
                return n
            n += 1
    return None


def restress(phoneme_words: list[list[str]], stressed_words: list[str]) -> tuple[list[list[str]], int]:
    """Moves the primary stress of each phoneme word to the dictionary's vowel. Returns (words, changes)."""
    out, changes = [], 0
    for ph, word in zip(phoneme_words, stressed_words):
        k = stressed_vowel_index(word)
        vowels = [i for i, p in enumerate(ph) if p in IPA_VOWELS]
        if k is None or k >= len(vowels) or sum(1 for c in word if c in TEXT_VOWELS) != len(vowels):
            out.append(ph)
            continue
        old = [i for i, p in enumerate(ph) if p == 'ˈ']
        new = [p for p in ph if p not in ('ˈ', 'ˌ')]
        target = [i for i, p in enumerate(new) if p in IPA_VOWELS][k]
        new.insert(target, 'ˈ')
        if not old or [i for i, p in enumerate(new) if p == 'ˈ'] != old:
            changes += 1
        out.append(new)
    return out, changes


def unstressed_words(text: str) -> list[str]:
    """Words of two or more syllables that the dictionary could not stress (names, loanwords, ambiguous forms)."""
    out = []
    for w in WORD.findall(_stressify(text)):
        if STRESS not in w and sum(c in TEXT_VOWELS for c in w) >= 2 and w.lower() not in out:
            out.append(w.lower())
    return out


COMMON.update({w.replace('\u0301', ''): w for w in ('рока́ми', 'рока́х', 'рока́м')})
COMMON.update({('коха́н' + e).replace('\u0301', ''): 'коха́н' + e for e in (
    'ий', 'а', 'е', 'і', 'ого', 'ої', 'ому', 'ій', 'им', 'ою', 'их', 'ими', 'у', 'ім', 'ая', 'еє', 'ець', 'ця', 'ці',
    'цю', 'цем', 'ки', 'ка', 'ку', 'кою', 'ням', 'ня', 'ню', 'ні')})


def stressed_text(text: str, overrides: dict[str, str] | None = None) -> str:
    """The text with a combining acute accent on the stressed vowels: the dictionary, COMMON and the overrides."""
    stressed = _stressify(text)
    given = [w for w in WORD.findall(text) if STRESS in w]
    if given:
        def keep(m):
            w = m.group(0)
            plain = w.replace(STRESS, '')
            for g in given:
                if g.replace(STRESS, '') == plain and w.count(STRESS) > 1:
                    return g
            return w
        stressed = WORD.sub(keep, stressed)
    overrides = {**COMMON, **(overrides or {})}

    def fix(m):
        w = m.group(0)
        plain = w.replace(STRESS, '')
        o = overrides.get(plain.lower())
        if not o or o.replace(STRESS, '') != plain.lower():
            return w
        i = o.index(STRESS)
        return plain[:i] + STRESS + plain[i:]
    return WORD.sub(fix, stressed)


CYRILLIC = re.compile('[А-Яа-яІіЇїЄєҐґ]')
_PH_WORDS: dict[str, int] = {}


def _phoneme_words(voice, word: str) -> int:
    """How many phoneme words espeak makes of the word alone («YouTube» → 2, «25» → 2, «кнопку» → 1)."""
    w = word.replace(STRESS, '')
    if w not in _PH_WORDS:
        if CYRILLIC.search(w) and not re.search(r'[\d\-]|[A-Za-z]', w):
            _PH_WORDS[w] = 1
        else:
            flat = [p for sent in voice.phonemize(w) for p in sent + [' ']]
            groups = ''.join(p if p == ' ' else 'x' for p in flat).split()
            _PH_WORDS[w] = max(1, len(groups))
            if len(_PH_WORDS) > 20000:
                _PH_WORDS.clear()
    return _PH_WORDS[w]


def phonemize_uk(voice, text: str, overrides: dict[str, str] | None = None) -> tuple[list[list[str]], int]:
    """Sentence phonemes with dictionary stress; returns (sentences, number of words whose stress was moved).
    overrides: lower-case word -> the same word with a combining acute accent, for words the dictionary does not
    stress (e.g. from a language model), or for ambiguous words the model chose by the meaning. COMMON applies
    unless overridden."""
    stressed = stressed_text(text, overrides)
    total = 0
    result = []
    plain_sentences = voice.phonemize(text)
    words = WORD.findall(stressed)
    pos = 0
    for sent in plain_sentences:
        groups, cur = [], []
        for p in sent:
            if p == ' ':
                if cur:
                    groups.append(cur)
                cur = []
            else:
                cur.append(p)
        if cur:
            groups.append(cur)
        core = [[p for p in g if p not in ',.!?;:—…"«»()'] for g in groups]
        tail = [[p for p in g if p in ',.!?;:—…"«»()'] for g in groups]
        n = len([c for c in core if c])
        spans, at, i = [], 0, pos
        while at < n and i < len(words):
            c = _phoneme_words(voice, words[i])
            spans.append((i, at, c))
            at += c
            i += 1
        if at == n and all(core):
            pick = [(w, a) for w, a, c in spans if c == 1 and CYRILLIC.search(words[w])]
            fixed, changes = restress([core[a] for _, a in pick], [words[w] for w, _ in pick])
            total += changes
            for (_, a), f in zip(pick, fixed):
                groups[a] = f + tail[a]
            pos = i
        else:
            chunk = words[pos:pos + n]
            if len(chunk) == n and all(core):
                fixed, changes = restress(core, chunk)
                total += changes
                groups = [f + t for f, t in zip(fixed, tail)]
            pos += n
        flat = []
        for i, g in enumerate(groups):
            if i:
                flat.append(' ')
            flat.extend(g)
        result.append(flat)
    return result, total


PHONEME_PIECE = int(os.environ.get('DUB_PHONEME_PIECE', '110'))


def synthesize_phonemes(voice, sentences: list[list[str]], syn_config=None) -> bytes:
    """16-bit mono PCM of sentences given as phonemes, each read in pieces of at most PHONEME_PIECE phonemes."""
    chunks = []
    for ph in sentences:
        parts = []
        for piece in (_letter_pieces(ph, PHONEME_PIECE) if len(ph) > PHONEME_PIECE else [ph] if ph else []):
            audio = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(piece), syn_config)
            parts.append(np.asarray(audio[0] if isinstance(audio, tuple) else audio, dtype=np.float32).reshape(-1))
        if not parts:
            continue
        audio = np.concatenate(parts) if len(parts) > 1 else parts[0]
        peak = float(np.max(np.abs(audio))) if audio.size else 1.0
        chunks.append((np.clip(audio / (peak or 1.0), -1, 1) * 32767).astype(np.int16).tobytes())
    return b''.join(chunks)


def synthesize_plain(voice, text: str, syn_config=None) -> bytes:
    """The same for a language without a stress dictionary: Piper's own phonemes."""
    return synthesize_phonemes(voice, voice.phonemize(text), syn_config)


def synthesize_uk(voice, text: str, syn_config=None, overrides: dict[str, str] | None = None) -> tuple[bytes, int]:
    """16-bit mono PCM for Ukrainian text with dictionary stress; returns (pcm, stress changes)."""
    sentences, changes = phonemize_uk(voice, text, overrides)
    return synthesize_phonemes(voice, sentences, syn_config), changes


PIECE_MAX = int(os.environ.get('DUB_TEXT_PIECE', '110'))


def _letter_pieces(letters: list[str], limit: int | None = None) -> list[list[str]]:
    """The letters of a phrase in pieces of at most `limit` (unless one word is longer): cut after a sentence end,
    else after a comma or another pause mark, else at a space; each piece keeps its own punctuation."""
    limit = limit or PIECE_MAX
    pieces, rest = [], list(letters)
    while len(rest) > limit:
        cut = 0
        for marks in ('.!?…', ',;:—–-', ' '):
            for i in range(limit, limit // 3, -1):
                if rest[i - 1] in marks and (marks == ' ' or i >= len(rest) or rest[i] == ' '):
                    cut = i
                    break
            if cut:
                break
        if not cut:
            cut = next((i for i in range(limit, len(rest)) if rest[i] == ' '), len(rest))
        piece, rest = rest[:cut], rest[cut:]
        while rest and rest[0] == ' ':
            rest = rest[1:]
        if any(c != ' ' for c in piece):
            pieces.append(piece)
    if any(c != ' ' for c in rest):
        pieces.append(rest)
    return pieces


def synthesize_uk_text(voice, text: str, syn_config=None, overrides: dict[str, str] | None = None) -> bytes:
    """The same for a voice that reads letters, not phonemes (uk_UA-ukrainian_tts: lower-case letters, the stress as
    a combining acute accent, no digits): the stress goes straight into the text."""
    known = voice.config.phoneme_id_map
    text = unicodedata.normalize('NFD', stressed_text(text, overrides).lower().replace('’', "'").replace('ʼ', "'"))
    letters = [c for c in text if c in known]
    parts = []
    for piece in _letter_pieces(letters):
        audio = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(piece), syn_config)
        parts.append(np.asarray(audio[0] if isinstance(audio, tuple) else audio, dtype=np.float32).reshape(-1))
    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 1.0
    peak = peak or 1.0
    return (np.clip(audio / peak, -1, 1) * 32767).astype(np.int16).tobytes()
