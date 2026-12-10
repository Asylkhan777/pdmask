from __future__ import annotations

import posixpath
import re
import shutil
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import quote, unquote

from lxml import etree

from .columns import CATEGORY_ENTITY, column_value
from .lexicon import header_category
from .masking import Masker, MaskSession
from .metadata import METADATA_ROOTS, scrub_metadata

Embedded = Callable[[str, bytes], "tuple[bytes, Counter] | None"]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
SML = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
P188 = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
TC = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
VML = "urn:schemas-microsoft-com:vml"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

def _q(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"

W_T, W_DEL_TEXT, W_INSTR, W_DEL_INSTR = (_q(W, n) for n in ("t", "delText", "instrText", "delInstrText"))
A_T = _q(A, "t")
W_P, A_P, W_R = _q(W, "p"), _q(A, "p"), _q(W, "r")
TEXT_TAGS = (W_T, A_T, W_DEL_TEXT, W_INSTR, W_DEL_INSTR)
WORD_TEXT_TAGS = frozenset({W_T, W_DEL_TEXT, W_INSTR, W_DEL_INSTR})
VIRTUAL = {
    _q(W, "tab"): "\t",
    _q(W, "ptab"): "\t",
    _q(W, "br"): "\n",
    _q(W, "cr"): "\n",
    _q(W, "noBreakHyphen"): "-",
    _q(A, "br"): "\n",
}
VIRTUAL_PARENTS = frozenset({W_R, A_P})
DELETED = (_q(W, "del"), _q(W, "moveFrom"))
INSERTED = (_q(W, "ins"), _q(W, "moveTo"))
STRING_CACHES = (_q(C, "strCache"), _q(C, "strLit"), _q(C, "multiLvlStrCache"))
C_V = _q(C, "v")
LOOSE_TEXTS = (_q(P, "text"), _q(TC, "text"))

PERSON_ATTRS = frozenset({_q(W, "author"), _q(W, "initials"), _q(W15, "author"), _q(W15, "userId")})
PERSON_PAIRS = frozenset({
    (_q(P, "cmAuthor"), "name"),
    (_q(P, "cmAuthor"), "initials"),
    (_q(P188, "author"), "name"),
    (_q(P188, "author"), "initials"),
    (_q(P188, "author"), "userId"),
    (_q(TC, "person"), "displayName"),
    (_q(TC, "person"), "userId"),
})
TEXT_ATTRS = frozenset({_q(W, "instr"), _q(W, "tooltip")})
TEXT_PAIRS = frozenset({
    (_q(W, "docVar"), _q(W, "val")),
    (_q(P, "tag"), "val"),
    (_q(VML, "textpath"), "string"),
    (_q(A, "hlinkClick"), "tooltip"),
    (_q(A, "hlinkHover"), "tooltip"),
})
ALT_TEXT_ATTRS = frozenset({"descr", "title"})
ALT_TEXT_OWNERS = frozenset({"docPr", "cNvPr"})

PIVOT_DEFINITION = _q(SML, "pivotCacheDefinition")
PIVOT_RECORDS = _q(SML, "pivotCacheRecords")
PIVOT_STRING = _q(SML, "s")
RELATIONSHIPS = _q(REL, "Relationships")
CONTENT_TYPES = "[Content_Types].xml"

URI_SAFE = ":/?#@!$&'()*+,;=~-._"
PERSON_ELEMENT = re.compile(r"author|creator|owner|manager|editor|displayname|lastmodifiedby", re.IGNORECASE)
EMBEDDED_PACKAGE = re.compile(r"/embeddings/[^/]+\.(?:docx|docm|xlsx|xlsm|pptx|pptm)$", re.IGNORECASE)
SPREADSHEET_PARTS = re.compile(
    r"^(?:docProps/|customXml/|xl/(?:charts|drawings|pivotCache|persons|threadedComments|diagrams)/)"
)

def xml_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=False)

def serialize(root: etree._Element) -> bytes:
    tree = root.getroottree()
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=tree.docinfo.standalone)

def _text(element: etree._Element) -> str:
    return VIRTUAL.get(element.tag) or element.text or ""

def _set_text(element: etree._Element, value: str) -> None:
    element.text = value
    if element.tag in WORD_TEXT_TAGS and value and (value[0].isspace() or value[-1].isspace()):
        element.set(XML_SPACE, "preserve")

def _inside(element: etree._Element, wrappers: tuple[str, ...]) -> bool:
    return next(element.iterancestors(*wrappers), None) is not None

def _mask_views(views: list[list[tuple[etree._Element, bool]]], session: MaskSession) -> bool:
    views = [v for v in views if any(editable and _text(e).strip() for e, editable in v)]
    if not views:
        return False
    groups = [[(_text(e), editable) for e, editable in view] for view in views]
    changed = False
    for view, result in zip(views, session.segment_groups(groups)):
        if result is None:
            continue
        for (element, editable), new in zip(view, result):
            if editable and new != _text(element):
                _set_text(element, new)
                changed = True
    return changed

def _paragraph_views(root: etree._Element) -> tuple[list, list, list[etree._Element]]:
    groups: dict[etree._Element, list[etree._Element]] = {}
    loose: list[etree._Element] = []
    for element in root.iter(*TEXT_TAGS, *VIRTUAL):
        if element.tag in VIRTUAL:
            parent = element.getparent()
            if parent is None or parent.tag not in VIRTUAL_PARENTS:
                continue
        paragraph = next(element.iterancestors(W_P, A_P), None)
        if paragraph is None:
            if element.tag in (W_T, A_T):
                loose.append(element)
            continue
        groups.setdefault(paragraph, []).append(element)
    current, later = [], []
    for elements in groups.values():
        entries = [
            (e, e.tag, e.tag.startswith(f"{{{W}}}") and _inside(e, INSERTED),
             e.tag.startswith(f"{{{W}}}") and _inside(e, DELETED))
            for e in elements
        ]
        current.append([
            (e, tag in (W_T, A_T)) for e, tag, _, deleted in entries
            if not deleted and (tag in (W_T, A_T) or tag in VIRTUAL)
        ])
        if any(tag == W_DEL_TEXT or inserted for _, tag, inserted, _ in entries):
            later.append([
                (e, tag in (W_T, W_DEL_TEXT))
                for e, tag, inserted, _ in entries
                if tag == W_DEL_TEXT or (tag in (W_T, *VIRTUAL) and not inserted)
            ])
        instr = [(e, True) for e, tag, _, _ in entries if tag in (W_INSTR, W_DEL_INSTR)]
        if instr:
            later.append(instr)
    return current, later, loose

def _mask_elements(elements: list[etree._Element], session: MaskSession) -> bool:
    elements = [e for e in elements if e.text and e.text.strip()]
    changed = False
    for element, new in zip(elements, session.texts([e.text for e in elements])):
        if new != element.text:
            _set_text(element, new)
            changed = True
    return changed

def _mask_attributes(root: etree._Element, session: MaskSession) -> bool:
    persons: list[tuple[etree._Element, str]] = []
    texts: list[tuple[etree._Element, str]] = []
    for element in root.iter(etree.Element):
        if not len(element.attrib):
            continue
        tag = element.tag
        for key, value in element.attrib.items():
            if not value.strip():
                continue
            if key in PERSON_ATTRS or (tag, key) in PERSON_PAIRS:
                persons.append((element, key))
            elif (
                key in TEXT_ATTRS
                or (tag, key) in TEXT_PAIRS
                or (key in ALT_TEXT_ATTRS and etree.QName(tag).localname in ALT_TEXT_OWNERS)
            ):
                texts.append((element, key))
    changed = False
    for element, key in persons:
        value = element.get(key)
        new = session.person(value)
        if new != value:
            element.set(key, new)
            changed = True
    values = [element.get(key) for element, key in texts]
    for (element, key), value, new in zip(texts, values, session.texts(values)):
        if new != value:
            element.set(key, new)
            changed = True
    return changed

def mask_content(root: etree._Element, session: MaskSession) -> bool:
    current, later, loose = _paragraph_views(root)
    changed = _mask_views(current, session)
    changed |= _mask_views(later, session)
    standalone = loose + [v for v in root.iter(C_V) if _inside(v, STRING_CACHES)] + list(root.iter(*LOOSE_TEXTS))
    changed |= _mask_elements(standalone, session)
    changed |= _mask_attributes(root, session)
    return changed

def mask_custom_xml(root: etree._Element, session: MaskSession) -> bool:
    persons, texts = [], []
    for element in root.iter(etree.Element):
        if len(element) or not element.text or not element.text.strip():
            continue
        name = etree.QName(element).localname
        (persons if PERSON_ELEMENT.search(name) else texts).append(element)
    changed = False
    for element in persons:
        new = session.person(element.text)
        if new != element.text:
            element.text = new
            changed = True
    return _mask_elements(texts, session) or changed

def rels_base(name: str) -> str:
    return posixpath.dirname(posixpath.dirname(name))

def resolve_target(base: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(base, target))

def mask_rels(name: str, root: etree._Element, session: MaskSession, dropped: set[str]) -> bool:
    changed = False
    external = []
    for rel in list(root):
        if rel.get("Type", "").endswith("/metadata/thumbnail"):
            if rel.get("TargetMode") != "External":
                dropped.add(resolve_target(rels_base(name), rel.get("Target", "")).lower())
            root.remove(rel)
            changed = True
        elif rel.get("TargetMode") == "External" and rel.get("Target", "").strip():
            external.append(rel)
    values = [unquote(rel.get("Target")) for rel in external]
    for rel, value, new in zip(external, values, session.texts(values)):
        if new != value:
            rel.set("Target", quote(new, safe=URI_SAFE))
            changed = True
    return changed

def related_parts(name: str, rels: etree._Element | None, type_suffix: str) -> list[str]:
    if rels is None:
        return []
    base = posixpath.dirname(name)
    return [
        resolve_target(base, rel.get("Target", ""))
        for rel in rels
        if rel.get("Type", "").endswith(type_suffix) and rel.get("TargetMode") != "External"
    ]

def _pivot_strings(fields: Iterable[tuple[str | None, list[etree._Element]]], session: MaskSession) -> bool:
    changed = False
    detect: list[etree._Element] = []
    for entity, items in fields:
        for item in items:
            value = item.get("v", "")
            if not value.strip():
                continue
            if entity is None:
                detect.append(item)
                continue
            text, kind = column_value(value, entity)
            new = session.whole(text, kind)
            if new != value:
                item.set("v", new)
                changed = True
    values = [item.get("v") for item in detect]
    for item, value, new in zip(detect, values, session.texts(values)):
        if new != value:
            item.set("v", new)
            changed = True
    return changed

def mask_pivot_cache(definition: etree._Element, records: etree._Element | None, session: MaskSession) -> tuple[bool, bool]:
    entities: list[str | None] = []
    fields = []
    for field in definition.iter(_q(SML, "cacheField")):
        category = header_category(field.get("name", ""))
        entity = CATEGORY_ENTITY[category] if category in session.masker.categories else None
        entities.append(entity)
        fields.append((entity, list(field.iter(PIVOT_STRING))))
    changed_definition = _pivot_strings(fields, session)
    changed_records = False
    if records is not None:
        columns: dict[int, list[etree._Element]] = {}
        for record in records.iter(_q(SML, "r")):
            for index, item in enumerate(record):
                if item.tag == PIVOT_STRING:
                    columns.setdefault(index, []).append(item)
        changed_records = _pivot_strings(
            ((entities[i] if i < len(entities) else None, items) for i, items in columns.items()), session
        )
    if changed_definition or changed_records:
        definition.set("refreshOnLoad", "1")
        changed_definition = True
    return changed_definition, changed_records

def _drop_overrides(root: etree._Element, dropped: set[str]) -> bool:
    changed = False
    for override in list(root.iter(_q(CT, "Override"))):
        if override.get("PartName", "").lstrip("/").lower() in dropped:
            root.remove(override)
            changed = True
    return changed

def _selected(name: str, spreadsheet: bool) -> bool:
    if name == CONTENT_TYPES or not name.lower().endswith((".xml", ".rels")):
        return False
    return not spreadsheet or name.endswith(".rels") or bool(SPREADSHEET_PARTS.match(name))

def process_package(
    src: Path, dst: Path, masker: Masker, *, spreadsheet: bool = False, embedded: Embedded | None = None
) -> Counter:
    session = MaskSession(masker)
    with zipfile.ZipFile(src) as archive:
        infos = archive.infolist()
        data = {info.filename: archive.read(info) for info in infos}
    parser = xml_parser()
    roots = {name: etree.fromstring(content, parser) for name, content in data.items() if _selected(name, spreadsheet)}
    changed: set[str] = set()
    dropped: set[str] = set()
    handled: set[str] = set()
    for name, root in roots.items():
        if root.tag == RELATIONSHIPS and mask_rels(name, root, session, dropped):
            changed.add(name)
    for name, root in roots.items():
        if root.tag != PIVOT_DEFINITION:
            continue
        rels_name = posixpath.join(posixpath.dirname(name), "_rels", posixpath.basename(name) + ".rels")
        records_name = next(iter(related_parts(name, roots.get(rels_name), "/pivotCacheRecords")), None)
        records = roots.get(records_name) if records_name else None
        changed_definition, changed_records = mask_pivot_cache(definition=root, records=records, session=session)
        if changed_definition:
            changed.add(name)
        if records is not None:
            handled.add(records_name)
            if changed_records:
                changed.add(records_name)
    for name, root in roots.items():
        if root.tag in (RELATIONSHIPS, PIVOT_DEFINITION) or name in handled:
            continue
        if root.tag in METADATA_ROOTS:
            result = scrub_metadata(root, session)
        elif name.startswith("customXml/"):
            result = mask_custom_xml(root, session)
        else:
            result = mask_content(root, session)
        if result:
            changed.add(name)
    output = {name: serialize(roots[name]) for name in changed}
    if embedded is not None:
        for name, content in data.items():
            if EMBEDDED_PACKAGE.search(name):
                result = embedded(name, content)
                if result is not None:
                    output[name], counts = result
                    session.counts.update(counts)
    if dropped and CONTENT_TYPES in data:
        types = etree.fromstring(data[CONTENT_TYPES], parser)
        if _drop_overrides(types, dropped):
            output[CONTENT_TYPES] = serialize(types)
    if not output and not dropped:
        shutil.copyfile(src, dst)
        return session.counts
    with zipfile.ZipFile(dst, "w") as archive:
        for info in infos:
            if info.filename.lower() in dropped:
                continue
            target = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            target.compress_type = info.compress_type
            target.external_attr = info.external_attr
            archive.writestr(target, output.get(info.filename, data[info.filename]))
    return session.counts
