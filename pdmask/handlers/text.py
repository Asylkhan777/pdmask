from __future__ import annotations

import codecs
import csv
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..categories import IIN, IIN_NUMBER
from ..columns import column_value, find_header_columns, find_label_cells
from ..iin import iin_from_number
from ..masking import Masker, MaskSession

KAZAKH_LETTERS = set("ӘәҒғҚқҢңӨөҰұҮүҺһ")
DELIMITERS = (";", ",", "\t", "|")
QUOTE = '"'
_ELEVEN_DIGITS = re.compile(r"\d{11}")

def detect_encoding(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        cp1251 = data.decode("cp1251")
    except UnicodeDecodeError:
        cp1251 = None
    try:
        kz1048 = data.decode("kz1048")
    except UnicodeDecodeError:
        kz1048 = None
    if cp1251 is None:
        return "kz1048" if kz1048 is not None else "latin-1"
    if kz1048 is None:
        return "cp1251"
    differences = [b for a, b in zip(cp1251, kz1048) if a != b]
    if differences and all(c in KAZAKH_LETTERS for c in differences):
        return "kz1048"
    return "cp1251"

def read_text(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    encoding = detect_encoding(data)
    return data.decode(encoding), encoding

def write_text(path: Path, text: str, encoding: str) -> None:
    path.write_bytes(text.encode(encoding, errors="replace" if encoding == "latin-1" else "strict"))

def process_txt(src: Path, dst: Path, masker: Masker) -> Counter:
    text, encoding = read_text(src)
    session = MaskSession(masker)
    write_text(dst, session.text(text), encoding)
    return session.counts

@dataclass
class Field:
    start: int
    end: int
    value: str
    quoted: bool

def scan_csv(text: str, delimiter: str) -> list[list[Field]]:
    rows: list[list[Field]] = []
    row: list[Field] = []
    i, n = 0, len(text)
    stops = (delimiter, "\r", "\n")
    while True:
        start = i
        if i < n and text[i] == QUOTE:
            value, i = [], i + 1
            while i < n:
                if text[i] == QUOTE:
                    if i + 1 < n and text[i + 1] == QUOTE:
                        value.append(QUOTE)
                        i += 2
                        continue
                    i += 1
                    break
                value.append(text[i])
                i += 1
            while i < n and text[i] not in stops:
                value.append(text[i])
                i += 1
            row.append(Field(start, i, "".join(value), True))
        else:
            while i < n and text[i] not in stops:
                i += 1
            row.append(Field(start, i, text[start:i], False))
        if i < n and text[i] == delimiter:
            i += 1
            continue
        rows.append(row)
        row = []
        if i >= n:
            break
        i += 2 if text.startswith("\r\n", i) else 1
        if i >= n:
            break
    return rows

def _delimiter_score(sample: str, delimiter: str) -> float:
    rows = scan_csv(sample, delimiter)[:50]
    if len(rows) > 1:
        rows = rows[:-1]
    counts = [len(row) for row in rows if any(f.value for f in row)]
    if not counts or max(counts) < 2:
        return 0.0
    usual = max(set(counts), key=counts.count)
    return counts.count(usual) / len(counts) * usual

def detect_delimiter(text: str) -> str:
    sample = text[:65536]
    try:
        sniffed = csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
    except csv.Error:
        sniffed = None
    scores = {d: _delimiter_score(sample, d) for d in DELIMITERS}
    best = max(DELIMITERS, key=lambda d: scores[d])
    if sniffed in scores and scores[sniffed] >= scores[best]:
        return sniffed
    return best if scores[best] > 0 else ","

def _quote(value: str, delimiter: str, quoted: bool) -> str:
    if quoted or any(c in value for c in (delimiter, QUOTE, "\r", "\n")):
        return QUOTE + value.replace(QUOTE, QUOTE * 2) + QUOTE
    return value

def process_csv(src: Path, dst: Path, masker: Masker) -> Counter:
    text, encoding = read_text(src)
    delimiter = detect_delimiter(text)
    rows = scan_csv(text, delimiter)
    session = MaskSession(masker)
    values = [[f.value for f in row] for row in rows]
    header_row, columns = find_header_columns(
        values, masker.categories, single_column=max(map(len, rows), default=0) <= 1
    )
    labels = find_label_cells(values, masker.categories, skip_row=header_row)
    replacements: dict[int, tuple[Field, str]] = {}
    pending: list[Field] = []
    for r, row in enumerate(rows):
        for c, field in enumerate(row):
            if not field.value.strip():
                continue
            entity = columns.get(c) if header_row >= 0 and r > header_row else None
            entity = entity or labels.get((r, c))
            if entity is not None:
                value, entity = column_value(field.value, entity)
                new = session.whole(value, entity)
            elif IIN in masker.categories and _ELEVEN_DIGITS.fullmatch(field.value) and iin_from_number(int(field.value)):
                new = session.whole(field.value, IIN_NUMBER)
            else:
                pending.append(field)
                continue
            if new != field.value:
                replacements[field.start] = (field, new)
    for field, new in zip(pending, session.texts([f.value for f in pending])):
        if new != field.value:
            replacements[field.start] = (field, new)
    pieces, position = [], 0
    for start in sorted(replacements):
        field, new = replacements[start]
        pieces += [text[position:field.start], _quote(new, delimiter, field.quoted)]
        position = field.end
    pieces.append(text[position:])
    write_text(dst, "".join(pieces), encoding)
    return session.counts
