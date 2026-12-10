from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass

from .latin import (
    HONORIFICS,
    LATIN_LABELS,
    LATIN_LOWER,
    LATIN_UPPER,
    NAME_PARTICLES,
    classify_latin,
    has_cyrillic,
    qualified_label,
    same_name,
)
from .lexicon import (
    CAPITALIZED,
    COMMON,
    FIO_LABELS_ROLE,
    FIO_LABELS_STRONG,
    FIRST_NAME,
    LOWER,
    OTHER,
    PARTICLE,
    PATRONYMIC,
    PATRONYMIC_PARTICLES,
    STOP,
    SURNAME,
    UPPER,
    classify_word,
    is_geo,
    normalize_word,
)

Span = tuple[int, int]

INITIALS_1 = "init1"
INITIALS_2 = "init2"

NAME_LIKE = frozenset({FIRST_NAME, SURNAME, CAPITALIZED})
_SP = r"[ \t ]"

_UP = UPPER + LATIN_UPPER
_L = _UP + LOWER + LATIN_LOWER

_TOKEN_RE = re.compile(
    rf"(?P<init>(?<![{_L}\d])[{_UP}]\.(?:{_SP}?[{_UP}]\.)?)"
    rf"|(?P<word>[{_L}]+(?:(?:[-‐]|['’](?![sS](?![{_L}])))[{_L}]+)*)"
)
_GAP_RE = re.compile(rf"{_SP}{{0,3}}")
_LABEL_RE = re.compile(
    rf"(?<![{_L}])(?:"
    rf"(?i:{FIO_LABELS_STRONG})(?:{_SP}*[:\-–—]|(?={_SP})|(?=\r?\n))"
    rf"|(?i:{FIO_LABELS_ROLE}|{LATIN_LABELS}){_SP}*[:\-–—]"
    rf"|(?:{HONORIFICS})\.?(?={_SP})"
    rf"){_SP}*(?:\r?\n{_SP}*)?"
)
_WORD_RE = re.compile(rf"[{_L}]+(?:[-‐'’][{_L}]+)*")
_LINK_RE = re.compile(r"[ \t]*(?:/|\(|\r?\n)[ \t]*")
_LINK_BEFORE_RE = re.compile(r"[ \t]*(?:/|\(|\r?\n)[ \t]*$")

_ORG_FORM_RE = re.compile(
    r"(?<![\w])(?:ТОО|АО|ГУ|КГУ|РГУ|РГП|ГКП|КГП|НАО|ОО|ОФ|ПК|ЖШС|АҚ|МКМ|КММ|ООО|ЗАО|ОАО|ПАО"
    r"|LLP|JSC|LLC|Ltd|ИП|(?i:компания|корпорация|фирма|банк|фонд|холдинг))\.?\s*$"
)
_ORG_PREFIX_RE = re.compile(
    r"(?<![\w])(?:ТОО|АО|ГУ|КГУ|РГУ|РГП|ГКП|КГП|НАО|ЖШС|АҚ|ООО|ЗАО|ОАО|ПАО|LLP|JSC|LLC)\s+$"
)
_ORG_AFTER_RE = re.compile(_SP + r"*,?" + _SP + r"*(?:LLP|JSC|LLC|Ltd|Inc|PLC|GmbH|Corp)\b")
_ADDRESS_BEFORE_RE = re.compile(
    r"(?<![\w])(?i:ул|улица|пр|пр-т|просп|проспект|пер|переулок|б-р|бульвар|мкр|мкрн|микрорайон"
    r"|пл|площадь|наб|набережная|шоссе|тупик|проезд|им|имени|ul|str|prospekt|mkr|named\s+after)\.?" + _SP + r"*$"
)
_ADDRESS_AFTER_RE = re.compile(
    _SP + r"*(?i:көшесі|көш\.|даңғылы|даң\.|шағын\s?ауданы|алаңы|атындағы|ауданы|облысы"
    r"|қаласы|ауылы|көшесінде|даңғылында|street|st\.|str\.|avenue|ave\b|road|rd\.|boulevard|blvd"
    r"|lane|square|prospect|microdistrict|district|highway)"
)
_QUOTES = {"«": "»", "“": "”", '"': '"'}

@dataclass
class _Token:
    start: int
    end: int
    kind: str
    caps: bool = False

def _tokenize(text: str, label_ranges: list[Span]) -> list[_Token]:
    tokens: list[_Token] = []
    for m in _TOKEN_RE.finditer(text):
        if any(s <= m.start() < e for s, e in label_ranges):
            kind = STOP
        elif m.group("init"):
            kind = INITIALS_2 if sum(c.isupper() for c in m.group()) == 2 else INITIALS_1
        else:
            word = m.group()
            if not has_cyrillic(word):
                kind = classify_latin(word)
            elif (word.islower() or word.isupper()) and normalize_word(word) in PATRONYMIC_PARTICLES:
                kind = PARTICLE
            elif word[0].isupper():
                kind = classify_word(word)
            else:
                kind = OTHER
        tokens.append(_Token(m.start(), m.end(), kind, m.group().isupper() and len(m.group()) > 1))
    return _merge_particles(tokens, text)

def _merge_particles(tokens: list[_Token], text: str) -> list[_Token]:
    result: list[_Token] = []
    for tok in tokens:
        if tok.kind == PARTICLE:
            prev = result[-1] if result else None
            if prev and prev.kind in NAME_LIKE | {COMMON} and _GAP_RE.fullmatch(text, prev.end, tok.start):
                result[-1] = _Token(prev.start, tok.end, PATRONYMIC, prev.caps)
                continue
            tok = _Token(tok.start, tok.end, OTHER)
        while (
            tok.kind in NAME_LIKE and result and result[-1].kind == OTHER
            and text[result[-1].start:result[-1].end] in NAME_PARTICLES
            and _GAP_RE.fullmatch(text, result[-1].end, tok.start)
        ):
            tok = _Token(result.pop().start, tok.end, tok.kind, tok.caps)
        result.append(tok)
    return result

def _runs(tokens: list[_Token], text: str) -> list[list[_Token]]:
    runs: list[list[_Token]] = []
    current: list[_Token] = []
    for tok in tokens:
        if tok.kind in (STOP, OTHER):
            if current:
                runs.append(current)
            current = []
            continue
        if current and not _GAP_RE.fullmatch(text, current[-1].end, tok.start):
            runs.append(current)
            current = []
        current.append(tok)
    if current:
        runs.append(current)
    return runs

def _mid_sentence(text: str, pos: int) -> bool:
    before = text[:pos].rstrip(" \t ")
    return bool(before) and (before[-1].islower() or before[-1].isdigit() or before[-1] in ",:")

def _rule_spans(run: list[_Token], text: str) -> list[Span]:
    spans: list[Span] = []
    covered = [False] * len(run)

    def add(lo: int, hi: int) -> None:
        spans.append((run[lo].start, run[hi].end))
        for k in range(lo, hi + 1):
            covered[k] = True

    for i, tok in enumerate(run):
        if tok.kind != PATRONYMIC:
            continue
        left = 0
        while left < 2 and i - left - 1 >= 0 and run[i - left - 1].kind in NAME_LIKE:
            left += 1
        hi = i
        if left == 1 and i + 1 < len(run) and run[i + 1].kind in (SURNAME, CAPITALIZED):
            hi = i + 1
        add(i - left, hi)

    for i, tok in enumerate(run):
        if tok.kind not in (INITIALS_1, INITIALS_2) or covered[i]:
            continue
        allowed = NAME_LIKE if tok.kind == INITIALS_2 else {SURNAME}
        left = i - 1 if i > 0 and run[i - 1].kind in allowed else None
        right = i + 1 if i + 1 < len(run) and run[i + 1].kind in allowed else None
        if left is not None and right is not None:
            pick = right if run[right].kind == SURNAME and run[left].kind != SURNAME else left
        else:
            pick = left if left is not None else right
        if pick is not None:
            add(min(i, pick), max(i, pick))

    for i, tok in enumerate(run):
        if tok.kind != FIRST_NAME or covered[i]:
            continue
        lo = i - 1 if i > 0 and run[i - 1].kind in NAME_LIKE else i
        hi = i + 1 if i + 1 < len(run) and run[i + 1].kind in NAME_LIKE | {PATRONYMIC} else i
        if lo != hi or _mid_sentence(text, tok.start):
            add(lo, hi)
    return spans

def _label_spans(text: str, tokens: list[_Token], labels: list[re.Match[str]]) -> list[Span]:
    spans: list[Span] = []
    starts = {tok.start: idx for idx, tok in enumerate(tokens)}
    for label in labels:
        idx = starts.get(label.end())
        if idx is None:
            continue
        taken: list[_Token] = []
        for tok in tokens[idx:idx + 4]:
            if tok.kind in (STOP, OTHER):
                break
            if taken and not _GAP_RE.fullmatch(text, taken[-1].end, tok.start):
                break
            taken.append(tok)
        if taken and (len(taken) > 1 or taken[0].kind not in (INITIALS_1, INITIALS_2)):
            spans.append((taken[0].start, taken[-1].end))
    return spans

def _refine_ner(text: str, tokens: list[_Token], start: int, end: int) -> list[Span]:
    inside = list(range(bisect_right(tokens, start, key=lambda t: t.end), bisect_left(tokens, end, key=lambda t: t.start)))
    stopped = any(tokens[i].kind == STOP for i in inside)
    core = {FIRST_NAME, SURNAME, CAPITALIZED, PATRONYMIC, INITIALS_1, INITIALS_2}
    while inside and tokens[inside[0]].kind not in core:
        inside.pop(0)
    while inside and tokens[inside[-1]].kind not in core:
        inside.pop()
    if not inside:
        return []
    chosen = [tokens[i] for i in inside]
    words = [tok for tok in chosen if tok.kind not in (INITIALS_1, INITIALS_2)]
    latin = not has_cyrillic(text[start:end])
    if not any(tok.kind in {FIRST_NAME, SURNAME, PATRONYMIC} for tok in chosen) and (
        all(tok.caps for tok in words) or latin and (stopped or len(words) < 2)
    ):
        return []
    lo, hi = inside[0], inside[-1]
    for _ in range(2):
        if lo > 0 and tokens[lo - 1].kind in core and _GAP_RE.fullmatch(text, tokens[lo - 1].end, tokens[lo].start):
            lo -= 1
        if hi + 1 < len(tokens) and tokens[hi + 1].kind in core and _GAP_RE.fullmatch(
            text, tokens[hi].end, tokens[hi + 1].start
        ):
            hi += 1
    cuts = [k for k in range(lo + 1, hi + 1) if not _GAP_RE.fullmatch(text, tokens[k - 1].end, tokens[k].start)]
    spans = []
    for first, last in zip([lo, *cuts], [*cuts, hi + 1]):
        part = [tok for tok in tokens[first:last] if tok.kind in core]
        if part:
            spans.append((part[0].start, part[-1].end))
    return spans

def _inside_org_quotes(text: str, start: int, end: int) -> bool:
    left = text[max(0, start - 80):start]
    for opening, closing in _QUOTES.items():
        pos = left.rfind(opening)
        if pos < 0:
            continue
        if opening == '"':
            if text.count('"', 0, start) % 2 == 0:
                continue
        elif closing in left[pos + 1:]:
            continue
        if closing not in text[end:end + 80]:
            continue
        quote_at = start - len(left) + pos
        if _ORG_FORM_RE.search(text, max(0, quote_at - 30), quote_at):
            return True
    return False

def _rejected(text: str, start: int, end: int) -> bool:
    if _inside_org_quotes(text, start, end):
        return True
    if _ORG_PREFIX_RE.search(text, max(0, start - 10), start):
        return True
    if _ADDRESS_BEFORE_RE.search(text, max(0, start - 20), start):
        return True
    if _ADDRESS_AFTER_RE.match(text, end) or _ORG_AFTER_RE.match(text, end):
        return True
    words = _WORD_RE.findall(text, start, end)
    return bool(words) and all(is_geo(w) for w in words if len(w) > 1)

def _merge(spans: Iterable[Span], text: str) -> list[Span]:
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and (start <= merged[-1][1] or _GAP_RE.fullmatch(text, merged[-1][1], start)):
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]

def _transliterations(text: str, runs: list[list[_Token]], spans: list[Span]) -> list[Span]:
    by_start = {run[0].start: (run[0].start, run[-1].end) for run in runs}
    by_end = {run[-1].end: (run[0].start, run[-1].end) for run in runs}
    found = []
    for s, e in spans:
        after = _LINK_RE.match(text, e)
        before = _LINK_BEFORE_RE.search(text, max(0, s - 10), s)
        for run in (after and by_start.get(after.end()), before and by_end.get(before.start())):
            if run and same_name(text[s:e], text[run[0]:run[1]]):
                found.append(run)
    return found

def find_fio(text: str, ner_spans: Iterable[Span] = ()) -> list[Span]:
    if not any(c.isupper() for c in text):
        return []
    labels = [m for m in _LABEL_RE.finditer(text) if not qualified_label(text, m.start())]
    tokens = _tokenize(text, [(m.start(), m.end()) for m in labels])
    runs = _runs(tokens, text)
    spans: list[Span] = []
    for run in runs:
        spans += _rule_spans(run, text)
    spans += _label_spans(text, tokens, labels)
    for start, end in ner_spans:
        spans += _refine_ner(text, tokens, start, end)
    spans = _merge((s for s in spans if not _rejected(text, *s)), text)
    return _merge(spans + _transliterations(text, runs, spans), text)
