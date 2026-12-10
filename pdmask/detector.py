from __future__ import annotations

import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

from .categories import ALL_CATEGORIES, FIO, Finding, merge_findings
from .latin import has_cyrillic, latin_stretches
from .recognizers import find_all

DEFAULT_MODEL = "ru_core_news_md"
LATIN_MODEL = "en_core_web_sm"
NER_LABELS = ("PER", "PERSON")

_UNUSED_PIPES = ["tok2vec", "tagger", "morphologizer", "parser", "attribute_ruler", "lemmatizer", "senter"]
_CHUNK_SIZE = 100_000
_BATCH_SIZE = 128
_CACHE_LIMIT = 50_000

class ModelNotFoundError(RuntimeError):
    pass

def bundled_model(name: str) -> Path | None:
    if not getattr(sys, "frozen", False):
        return None
    path = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "models" / name
    return path if path.is_dir() else None

def load_spacy_model(name: str = DEFAULT_MODEL):
    import spacy

    bundled = bundled_model(name)
    if bundled is not None:
        return spacy.load(bundled, exclude=_UNUSED_PIPES)
    if not (spacy.util.is_package(name) or Path(name).exists()):
        raise ModelNotFoundError(
            f"Модель spaCy «{name}» не установлена. Установите её командой:\n"
            f"    python -m spacy download {name}"
        )
    return spacy.load(name, exclude=_UNUSED_PIPES)

class Detector:
    def __init__(self, model: str = DEFAULT_MODEL, latin_model: str = LATIN_MODEL):
        self._nlp = load_spacy_model(model)
        self._latin_nlp = load_spacy_model(latin_model)
        self._cache: dict[tuple[str, frozenset[str]], list[Finding]] = {}

    def find(self, text: str, categories: Iterable[str] = ALL_CATEGORIES) -> list[Finding]:
        return self.find_many([text], categories)[0]

    def find_many(
        self, texts: Sequence[str], categories: Iterable[str] = ALL_CATEGORIES
    ) -> list[list[Finding]]:
        categories = frozenset(categories) & ALL_CATEGORIES
        results: dict[str, list[Finding]] = {}
        todo: list[str] = []
        for text in texts:
            if not text or text.isspace() or text in results or not categories:
                results.setdefault(text, [])
                continue
            cached = self._cache.get((text, categories))
            if cached is not None:
                results[text] = cached
            else:
                results[text] = []
                todo.append(text)

        pieces = [(text, offset, chunk) for text in todo for offset, chunk in _chunks(text)]
        with_ner = [FIO in categories and _has_upper(chunk) for _, _, chunk in pieces]
        with_ru = [ner and has_cyrillic(chunk) for (_, _, chunk), ner in zip(pieces, with_ner)]
        stretches = [latin_stretches(chunk) if ner else [] for (_, _, chunk), ner in zip(pieces, with_ner)]
        docs = iter(self._nlp.pipe(
            (chunk for (_, _, chunk), ru in zip(pieces, with_ru) if ru), batch_size=_BATCH_SIZE
        ))
        latin_docs = iter(self._latin_nlp.pipe(
            (stretch for found in stretches for _, stretch in found), batch_size=_BATCH_SIZE
        ))
        for (text, offset, chunk), ru, found in zip(pieces, with_ru, stretches):
            names = [(s, e) for s, e in _persons(next(docs)) if has_cyrillic(chunk[s:e])] if ru else []
            for start, _ in found:
                names += _persons(next(latin_docs), start)
            results[text] += [
                Finding(start + offset, end + offset, entity) for start, end, entity in find_all(chunk, categories, names)
            ]

        for text in todo:
            results[text] = merge_findings(results[text])
            if len(self._cache) >= _CACHE_LIMIT:
                self._cache.clear()
            self._cache[(text, categories)] = results[text]
        return [list(results[text]) for text in texts]

def _persons(doc, offset: int = 0) -> list[tuple[int, int]]:
    return [(offset + e.start_char, offset + e.end_char) for e in doc.ents if e.label_ in NER_LABELS]

def _has_upper(text: str) -> bool:
    return any(c.isupper() for c in text)

def _chunks(text: str) -> list[tuple[int, str]]:
    if len(text) <= _CHUNK_SIZE:
        return [(0, text)]
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + _CHUNK_SIZE, len(text))
        if end < len(text):
            cut = text.rfind("\n", start, end)
            if cut > start:
                end = cut + 1
        chunks.append((start, text[start:end]))
        start = end
    return chunks