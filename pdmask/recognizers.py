from __future__ import annotations

import re
from collections.abc import Callable, Iterable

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
    PASSPORT,
    PERSON,
    PHONE,
    POSTAL_ADDRESS,
)
from .fio import find_fio
from .iin import is_valid_iin
from .lexicon import LOWER, UPPER

Match = tuple[int, int, str]

_L = f"{UPPER}{LOWER}"
_SP = r"[ \t ]"

_IIN_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
_IIN_SPACED_RE = re.compile(r"(?<!\d)\d(?:[ \-]?\d){11}(?!\d)")
_IIN_LABEL_RE = re.compile(r"(?:ИИН|ЖСН|IIN)\W{0,5}$", re.IGNORECASE)

def find_iins(text: str) -> list[Match]:
    found = [(m.start(), m.end(), IIN_NUMBER) for m in _IIN_RE.finditer(text) if is_valid_iin(m.group())]
    for m in _IIN_SPACED_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if digits != m.group() and is_valid_iin(digits) and _IIN_LABEL_RE.search(text, max(0, m.start() - 12), m.start()):
            found.append((m.start(), m.end(), IIN_NUMBER))
    return found

_PHONE_SEP = r"[ \t \-.()]{0,3}"
_PHONE_RE = re.compile(rf"(?<![\w+])(?:\+{_SP}?7|8)(?:{_PHONE_SEP}\d){{10}}(?!\d)")
_PHONE_BARE_RE = re.compile(rf"(?<![\w+])\(?7\d{{2}}\)?(?:{_PHONE_SEP}\d){{7}}(?!\d)")
_PHONE_CONTEXT_RE = re.compile(
    r"тел|моб|сот\.|сотов|ұялы|байланыс|контакт|phone|whatsapp|факс", re.IGNORECASE
)

def find_phones(text: str) -> list[Match]:
    found = []
    for m in _PHONE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if digits[1] == "7":
            found.append((m.start(), m.end(), PHONE))
    for m in _PHONE_BARE_RE.finditer(text):
        before = text[max(0, m.start() - 25):m.start()]
        if _PHONE_CONTEXT_RE.search(before):
            found.append((m.start(), m.end(), PHONE))
    return found

_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?![\w-])")

def find_emails(text: str) -> list[Match]:
    return [(m.start(), m.end(), EMAIL) for m in _EMAIL_RE.finditer(text)]

_WORD = (
    rf"(?:[{UPPER}][{LOWER}]+|[{UPPER}]{{2,}})"
    rf"(?:-(?:[{UPPER}]?[{LOWER}]+|[{UPPER}]{{2,}}|\d+))*"
)
_HOUSE = (
    rf"№?{_SP}?\d{{1,4}}(?:{_SP}?[/\-]{_SP}?\d{{1,4}})*"
    rf"(?:[{_L}a-zA-Z](?![{_L}a-zA-Z\d]))?"
)
_NAME_HEAD = rf"(?:(?:[{UPPER}]\.{_SP}?){{1,2}}{_WORD}|{_WORD}|\d{{1,3}}{_SP}+(?:лет{_SP}+)?{_WORD})"
_NAME_PART = rf"(?:{_NAME_HEAD}|{_HOUSE})"
_NAME_TAIL = rf"(?:{_NAME_PART}|би|батыр|хан|ата|ана|апа|ақын|лет)"
_STREET_NAME = rf"(?:(?:им\.|имени){_SP}+)?{_NAME_HEAD}(?:{_SP}+{_NAME_TAIL}){{0,3}}"
_DISTRICT = r"мкр\.?|мкрн\.?|мкр-н\.?|микрорайон|кв-л\.?|квартал"
_HOUSE_AFTER_COMMA = rf"(?:{_SP}*,{_SP}*{_HOUSE}(?![\d{_L}]))?"

_STREET_BEFORE = (
    r"ул\.?|улица|пр\.|пр-т\.?|просп\.|проспект|пер\.|переулок|б-р\.?|бул\.|бульвар|наб\."
    r"|набережная|шоссе|пл\.|площадь|проезд|пр-д\.?|туп\.|тупик|тракт|трасса|мкр\.?|мкрн\.?"
    r"|мкр-н\.?|микрорайон|ж\.\s?м\.|ж/м|жилой\s+массив|кв-л\.?|квартал|массив|көш\.|даң\."
)
_STREET_AFTER = (
    r"көшесі|көш\.|даңғылы|даң\.|шағын\s?ауданы|ш\.\s?а\.|ш/а|тұйығы|бульвары|алаңы|жолы"
    r"|мөлтек\s?ауданы|ықшам\s?ауданы|м/а"
)
_CITY_BEFORE = r"г\.|гор\.|[Гг]ород|с\.|[Сс]ело|пос\.|п\.|пгт\.?|[Пп]ос[её]лок|[Аа]ул|[Аа]уыл"
_CITY_AFTER = r"қ\.|қаласы|ауылы|кенті|селосы"
_REGION_BEFORE = r"обл\.|[Оо]бласть|р-н\.?|[Рр]айон"
_REGION_AFTER = r"обл\.?|област[ьи]|облысы|р-н\.?|р-на|района?|ауданы|ауд\."
_HOUSE_BEFORE = r"д\.|[Дд]ом|[Үү]й|[Кк]в\.|[Кк]вартира|[Пп]әтер"
_HOUSE_AFTER = r"үй|үйі|пәтер|пәтері"
_EXTRA_BEFORE = (
    r"корп\.|[Кк]орпус|к\.|стр\.|[Сс]троение|оф\.|[Оо]фис|пом\.|[Пп]омещение|[Бб]лок|под\."
    r"|[Пп]одъезд|эт\.|[Ээ]таж|ком\.|[Кк]омната|лит\.|[Лл]итер"
)

_STREET, _HOUSE_LVL, _EXTRA, _CITY, _REGION, _INDEX = "street", "house", "extra", "city", "region", "index"
_STREET_NO_NUMBER = "street-no-number"

_ADDRESS_PARTS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), level)
    for pattern, level in (
        (rf"(?<![{_L}])(?i:{_STREET_BEFORE}){_SP}*{_STREET_NAME}{_HOUSE_AFTER_COMMA}", _STREET),
        (rf"(?<![{_L}\d]){_NAME_PART}(?:{_SP}+{_NAME_TAIL})?{_SP}*(?i:{_STREET_AFTER})(?![{_L}])"
         rf"{_HOUSE_AFTER_COMMA}", _STREET),
        (rf"(?<![{_L}])(?i:{_DISTRICT}){_SP}*{_HOUSE}{_HOUSE_AFTER_COMMA}", _STREET),
        (rf"(?<![{_L}\d])\d{{1,3}}(?:-?й)?{_SP}*(?i:мкр\.?|мкрн\.?|микрорайон)(?![{_L}])", _STREET),
        (rf"(?<![{_L}])(?:{_HOUSE_BEFORE}){_SP}*{_HOUSE}", _HOUSE_LVL),
        (rf"(?<![{_L}\d]){_HOUSE}{_SP}*-?{_SP}*(?:{_HOUSE_AFTER})(?![{_L}])", _HOUSE_LVL),
        (rf"(?<![{_L}])(?:{_EXTRA_BEFORE}){_SP}*{_HOUSE}", _EXTRA),
        (rf"(?<![{_L}\d]){_HOUSE}{_SP}*-?{_SP}*(?:этаж|қабат)(?![{_L}])", _EXTRA),
        (rf"(?<![{_L}])(?:{_CITY_BEFORE}){_SP}*{_WORD}", _CITY),
        (rf"(?<![{_L}]){_WORD}{_SP}*(?:{_CITY_AFTER})(?![{_L}])", _CITY),
        (rf"(?<![{_L}])(?:{_REGION_BEFORE}){_SP}+{_WORD}", _REGION),
        (rf"(?<![{_L}]){_WORD}(?:{_SP}+{_WORD})?{_SP}+(?:{_REGION_AFTER})(?![{_L}])", _REGION),
        (r"(?<![\w])(?:\d{6}|[A-Z]\d\d[A-Z]\d[A-Z])(?![\w])", _INDEX),
    )
)
_ADDRESS_GAP_RE = re.compile(rf"{_SP}*[,;]?{_SP}*(?:\r?\n{_SP}*)?")

ADDRESS_MARKER_RE = re.compile(
    rf"(?<![{_L}])(?:(?i:{_STREET_BEFORE}|{_STREET_AFTER})|{_CITY_BEFORE}|{_CITY_AFTER}"
    rf"|{_REGION_BEFORE}|{_REGION_AFTER}|{_HOUSE_BEFORE}|{_HOUSE_AFTER}|{_EXTRA_BEFORE}"
    rf"|им\.|имени)(?![{_L}])"
)

def find_addresses(text: str) -> list[Match]:
    parts = sorted(
        (m.start(), m.end(), _STREET_NO_NUMBER if level == _STREET and not re.search(r"\d", m.group()) else level)
        for pattern, level in _ADDRESS_PARTS
        for m in pattern.finditer(text)
    )
    groups: list[list] = []
    for start, end, level in parts:
        if groups and start < groups[-1][1]:
            groups[-1][1] = max(groups[-1][1], end)
            groups[-1][2].add(level)
        else:
            groups.append([start, end, {level}])
    chains: list[list] = []
    for start, end, levels in groups:
        if chains and _ADDRESS_GAP_RE.fullmatch(text, chains[-1][1], start):
            chains[-1][1] = end
            chains[-1][2] |= levels
            chains[-1][3] += 1
        else:
            chains.append([start, end, set(levels), 1])
    return [
        (start, end, POSTAL_ADDRESS)
        for start, end, levels, count in chains
        if _STREET in levels or (count >= 2 and levels & {_STREET_NO_NUMBER, _HOUSE_LVL})
    ]

_ID_CONTEXT_RE = re.compile(
    r"удостоверени|удост\.|уд\.?\s?личн|уд\.\s?л\.|мвд\s*(?:рк|республики)|мю\s*(?:рк|республики)"
    r"|министерств\w*\s+(?:внутренних\s+дел|юстиции)|жеке\s+куәлі|жеке\s+басын\s+куәландыр"
    r"|ішкі\s+істер\s+министрлігі|әділет\s+министрлігі|қр\s*іім|қр\s*әм",
    re.IGNORECASE,
)
_ID_CARD_RE = re.compile(r"(?<![\w])\d{9}(?!\d)")
_PASSPORT_RE = re.compile(rf"(?<![\w])[NН]{_SP}?\d{{8}}(?!\d)")
_FOREIGN_LABEL = (
    r"(?:№|номер)\s*паспорта|паспорт(?:\s+иностранного\s+гражданина)?|passport(?:\s+(?:no|number))?"
    r"|document\s+no|вид\s+на\s+жительство|внж"
)
_FOREIGN_PASSPORT_RE = re.compile(
    rf"(?<![\w])(?:{_FOREIGN_LABEL})(?![\w])[ \t\u00a0:№.\-]+"
    r"(?P<number>[A-Z0-9]+(?:[ \-](?=\d)[A-Z0-9]+)*)(?![\w])",
    re.IGNORECASE,
)
_FOREIGN_SEPARATORS_RE = re.compile(r"[ \-]")

_MONTHS = (
    "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
    "|қаңтар|ақпан|наурыз|сәуір|мамыр|маусым|шілде|тамыз|қыркүйек|қазан|қараша|желтоқсан"
)
_DATE_RE = re.compile(
    rf"(?<!\d)(?:\d{{1,2}}[./]\d{{1,2}}[./](?:\d{{4}}|\d{{2}})|\d{{4}}-\d{{2}}-\d{{2}}"
    rf"|\d{{1,2}}{_SP}+(?i:{_MONTHS}){_SP}+\d{{4}})"
    rf"(?:{_SP}?(?:г\.|года|ж\.|жылы))?(?!\d)"
)
_AUTHORITY_RE = re.compile(
    r"(?<![\w])(?:"
    r"(?:МВД|МЮ)(?:\s+(?:РК|Республики\s+Казахстан))?"
    r"|Министерств[оа]\s+(?:внутренних\s+дел|юстиции)(?:\s+(?:РК|Республики\s+Казахстан))?"
    r"|ҚР\s+(?:ІІМ|ӘМ|Ішкі\s+істер\s+министрлігі|Әділет\s+министрлігі)|ІІМ"
    r"|ЦОН(?:\s+(?:г\.\s?)?[А-ЯЁӘҒҚҢӨҰҮҺІ][а-яёәғқңөұүһі]+)?"
    r")(?![\w])"
)

_SENTENCE_END_RE = re.compile(rf"(?:\d|[{_L}]{{3}})(?P<stop>[.!?;]){_SP}+[{UPPER}\d]")

def _line_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    return line_start, len(text) if line_end < 0 else line_end

def _has_id_context(text: str, start: int, end: int) -> bool:
    line_start, line_end = _line_bounds(text, start, end)
    before = text[max(line_start, start - 50):start]
    for m in _ID_CONTEXT_RE.finditer(before):
        if not _SENTENCE_END_RE.search(before, m.end()):
            return True
    after = text[end:min(line_end, end + 30)]
    m = _ID_CONTEXT_RE.search(after)
    return bool(m) and not _SENTENCE_END_RE.search(after, 0, m.start())

def _is_foreign_number(number: str) -> bool:
    compact = _FOREIGN_SEPARATORS_RE.sub("", number)
    return 6 <= len(compact) <= 12 and sum(c.isdigit() for c in compact) >= 4

def find_foreign_passports(text: str) -> list[Match]:
    return [
        (m.start("number"), m.end("number"), PASSPORT)
        for m in _FOREIGN_PASSPORT_RE.finditer(text)
        if _is_foreign_number(m.group("number"))
    ]

def find_id_docs(text: str) -> list[Match]:
    numbers: list[Match] = [
        (m.start(), m.end(), ID_CARD) for m in _ID_CARD_RE.finditer(text) if _has_id_context(text, m.start(), m.end())
    ]
    numbers += [(m.start(), m.end(), PASSPORT) for m in _PASSPORT_RE.finditer(text)]
    numbers += find_foreign_passports(text)

    found = list(numbers)
    for start, end, _ in numbers:
        line_start, line_end = _line_bounds(text, start, end)
        window_start, window_end = max(line_start, start - 60), min(line_end, end + 120)
        for m in _SENTENCE_END_RE.finditer(text, window_start, start):
            window_start = m.end() - 1
        m = _SENTENCE_END_RE.search(text, end, window_end)
        if m:
            window_end = m.start("stop")
        for pattern in (_DATE_RE, _AUTHORITY_RE):
            for m in pattern.finditer(text, window_start, window_end):
                found.append((m.start(), m.end(), DOC_ISSUE))
    return found

_CARD_RE = re.compile(r"(?<!\d)(?<!\d[ -])\d{4}([ -]?)\d{4}\1\d{4}\1\d{4}(?!\d)(?![ -]\d)")

def luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char) * (2 if index % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0

def find_cards(text: str) -> list[Match]:
    return [
        (m.start(), m.end(), CARD_NUMBER) for m in _CARD_RE.finditer(text) if luhn_valid(re.sub(r"\D", "", m.group()))
    ]

FINDERS: tuple[tuple[str, Callable[[str], list[Match]]], ...] = (
    (IIN, find_iins),
    (CONTACTS, find_phones),
    (CONTACTS, find_emails),
    (ADDRESS, find_addresses),
    (ID_DOC, find_id_docs),
    (CARDS, find_cards),
)

def find_all(text: str, categories: Iterable[str], names: Iterable[tuple[int, int]] = ()) -> list[Match]:
    categories = set(categories)
    found = [(start, end, PERSON) for start, end in find_fio(text, list(names))] if FIO in categories else []
    for category, finder in FINDERS:
        if category in categories:
            found += finder(text)
    return found
