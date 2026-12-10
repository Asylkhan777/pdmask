from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence

from .categories import (
    ALL_CATEGORIES,
    CARD_NUMBER,
    EMAIL,
    ENTITY_CATEGORY,
    ENTITY_TAG,
    FIO,
    ID_CARD,
    IIN_NUMBER,
    PASSPORT,
    PERSON,
    PHONE,
    POSTAL_ADDRESS,
    Finding,
)
from .recognizers import ADDRESS_MARKER_RE

STARS = "stars"
TAG = "tag"
PARTIAL = "partial"
MODES = (STARS, TAG, PARTIAL)

Replace = Callable[[str, str], str]

_NOT_SPACE = re.compile(r"\S")
_ALNUM = re.compile(r"[^\W_]")
_WORD = re.compile(r"[^\W\d_]+")
_TAGS = re.compile("|".join(re.escape(tag) for tag in sorted(set(ENTITY_TAG.values()))))

def parse_mode(value: str) -> str:
    mode = (value or STARS).strip().lower()
    if mode not in MODES:
        raise ValueError(f"Неизвестный режим замены: {value}. Допустимые: {', '.join(MODES)}")
    return mode

def replacement(original: str, entity: str, mode: str) -> str:
    if mode == TAG:
        return ENTITY_TAG[entity]
    if mode == PARTIAL:
        return _partial(original, entity)
    return _NOT_SPACE.sub("*", original)

def _partial(original: str, entity: str) -> str:
    if entity in (IIN_NUMBER, CARD_NUMBER):
        return _keep_digits(original, first=0, last=4)
    if entity == PHONE:
        digits = sum(c.isdigit() for c in original)
        return _keep_digits(original, first=2 if digits >= 11 else 1, last=2)
    if entity in (ID_CARD, PASSPORT):
        return _keep_digits(_ALNUM.sub(lambda m: m.group() if m.group().isdigit() else "*", original), 0, 2)
    if entity == EMAIL:
        local, _, domain = original.partition("@")
        return (local[:1] + "***@" + domain) if domain else _NOT_SPACE.sub("*", original)
    if entity == PERSON:
        return _WORD.sub(lambda m: m.group()[0] + "*" * (len(m.group()) - 1), original)
    if entity == POSTAL_ADDRESS:
        return _star_outside(original, [m.span() for m in ADDRESS_MARKER_RE.finditer(original)])
    return _NOT_SPACE.sub("*", original)

def _keep_digits(text: str, first: int, last: int) -> str:
    total = sum(c.isdigit() for c in text)
    out, seen = [], 0
    for c in text:
        if c.isdigit():
            out.append(c if seen < first or seen >= total - last else "*")
            seen += 1
        else:
            out.append(c)
    return "".join(out)

def _star_outside(text: str, keep: list[tuple[int, int]]) -> str:
    return "".join(
        c if any(s <= i < e for s, e in keep) or not _ALNUM.match(c) else "*"
        for i, c in enumerate(text)
    )

def is_masked(value: str) -> bool:
    return not _ALNUM.search(_TAGS.sub("", value))

def mask_text(text: str, findings: Iterable[Finding], replace: Replace) -> str:
    for f in sorted(findings, key=lambda x: x.start, reverse=True):
        text = text[:f.start] + replace(text[f.start:f.end], f.entity) + text[f.end:]
    return text

def mask_segments(segments: Sequence[tuple[str, bool]], findings: Iterable[Finding], replace: Replace) -> list[str]:
    bounds, position = [], 0
    for text, _ in segments:
        bounds.append((position, position + len(text)))
        position += len(text)
    full = "".join(text for text, _ in segments)
    edits: dict[int, list[tuple[int, int, str]]] = {}
    for f in findings:
        new = replace(full[f.start:f.end], f.entity)
        parts = [
            (i, max(f.start, start), min(f.end, end))
            for i, (start, end) in enumerate(bounds)
            if segments[i][1] and start < f.end and end > f.start
        ]
        if not parts:
            continue
        same_length = len(new) == f.end - f.start
        for n, (i, lo, hi) in enumerate(parts):
            if same_length:
                piece = new[lo - f.start:hi - f.start]
            else:
                piece = new if n == 0 else ""
            edits.setdefault(i, []).append((lo - bounds[i][0], hi - bounds[i][0], piece))
    result = []
    for i, (text, _) in enumerate(segments):
        for lo, hi, piece in sorted(edits.get(i, []), reverse=True):
            text = text[:lo] + piece + text[hi:]
        result.append(text)
    return result

class Masker:
    def __init__(self, detector, categories: Iterable[str] = ALL_CATEGORIES, mode: str = STARS):
        self.detector = detector
        self.categories = frozenset(categories)
        self.mode = parse_mode(mode)

    def find(self, text: str) -> list[Finding]:
        return self.detector.find(text, self.categories)

    def find_many(self, texts: Sequence[str]) -> list[list[Finding]]:
        return self.detector.find_many(texts, self.categories)

    def replace(self, original: str, entity: str) -> str:
        return replacement(original, entity, self.mode)

    def mask(self, text: str) -> tuple[str, list[Finding]]:
        findings = self.find(text)
        return mask_text(text, findings, self.replace), findings

    def mask_segments(self, segments: Sequence[tuple[str, bool]], findings: Iterable[Finding]) -> list[str]:
        return mask_segments(segments, findings, self.replace)

class MaskSession:
    def __init__(self, masker: Masker):
        self.masker = masker
        self.counts: Counter[str] = Counter()

    def count(self, findings: Iterable[Finding]) -> None:
        self.counts.update(f.category for f in findings)

    def _wanted(self, value: str, entity: str) -> bool:
        return bool(value.strip()) and ENTITY_CATEGORY[entity] in self.masker.categories and not is_masked(value)

    def whole(self, value: str, entity: str) -> str:
        if not self._wanted(value, entity):
            return value
        new = self.masker.replace(value, entity)
        if new != value:
            self.counts[ENTITY_CATEGORY[entity]] += 1
        return new

    def whole_segments(self, segments: Sequence[tuple[str, bool]], entity: str) -> list[str]:
        text = "".join(t for t, _ in segments)
        if not self._wanted(text, entity):
            return [t for t, _ in segments]
        result = mask_segments(segments, [Finding(0, len(text), entity)], self.masker.replace)
        if "".join(result) != text:
            self.counts[ENTITY_CATEGORY[entity]] += 1
        return result

    def texts(self, values: Sequence[str]) -> list[str]:
        result = []
        for value, findings in zip(values, self.masker.find_many(values)):
            self.count(findings)
            result.append(mask_text(value, findings, self.masker.replace) if findings else value)
        return result

    def text(self, value: str) -> str:
        return self.texts([value])[0]

    def person(self, value: str) -> str:
        if FIO in self.masker.categories:
            return self.whole(value, PERSON)
        return self.text(value)

    def segment_groups(self, groups: Sequence[Sequence[tuple[str, bool]]]) -> list[list[str] | None]:
        texts = ["".join(text for text, _ in group) for group in groups]
        result: list[list[str] | None] = []
        for group, findings in zip(groups, self.masker.find_many(texts)):
            if findings:
                self.count(findings)
                result.append(mask_segments(group, findings, self.masker.replace))
            else:
                result.append(None)
        return result
