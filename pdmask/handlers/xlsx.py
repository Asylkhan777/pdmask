from __future__ import annotations

import tempfile
import warnings
from collections import Counter
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from ..categories import IIN, IIN_NUMBER
from ..columns import column_value, find_header_columns, find_label_cells
from ..iin import iin_from_number
from ..masking import Masker, MaskSession
from ..ooxml import Embedded, process_package

MIN_NUMBER_DIGITS = 10

def _segments(value: CellRichText) -> list[tuple[str, bool]]:
    return [(part.text if isinstance(part, TextBlock) else str(part), True) for part in value]

def _rebuild(value: CellRichText, texts: list[str]) -> CellRichText | str:
    parts = [
        TextBlock(part.font, text) if isinstance(part, TextBlock) else text
        for part, text in zip(value, texts)
        if text
    ]
    return CellRichText(parts) if parts else ""

def _is_formula(cell) -> bool:
    return cell.data_type == "f" or isinstance(cell.value, (ArrayFormula, DataTableFormula))

def _long_integer(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    text = str(abs(int(value)))
    return text if len(text) >= MIN_NUMBER_DIGITS else None

def _mask_column_cell(cell, entity: str, session: MaskSession) -> None:
    value = cell.value
    if isinstance(value, CellRichText):
        kind = column_value(str(value), entity)[1]
        texts = session.whole_segments(_segments(value), kind)
        if texts != [t for t, _ in _segments(value)]:
            cell.value = _rebuild(value, texts)
        return
    text, kind = column_value(value, entity)
    new = session.whole(text, kind)
    if new != text:
        cell.value = new

def _mask_comments(comments: list, session: MaskSession) -> None:
    bodies = []
    for comment in comments:
        text = comment.text or ""
        author = comment.author or ""
        if author.strip():
            masked = session.person(author)
            if text.startswith(author):
                text = masked + text[len(author):]
            comment.author = masked
        bodies.append(text)
    for comment, new in zip(comments, session.texts(bodies)):
        comment.text = new

def _header_footer_parts(ws) -> list:
    parts = []
    for block in (ws.oddHeader, ws.oddFooter, ws.evenHeader, ws.evenFooter, ws.firstHeader, ws.firstFooter):
        for part in (block.left, block.center, block.right):
            if part.text and part.text.strip():
                parts.append(part)
    return parts

def _mask_attributes(owners: list[tuple[object, str]], session: MaskSession) -> None:
    values = [getattr(owner, name) for owner, name in owners]
    for (owner, name), value, new in zip(owners, values, session.texts(values)):
        if new != value:
            setattr(owner, name, new)

def mask_sheet(ws, session: MaskSession) -> None:
    categories = session.masker.categories
    header_index, columns = find_header_columns(
        ws.iter_rows(values_only=True), categories, single_column=ws.max_column <= 1
    )
    labels = find_label_cells(ws.iter_rows(values_only=True), categories, skip_row=header_index)
    header_row = header_index + 1
    texts, rich, numbers, comments, attributes = [], [], [], [], []
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            if cell.comment is not None:
                comments.append(cell.comment)
            if cell.hyperlink is not None:
                attributes += [(cell.hyperlink, name) for name in ("tooltip", "display") if getattr(cell.hyperlink, name)]
            value = cell.value
            if value is None or isinstance(value, bool) or _is_formula(cell):
                continue
            entity = columns.get(cell.column - 1) if header_row and cell.row > header_row else None
            entity = entity or labels.get((cell.row - 1, cell.column - 1))
            if entity is not None:
                _mask_column_cell(cell, entity, session)
            elif isinstance(value, CellRichText):
                rich.append(cell)
            elif isinstance(value, str):
                texts.append(cell)
            elif (digits := _long_integer(value)) is not None:
                iin = iin_from_number(value) if IIN in categories else None
                if iin:
                    cell.value = session.whole(iin, IIN_NUMBER)
                else:
                    numbers.append((cell, digits))
    for cell, new in zip(texts, session.texts([c.value for c in texts])):
        if new != cell.value:
            cell.value = new
    for cell, result in zip(rich, session.segment_groups([_segments(c.value) for c in rich])):
        if result is not None:
            cell.value = _rebuild(cell.value, result)
    for (cell, digits), new in zip(numbers, session.texts([d for _, d in numbers])):
        if new != digits:
            cell.value = new
    _mask_comments(comments, session)
    attributes += [(part, "text") for part in _header_footer_parts(ws)]
    _mask_attributes(attributes, session)

def process_xlsx(src: Path, dst: Path, masker: Masker, embedded: Embedded | None = None) -> Counter:
    keep_vba = src.suffix.lower() == ".xlsm"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        workbook = openpyxl.load_workbook(src, rich_text=True, keep_links=True, keep_vba=keep_vba)
        session = MaskSession(masker)
        for ws in workbook.worksheets:
            mask_sheet(ws, session)
        with tempfile.TemporaryDirectory(prefix="pdmask-", ignore_cleanup_errors=True) as tmp:
            saved = Path(tmp) / f"workbook{src.suffix.lower()}"
            workbook.save(saved)
            workbook.close()
            session.counts.update(process_package(saved, dst, masker, spreadsheet=True, embedded=embedded))
    return session.counts
