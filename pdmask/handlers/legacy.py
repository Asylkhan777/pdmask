from __future__ import annotations

import csv
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

LEGACY_TARGETS = {".doc": "docx", ".xls": "xlsx", ".ppt": "pptx"}
SOFFICE_ENV = "PDMASK_SOFFICE"
TIMEOUT_SECONDS = 300
OFFICE_TIMEOUT_SECONDS = 120
OFFICE_EXIT_SECONDS = 15
NO_PASSWORD = "pdmask-no-password"

OFFICE_APPS = {
    "word": ("Word.Application", "WINWORD.EXE", "Word"),
    "excel": ("Excel.Application", "EXCEL.EXE", "Excel"),
    "powerpoint": ("PowerPoint.Application", "POWERPNT.EXE", "PowerPoint"),
}
OFFICE_APP_BY_SUFFIX = {
    ".doc": "word", ".docx": "word",
    ".xls": "excel", ".xlsx": "excel",
    ".ppt": "powerpoint", ".pptx": "powerpoint",
}
OFFICE_FORMATS = {".docx": 12, ".doc": 0, ".xlsx": 51, ".xls": 56, ".pptx": 24, ".ppt": 1}
EXITS_ON_RELEASE = frozenset({"powerpoint"})
_PPT_ENCRYPTED = re.compile(rb"\x00\x00\xf6\x0f.{4}\x14\x00\x00\x00\xdf\xc4\xd1\xf3", re.DOTALL)

class ConversionError(RuntimeError):
    pass

class ConverterNotFoundError(RuntimeError):
    def __init__(self, suffix: str) -> None:
        app = OFFICE_APPS[OFFICE_APP_BY_SUFFIX[suffix]][2]
        super().__init__(
            f"для файлов {suffix} нужен Microsoft Office или LibreOffice, но не найдено ни то ни другое. "
            f"Откройте файл в {app} и сохраните как .{LEGACY_TARGETS[suffix]}, затем обработайте новый файл. "
            "Либо установите LibreOffice (Windows: winget install TheDocumentFoundation.LibreOffice; "
            "Ubuntu/Debian: sudo apt install libreoffice; macOS: brew install --cask libreoffice) "
            f"или укажите путь к soffice в переменной окружения {SOFFICE_ENV}"
        )

def _soffice_candidates() -> Iterator[Path]:
    configured = os.environ.get(SOFFICE_ENV)
    if configured:
        yield Path(configured)
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            yield Path(found)
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            yield Path(base) / "LibreOffice" / "program" / "soffice.exe"
    yield Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    yield Path("/usr/bin/soffice")
    yield Path("/usr/lib/libreoffice/program/soffice")
    yield Path("/opt/libreoffice/program/soffice")

def find_soffice() -> Path | None:
    return next((c for c in _soffice_candidates() if c.is_file()), None)

def convert_with_libreoffice(source: Path, target: Path) -> bool:
    soffice = find_soffice()
    if soffice is None:
        return False
    with tempfile.TemporaryDirectory(prefix="pdmask-lo-", ignore_cleanup_errors=True) as work:
        work_dir = Path(work)
        command = [
            str(soffice),
            f"-env:UserInstallation={(work_dir / 'profile').as_uri()}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nodefault",
            "--convert-to",
            target.suffix.lstrip("."),
            "--outdir",
            str(work_dir),
            str(source),
        ]
        try:
            completed = subprocess.run(command, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as error:
            raise ConversionError("LibreOffice не успел сконвертировать файл") from error
        produced = work_dir / f"{source.stem}{target.suffix}"
        if completed.returncode != 0 or not produced.is_file():
            raise ConversionError("LibreOffice не смог сконвертировать файл")
        shutil.move(produced, target)
    return True

def office_available(app: str) -> bool:
    if sys.platform != "win32" or importlib.util.find_spec("win32com") is None:
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{OFFICE_APPS[app][0]}\CLSID"))
    except OSError:
        return False
    return True

def _running(exe: str) -> set[int]:
    completed = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe}", "/FO", "CSV", "/NH"],
        capture_output=True, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    rows = csv.reader(completed.stdout.decode("ascii", errors="replace").splitlines())
    return {int(row[1]) for row in rows if len(row) > 1 and row[0].upper() == exe and row[1].isdigit()}

def _terminate(pids: set[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

def _wait_for_exit(exe: str, pids: set[int]) -> None:
    deadline = time.monotonic() + OFFICE_EXIT_SECONDS
    while pids & _running(exe):
        if time.monotonic() > deadline:
            _terminate(pids & _running(exe))
            return
        time.sleep(0.3)

def _save_word(app, source: str, target: str, file_format: int) -> None:
    app.Visible = False
    app.DisplayAlerts = 0
    app.AutomationSecurity = 3
    document = app.Documents.Open(
        FileName=source, ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False,
        PasswordDocument=NO_PASSWORD, PasswordTemplate=NO_PASSWORD, WritePasswordDocument=NO_PASSWORD,
        WritePasswordTemplate=NO_PASSWORD, Visible=False, NoEncodingDialog=True,
    )
    try:
        document.SaveAs2(FileName=target, FileFormat=file_format, AddToRecentFiles=False)
    finally:
        document.Close(SaveChanges=0)

def _save_excel(app, source: str, target: str, file_format: int) -> None:
    app.Visible = False
    app.DisplayAlerts = False
    app.AskToUpdateLinks = False
    app.EnableEvents = False
    app.AutomationSecurity = 3
    workbook = app.Workbooks.Open(
        Filename=source, UpdateLinks=0, ReadOnly=True, Password=NO_PASSWORD,
        IgnoreReadOnlyRecommended=True, Notify=False, AddToMru=False,
    )
    try:
        workbook.SaveAs(Filename=target, FileFormat=file_format)
    finally:
        workbook.Close(SaveChanges=False)

def _save_powerpoint(app, source: str, target: str, file_format: int) -> None:
    app.DisplayAlerts = 1
    app.AutomationSecurity = 3
    presentation = app.Presentations.Open(
        FileName=source, ReadOnly=-1, Untitled=0, WithWindow=0,
    )
    try:
        presentation.SaveAs(FileName=target, FileFormat=file_format)
    finally:
        presentation.Close()

OFFICE_SAVERS: dict[str, Callable[..., None]] = {
    "word": _save_word,
    "excel": _save_excel,
    "powerpoint": _save_powerpoint,
}

def _quit(app, name: str) -> None:
    try:
        if name == "word":
            app.Quit(SaveChanges=0)
        else:
            app.Quit()
    except Exception:
        pass

def is_encrypted_ppt(path: Path) -> bool:
    return path.suffix.lower() == ".ppt" and bool(_PPT_ENCRYPTED.search(path.read_bytes()))

def convert_with_office(source: Path, target: Path) -> bool:
    name = OFFICE_APP_BY_SUFFIX[source.suffix.lower()]
    if not office_available(name):
        return False
    if is_encrypted_ppt(source):
        raise ConversionError("PowerPoint: файл защищён паролем")
    import pythoncom
    import win32com.client

    progid, exe, title = OFFICE_APPS[name]
    failed = False
    pythoncom.CoInitialize()
    try:
        before = _running(exe)
        try:
            app = win32com.client.DispatchEx(progid)
        except Exception:
            app = None
        if app is None:
            raise ConversionError(f"не удалось запустить {title}")
        own = _running(exe) - before
        try:
            app = win32com.client.gencache.EnsureDispatch(app)
        except Exception:
            pass
        watchdog = threading.Timer(OFFICE_TIMEOUT_SECONDS, _terminate, [own])
        watchdog.daemon = True
        watchdog.start()
        try:
            file_format = OFFICE_FORMATS[target.suffix.lower()]
            OFFICE_SAVERS[name](app, str(source.resolve()), str(target.resolve()), file_format)
        except Exception:
            failed = True
        finally:
            watchdog.cancel()
            if own and name not in EXITS_ON_RELEASE:
                _quit(app, name)
            app = None
            if own:
                _wait_for_exit(exe, own)
    finally:
        pythoncom.CoUninitialize()
    if failed or not target.is_file():
        target.unlink(missing_ok=True)
        raise ConversionError(f"{title} не смог сконвертировать файл")
    return True

def convert(src: Path, out_dir: Path) -> Path:
    suffix = src.suffix.lower()
    source = out_dir / f"source{suffix}"
    target = out_dir / f"source.{LEGACY_TARGETS[suffix]}"
    shutil.copyfile(src, source)
    tried = []
    for title, converter in (("Microsoft Office", convert_with_office), ("LibreOffice", convert_with_libreoffice)):
        try:
            if converter(source, target):
                return target
        except ConversionError:
            tried.append(title)
            target.unlink(missing_ok=True)
    if not tried:
        raise ConverterNotFoundError(suffix)
    app = OFFICE_APPS[OFFICE_APP_BY_SUFFIX[suffix]][2]
    raise ConversionError(
        f"не удалось сконвертировать файл через {' и '.join(tried)} (возможно, он повреждён или защищён паролем). "
        f"Откройте файл в {app} и сохраните как .{LEGACY_TARGETS[suffix]}, затем обработайте новый файл"
    )
