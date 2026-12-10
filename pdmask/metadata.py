from __future__ import annotations

import re

from lxml import etree

from .masking import MaskSession

CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC = "http://purl.org/dc/elements/1.1/"
DCTERMS = "http://purl.org/dc/terms/"
EXTENDED = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"

CORE_ROOT = f"{{{CP}}}coreProperties"
EXTENDED_ROOT = f"{{{EXTENDED}}}Properties"
CUSTOM_ROOT = f"{{{CUSTOM}}}Properties"
METADATA_ROOTS = frozenset({CORE_ROOT, EXTENDED_ROOT, CUSTOM_ROOT})

CORE_PERSON = frozenset({f"{{{DC}}}creator", f"{{{CP}}}lastModifiedBy"})
CORE_TEXT = frozenset({
    f"{{{DC}}}title",
    f"{{{DC}}}subject",
    f"{{{DC}}}description",
    f"{{{DC}}}identifier",
    f"{{{CP}}}keywords",
    f"{{{CP}}}category",
    f"{{{CP}}}contentStatus",
})
EXTENDED_PERSON = frozenset({f"{{{EXTENDED}}}Manager"})
EXTENDED_TEXT = frozenset({f"{{{EXTENDED}}}Company", f"{{{EXTENDED}}}HyperlinkBase"})
EXTENDED_LISTS = frozenset({f"{{{EXTENDED}}}TitlesOfParts", f"{{{EXTENDED}}}HLinks"})
STRING_TYPES = frozenset({f"{{{VT}}}lpwstr", f"{{{VT}}}lpstr", f"{{{VT}}}bstr"})
PERSON_NAME = re.compile(
    r"author|creator|owner|manager|editor|modified ?by|автор|владел|руководител|исполнител|ответственн"
    r"|фио|аты",
    re.IGNORECASE,
)

def _string_children(element: etree._Element) -> list[etree._Element]:
    return [e for e in element.iter(*STRING_TYPES) if e.text and e.text.strip()]

def scrub_metadata(root: etree._Element, session: MaskSession) -> bool:
    persons: list[etree._Element] = []
    texts: list[etree._Element] = []
    if root.tag == CORE_ROOT:
        for child in root:
            if child.text and child.text.strip():
                if child.tag in CORE_PERSON:
                    persons.append(child)
                elif child.tag in CORE_TEXT:
                    texts.append(child)
    elif root.tag == EXTENDED_ROOT:
        for child in root:
            if child.tag in EXTENDED_PERSON and child.text and child.text.strip():
                persons.append(child)
            elif child.tag in EXTENDED_TEXT and child.text and child.text.strip():
                texts.append(child)
            elif child.tag in EXTENDED_LISTS:
                texts.extend(_string_children(child))
    elif root.tag == CUSTOM_ROOT:
        for prop in root:
            target = persons if PERSON_NAME.search(prop.get("name", "")) else texts
            target.extend(_string_children(prop))
    else:
        return False
    changed = False
    for element in persons:
        new = session.person(element.text)
        if new != element.text:
            element.text = new
            changed = True
    for element, new in zip(texts, session.texts([e.text for e in texts])):
        if new != element.text:
            element.text = new
            changed = True
    return changed
