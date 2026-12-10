from __future__ import annotations

import tempfile
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from lxml import etree

from .handlers.legacy import LEGACY_TARGETS, ConversionError, ConverterNotFoundError, convert
from .handlers.text import process_csv, process_txt
from .handlers.xlsx import process_xlsx
from .masking import Masker
from .ooxml import Embedded, process_package

TEXT_FORMATS = {".txt": process_txt, ".csv": process_csv}
PACKAGES = frozenset({".docx", ".docm", ".pptx", ".pptm"})
SPREADSHEETS = frozenset({".xlsx", ".xlsm"})
SUPPORTED = frozenset({*TEXT_FORMATS, *PACKAGES, *SPREADSHEETS, *LEGACY_TARGETS})
MASKED_SUFFIX = "_masked"

class UnsupportedFormatError(ValueError):
    def __init__(self, suffix: str) -> None:
        super().__init__(f"формат «{suffix or 'без расширения'}» не поддерживается")

@dataclass
class FileResult:
    source: Path
    output: Path | None = None
    counts: Counter = field(default_factory=Counter)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

def output_name(src: Path) -> str:
    suffix = src.suffix.lower()
    extension = f".{LEGACY_TARGETS[suffix]}" if suffix in LEGACY_TARGETS else src.suffix
    return f"{src.stem}{MASKED_SUFFIX}{extension}"

def display_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)

def is_candidate(path: Path) -> bool:
    return (
        path.suffix.lower() in SUPPORTED
        and not path.stem.endswith(MASKED_SUFFIX)
        and not path.name.startswith(("~$", ".~lock"))
    )

def iter_input_files(path: Path, exclude: Path | None = None) -> Iterator[Path]:
    if path.is_file():
        yield path
        return
    excluded = exclude.resolve() if exclude is not None else None
    for item in sorted(path.rglob("*")):
        if not item.is_file() or not is_candidate(item):
            continue
        if excluded is not None and item.resolve().is_relative_to(excluded):
            continue
        yield item

def _embedded_handler(masker: Masker) -> Embedded:
    def handle(name: str, data: bytes) -> tuple[bytes, Counter]:
        suffix = PurePosixPath(name).suffix.lower()
        with tempfile.TemporaryDirectory(prefix="pdmask-", ignore_cleanup_errors=True) as tmp:
            src = Path(tmp) / f"embedded{suffix}"
            dst = Path(tmp) / f"masked{suffix}"
            src.write_bytes(data)
            counts = process_file(src, dst, masker)
            return dst.read_bytes(), counts

    return handle

def process_file(src: Path, dst: Path, masker: Masker) -> Counter:
    suffix = src.suffix.lower()
    if suffix in TEXT_FORMATS:
        return TEXT_FORMATS[suffix](src, dst, masker)
    if suffix in PACKAGES:
        return process_package(src, dst, masker, embedded=_embedded_handler(masker))
    if suffix in SPREADSHEETS:
        return process_xlsx(src, dst, masker, embedded=_embedded_handler(masker))
    if suffix in LEGACY_TARGETS:
        with tempfile.TemporaryDirectory(prefix="pdmask-", ignore_cleanup_errors=True) as tmp:
            return process_file(convert(src, Path(tmp)), dst, masker)
    raise UnsupportedFormatError(suffix)

def describe_error(error: Exception) -> str:
    if isinstance(error, (ConverterNotFoundError, ConversionError, UnsupportedFormatError)):
        return str(error)
    if isinstance(error, zipfile.BadZipFile):
        return "файл повреждён, защищён паролем или не является документом Office"
    if isinstance(error, etree.XMLSyntaxError):
        return "файл повреждён: ошибка в XML-структуре документа"
    if isinstance(error, PermissionError):
        return "нет доступа к файлу (возможно, он открыт в другой программе)"
    if isinstance(error, UnicodeError):
        return "не удалось определить кодировку текста"
    if isinstance(error, OSError):
        return f"ошибка ввода-вывода ({error.strerror or type(error).__name__})"
    return f"не удалось обработать файл ({type(error).__name__})"

def process_path(
    path: Path,
    masker: Masker,
    out_dir: Path | None = None,
    on_result: Callable[[FileResult], None] | None = None,
) -> list[FileResult]:
    path = Path(path)
    out_dir = Path(out_dir) if out_dir is not None else None
    if not path.exists():
        raise FileNotFoundError(path)
    root = path if path.is_dir() else path.parent
    exclude = out_dir if out_dir is not None and path.is_dir() else None
    results = []
    for src in iter_input_files(path, exclude):
        result = FileResult(source=src)
        target_dir = out_dir / src.parent.relative_to(root) if out_dir is not None else src.parent
        dst = target_dir / output_name(src)
        try:
            if src.suffix.lower() not in SUPPORTED:
                raise UnsupportedFormatError(src.suffix)
            target_dir.mkdir(parents=True, exist_ok=True)
            result.counts = process_file(src, dst, masker)
            result.output = dst
        except Exception as error:
            dst.unlink(missing_ok=True)
            result.error = describe_error(error)
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results
