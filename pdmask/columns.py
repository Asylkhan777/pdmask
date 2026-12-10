from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, datetime, time
from itertools import islice

from .categories import (
    ADDRESS,
    CARD_NUMBER,
    CARDS,
    CONTACTS,
    DOC_ISSUE,
    EMAIL,
    FIO,
    ID_CARD,
    ID_DOC,
    IIN,
    IIN_NUMBER,
    PERSON,
    PHONE,
    POSTAL_ADDRESS,
)
from .iin import iin_from_number
from .lexicon import header_category, is_id_doc_extra_header

HEADER_SCAN_ROWS = 20

CATEGORY_ENTITY = {
    FIO: PERSON,
    IIN: IIN_NUMBER,
    CONTACTS: PHONE,
    ADDRESS: POSTAL_ADDRESS,
    ID_DOC: ID_CARD,
    CARDS: CARD_NUMBER,
}

def cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y") if value.time() == time() else value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)

def is_label(text: str) -> bool:
    return bool(text) and (header_category(text) is not None or is_id_doc_extra_header(text))

def _texts(row: Sequence[object]) -> list[str]:
    return [cell_text(value).strip() for value in row]

def _key_value(texts: Sequence[str]) -> tuple[int, int] | None:
    filled = [(col, text) for col, text in enumerate(texts) if text]
    if not 2 <= len(filled) <= 3:
        return None
    (label_col, label), (value_col, value) = filled[0], filled[1]
    if not is_label(label) or is_label(value):
        return None
    return label_col, value_col

def find_header_columns(
    rows: Iterable[Sequence[object]], categories: Iterable[str], single_column: bool = False
) -> tuple[int, dict[int, str]]:
    categories = set(categories)
    head = [_texts(row) for row in islice(rows, HEADER_SCAN_ROWS + 1)]
    pairs = [_key_value(texts) for texts in head]
    for index, texts in enumerate(head[:HEADER_SCAN_ROWS]):
        columns = {}
        for col, text in enumerate(texts):
            category = header_category(text) if text else None
            if category in categories:
                columns[col] = CATEGORY_ENTITY[category]
        if ID_CARD in columns.values():
            for col, text in enumerate(texts):
                if col not in columns and text and is_id_doc_extra_header(text):
                    columns[col] = DOC_ISSUE
        filled = sum(1 for text in texts if text)
        if not columns or (filled < 2 and not single_column):
            continue
        below = head[index + 1] if index + 1 < len(head) else []
        labels_below = sum(1 for col in columns if col < len(below) and is_label(below[col]))
        if labels_below * 2 > len(columns):
            continue
        neighbours = [pairs[i] for i in (index - 1, index + 1) if 0 <= i < len(pairs)]
        if pairs[index] is not None and any(n is not None and n[0] == pairs[index][0] for n in neighbours):
            continue
        return index, columns
    return -1, {}

def find_label_cells(
    rows: Iterable[Sequence[object]], categories: Iterable[str], skip_row: int = -1
) -> dict[tuple[int, int], str]:
    categories = set(categories)
    found: dict[tuple[int, int], tuple[int, str]] = {}
    for index, row in enumerate(rows):
        texts = _texts(row)
        pair = None if index == skip_row else _key_value(texts)
        if pair is None:
            continue
        label_col, value_col = pair
        category = header_category(texts[label_col])
        if category in categories:
            entity = CATEGORY_ENTITY[category]
        elif ID_DOC in categories and is_id_doc_extra_header(texts[label_col]):
            entity = DOC_ISSUE
        else:
            continue
        found[(index, value_col)] = (label_col, entity)
    per_column = Counter(label_col for label_col, _ in found.values())
    return {cell: entity for cell, (label_col, entity) in found.items() if per_column[label_col] >= 2}

def column_value(value: object, entity: str) -> tuple[str, str]:
    text = cell_text(value)
    if entity == IIN_NUMBER and not isinstance(value, str):
        text = iin_from_number(value) or text
    if entity == PHONE and "@" in text:
        entity = EMAIL
    return text, entity
