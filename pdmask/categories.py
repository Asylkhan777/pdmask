from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

FIO = "fio"
IIN = "iin"
CONTACTS = "contacts"
ADDRESS = "address"
ID_DOC = "id_doc"
CARDS = "cards"
ALL_CATEGORIES: frozenset[str] = frozenset({FIO, IIN, CONTACTS, ADDRESS, ID_DOC, CARDS})

CATEGORY_TITLES = {
    FIO: "ФИО",
    IIN: "ИИН",
    CONTACTS: "контакты",
    ADDRESS: "адреса",
    ID_DOC: "документы",
    CARDS: "карты",
}
CATEGORY_ORDER = (FIO, IIN, CONTACTS, ADDRESS, ID_DOC, CARDS)

PERSON = "KZ_PERSON"
IIN_NUMBER = "KZ_IIN"
PHONE = "KZ_PHONE"
EMAIL = "EMAIL_ADDRESS"
POSTAL_ADDRESS = "KZ_ADDRESS"
ID_CARD = "KZ_ID_CARD"
PASSPORT = "KZ_PASSPORT"
DOC_ISSUE = "KZ_DOC_ISSUE"
CARD_NUMBER = "CARD_NUMBER"

ENTITY_CATEGORY = {
    PERSON: FIO,
    IIN_NUMBER: IIN,
    PHONE: CONTACTS,
    EMAIL: CONTACTS,
    POSTAL_ADDRESS: ADDRESS,
    ID_CARD: ID_DOC,
    PASSPORT: ID_DOC,
    DOC_ISSUE: ID_DOC,
    CARD_NUMBER: CARDS,
}

ENTITY_TAG = {
    PERSON: "[ФИО]",
    IIN_NUMBER: "[ИИН]",
    PHONE: "[ТЕЛЕФОН]",
    EMAIL: "[EMAIL]",
    POSTAL_ADDRESS: "[АДРЕС]",
    ID_CARD: "[ДОКУМЕНТ]",
    PASSPORT: "[ДОКУМЕНТ]",
    DOC_ISSUE: "[ДОКУМЕНТ]",
    CARD_NUMBER: "[КАРТА]",
}

def parse_categories(value: str | Iterable[str] | None) -> frozenset[str]:
    if value is None:
        return ALL_CATEGORIES
    items = value.split(",") if isinstance(value, str) else list(value)
    result = {item.strip().lower() for item in items if item.strip()}
    if not result or result == {"all"}:
        return ALL_CATEGORIES
    unknown = result - ALL_CATEGORIES
    if unknown:
        known = ", ".join(sorted(ALL_CATEGORIES))
        raise ValueError(f"Неизвестные категории: {', '.join(sorted(unknown))}. Допустимые: {known}")
    return frozenset(result)

@dataclass(frozen=True, order=True)
class Finding:
    start: int
    end: int
    entity: str

    @property
    def category(self) -> str:
        return ENTITY_CATEGORY[self.entity]

def merge_findings(findings: Iterable[Finding]) -> list[Finding]:
    merged: list[tuple[Finding, int]] = []
    for f in sorted(findings, key=lambda x: (x.start, -(x.end - x.start))):
        if merged and f.start < merged[-1][0].end:
            last, longest = merged[-1]
            entity = last.entity if longest >= f.end - f.start else f.entity
            merged[-1] = (Finding(last.start, max(last.end, f.end), entity), max(longest, f.end - f.start))
        else:
            merged.append((f, f.end - f.start))
    return [f for f, _ in merged]

def format_counts(counts: Mapping[str, int]) -> str:
    parts = [f"{CATEGORY_TITLES[c]}: {counts[c]}" for c in CATEGORY_ORDER if counts.get(c)]
    return ", ".join(parts) if parts else "ПД не найдены"
