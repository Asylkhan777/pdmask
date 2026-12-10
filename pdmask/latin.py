from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from .lexicon import (
    CAPITALIZED,
    COMMON,
    FIRST_NAME,
    FIRST_NAMES,
    GEO_WORDS,
    ORG_WORDS,
    OTHER,
    PARTICLE,
    PATRONYMIC,
    ROLE_WORDS,
    STOP,
    SURNAME,
)

_EXTRA = [chr(code) for code in range(0xC0, 0x250) if chr(code).isalpha()]
LATIN_UPPER = "A-Z" + "".join(c for c in _EXTRA if c.isupper())
LATIN_LOWER = "a-z" + "".join(c for c in _EXTRA if c.islower())

_CYRILLIC = "А-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі"
_CYRILLIC_RE = re.compile(f"[{_CYRILLIC}]")
_STRETCH_RE = re.compile(f"[^{_CYRILLIC}]+")
_LETTERS_RE = re.compile(r"[^\W\d_]+(?:[-‐][^\W\d_]+)*")

HONORIFICS = r"Mrs?|Ms|Miss|Dr|Prof|MRS?|MISS|DR|PROF"
LATIN_LABELS = r"Full\s+name|Sur\s?name|(?:Last|First|Family|Middle)\s+name|Given\s+names?(?:\s*\(s\))?|Name"
_QUALIFIER_RE = re.compile(
    r"(?i:company|product|file|user|project|bank|brand|domain|display|business|organi[sz]ation|host|server"
    r"|account|device|model|item|field|event|course|app|document|folder|team|group|school|university"
    r"|street|city|country)[ \t]+$"
)

ENGLISH_NAMES = """
John James Michael David Robert William Richard Thomas Charles Joseph Christopher Daniel Matthew Anthony
Andrew Joshua Kevin Brian George Edward Steven Stephen Paul Kenneth Timothy Jason Jeffrey Ryan Jacob Gary
Nicholas Eric Jonathan Larry Justin Scott Brandon Benjamin Samuel Gregory Alexander Patrick Dennis Peter
Henry Douglas Nathan Zachary Kyle Ethan Jeremy Aaron Adam Harold Carl Arthur Gerald Lawrence Albert Louis
Philip Oliver Harry Jack Lucas Liam Noah Owen Isaac Simon Martin Michel Pierre Jean Hans Klaus Stefan
Marco Luca Giovanni Antonio Carlos Juan Jose Luis Miguel Pedro Diego Javier Mohammed Muhammad Ahmed Ali
Omar Hassan Hussein Mustafa Mehmet Kenji Hiroshi Wei
Mary Patricia Jennifer Linda Elizabeth Barbara Susan Jessica Sarah Karen Nancy Lisa Margaret Betty Sandra
Ashley Dorothy Kimberly Emily Donna Michelle Carol Amanda Melissa Deborah Stephanie Rebecca Laura Sharon
Cynthia Kathleen Amy Shirley Angela Helen Anna Brenda Pamela Nicole Samantha Katherine Emma Christine
Rachel Catherine Carolyn Janet Maria Heather Diane Julie Joyce Evelyn Joan Kelly Christina Lauren Judith
Olivia Martha Cheryl Megan Andrea Ann Alice Jane Julia Sophia Sophie Isabella Mia Charlotte Amelia Abigail
Chloe Lucy Hannah Natalie Zoe Leah Eleanor Claire Monica Fatima Aisha
""".split()

_STOP_WORDS = """
Qazaqstan Russia China USA America Europe Asia Germany France Turkey Italy Spain Britain England Korea
Japan India Moscow London Paris Berlin Geneva Vienna Dubai Istanbul Ankara Tashkent Bishkek Beijing
Shanghai Seoul Tokyo Washington
Bank Hub Office Drive Group Holding Holdings Company Corporation Corp Inc Ltd Plc GmbH University Institute
College School Academy Center Centre Foundation Fund Agency Ministry Department Committee Council Embassy
Service Services System Systems Technologies Technology Solutions Partners Capital Invest Investments
Finance Financial Insurance Telecom Airlines Airways Air Hotel Hospital Clinic Mall Plaza Tower Park
Street Avenue Road Boulevard Square District Region Oblast City Republic International Global National
Consulting Logistics Trade Trading Energy Oil Gas Mining Media Studio Labs Cloud Docs Sheets Teams
Outlook Windows Word Excel PowerPoint Store Market Exchange
Google Microsoft Apple Amazon Meta Facebook Instagram WhatsApp Telegram YouTube LinkedIn Twitter Zoom
Yandex Kaspi Halyk Kcell Beeline Tele Altel Kazakhtelecom Samruk Kazyna KazMunayGas Kazatomprom Jusan
Freedom Forte Bereke Sber Kolesa Krisha Glovo Wolt Uber Visa Mastercard Samsung Huawei Xiaomi Toyota
Hyundai Chevrolet Oracle Intel Nvidia Adobe Slack Notion Jira GitHub
Dear Sir Madam Director Manager Chairman Chairwoman President Minister Head Chief Officer Engineer
Professor Doctor Lawyer Accountant Assistant Secretary Deputy Vice Senior Junior Lead Specialist Employee
Applicant Client Customer User Admin Administrator Saint
""".split()

_COMMON_WORDS = frozenset("""
january february march april may june july august september october november december jan feb mar apr
jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday mon tue wed thu
fri sat sun english russian kazakh german french chinese american british european asian turkish korean
japanese italian spanish arabic uzbek kyrgyz ukrainian latin
asset roman victoria sofia regina marina vera mark lev islam sultan amir abai
report project status summary agenda meeting minutes contract agreement invoice total date page section
chapter table figure appendix annex note notes terms conditions policy version draft review revenue
budget results steps track management development marketing sales support product price payment order
account address phone email e-mail signature position title quarterly annual general executive central
key contact call ask thanks thank regards sincerely best hello hi welcome attention subject yesterday
today tomorrow login margin origin cabin basin cousin bulletin vitamin within begin
""".split())

NAME_PARTICLES = frozenset("van von der den de da di du del della dos la le bin ibn".split())

_TRANSLIT = str.maketrans(dict(zip("абвгдезийклмнопрстуфыэәғқңөұүһіёı", "abvgdeziyklmnoprstufyeagknouuhiei")) | {
    "ж": "zh", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ь": "", "ю": "yu", "я": "ya",
    "ş": "sh", "ç": "ch", "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d",
})
_SKELETON_RULES = tuple((re.compile(pattern), repl) for pattern, repl in (
    (r"zh", "j"), (r"kh", "h"), (r"gh", "g"), (r"ph", "f"), (r"th", "t"), (r"x", "ks"), (r"q|c(?!h)", "k"),
    (r"w", "v"), (r"y", "i"), (r"(.)\1+", r"\1"), (r"^i(?=[aeou])", ""), (r"(?<=[aeiou])i(?=[aeiou])", ""),
    (r"(?<=[^aeiou])io", "e"), (r"(.)\1+", r"\1"),
))
_PATRONYMIC_RE = re.compile(r"[a-z]{4,}(?:uly|uli)|[a-z]{3,}(?:kyzy|qyzy|kizi)|[a-z]{2,}(?:ovich|evich|ovna|evna|ichna)")
_SURNAME_RE = re.compile(
    r"[a-z]{3,}(?:ov|ova|ev|eva)|[a-z]{2,}[b-df-hj-np-tv-z](?:in|ina)|[a-z]{2,}(?:enko|chuk|yan|shvili|dze)"
)
_NAME_KINDS = frozenset({FIRST_NAME, SURNAME, CAPITALIZED, PATRONYMIC})

def _fold(word: str) -> str:
    return re.sub(r"[^a-z-]", "", unicodedata.normalize("NFKD", word.lower().translate(_TRANSLIT)))

@lru_cache(maxsize=100_000)
def skeleton(word: str) -> str:
    text = _fold(word)
    for pattern, repl in _SKELETON_RULES:
        text = pattern.sub(repl, text)
    return text

LATIN_NAMES = frozenset(map(skeleton, FIRST_NAMES | frozenset(ENGLISH_NAMES)))
LATIN_STOP = frozenset(map(skeleton, GEO_WORDS | ORG_WORDS | ROLE_WORDS | frozenset(_STOP_WORDS)))

@lru_cache(maxsize=1)
def _english_stop_words() -> frozenset[str]:
    from spacy.lang.en.stop_words import STOP_WORDS

    return frozenset(STOP_WORDS)

def has_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC_RE.search(text))

@lru_cache(maxsize=100_000)
def classify_latin(word: str) -> str:
    plain, key = _fold(word), skeleton(word)
    if key in ("uli", "kizi") and (word.islower() or word.isupper()):
        return PARTICLE
    if not word[0].isupper():
        return OTHER
    if key in LATIN_STOP or (word.isupper() and len(word) <= 4 and key not in LATIN_NAMES):
        return STOP
    if _PATRONYMIC_RE.fullmatch(plain):
        return PATRONYMIC
    if plain in _COMMON_WORDS or plain in _english_stop_words():
        return COMMON
    if key in LATIN_NAMES:
        return FIRST_NAME
    return SURNAME if _SURNAME_RE.fullmatch(plain) else CAPITALIZED

def qualified_label(text: str, start: int) -> bool:
    return bool(_QUALIFIER_RE.search(text, max(0, start - 20), start))

def same_name(first: str, second: str) -> bool:
    if has_cyrillic(first) == has_cyrillic(second):
        return False
    words = [{skeleton(w) for w in _LETTERS_RE.findall(part) if len(w) > 2} for part in (first, second)]
    return bool(words[0] & words[1])

def latin_stretches(text: str) -> list[tuple[int, str]]:
    return [
        (m.start(), m.group()) for m in _STRETCH_RE.finditer(text)
        if any(w[0].isupper() and len(w) > 1 and classify_latin(w) in _NAME_KINDS for w in _LETTERS_RE.findall(m.group()))
    ]
