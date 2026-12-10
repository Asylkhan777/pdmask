from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
VENV = BUILD / "venv"
DIST = ROOT / "dist"
NAME = "pdmask"
MODELS = ("ru_core_news_md", "en_core_web_sm")
ICON_SIZES = (16, 32, 48, 256)
INSIDE = "--inside"
ISCC_PLACES = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe",
)

def venv_python() -> Path:
    return VENV / "Scripts" / "python.exe"

def run(*args: object) -> None:
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)

def prepare_venv() -> None:
    if not venv_python().exists():
        print(f"Создаю чистое окружение {VENV}")
        venv.create(VENV, with_pip=True)
    python = venv_python()
    run(python, "-m", "pip", "install", "--quiet", "--upgrade", "pip")
    run(python, "-m", "pip", "install", "--quiet", ROOT, "pyinstaller>=6.10")
    run(python, "-m", "pip", "install", "--quiet", "--no-deps", "--force-reinstall", ROOT)
    for model in MODELS:
        found = subprocess.run([python, "-c", f"import {model}"], capture_output=True).returncode == 0
        if not found:
            run(python, "-m", "spacy", "download", model)

def version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

def make_icon(path: Path) -> None:
    from pdmask.gui import draw_icon

    images = [draw_icon(size) for size in ICON_SIZES]
    images[-1].save(path, sizes=[(s, s) for s in ICON_SIZES], append_images=images[:-1])

def model_dir(name: str) -> Path:
    package = Path(__import__(name).__file__).parent
    return next(p for p in package.iterdir() if (p / "config.cfg").is_file())

def pyinstaller_args(icon: Path, entry: Path) -> list[str]:
    args = [
        str(entry), "--name", NAME, "--onedir", "--windowed", "--noconfirm", "--clean",
        "--icon", str(icon), "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"),
        "--specpath", str(BUILD),
        "--collect-data", "customtkinter",
        "--collect-data", "pymorphy3", "--collect-data", "pymorphy3_dicts_ru",
        "--copy-metadata", "pymorphy3_dicts_ru", "--hidden-import", "pymorphy3_dicts_ru",
        "--copy-metadata", "spacy_legacy", "--copy-metadata", "spacy_loggers",
        "--collect-submodules", "spacy_legacy",
        "--hidden-import", "spacy.lang.ru", "--hidden-import", "spacy.lang.en",
        "--hidden-import", "spacy.lang.en.stop_words",
        "--hidden-import", "win32com.client", "--hidden-import", "pythoncom", "--hidden-import", "pywintypes",
    ]
    for model in MODELS:
        args += ["--add-data", f"{model_dir(model)}{os.pathsep}models/{model}"]
    return args

def find_iscc() -> Path | None:
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    return next((p for p in ISCC_PLACES if p.is_file()), None)

def build_inside() -> None:
    import PyInstaller.__main__

    BUILD.mkdir(exist_ok=True)
    icon = BUILD / f"{NAME}.ico"
    make_icon(icon)
    entry = BUILD / "pdmask_gui.py"
    entry.write_text("from pdmask.gui import main\n\nmain()\n", encoding="utf-8")
    PyInstaller.__main__.run(pyinstaller_args(icon, entry))
    print(f"Программа собрана: {DIST / NAME}")
    iscc = find_iscc()
    if iscc is None:
        print("Inno Setup не найден, установщик не собран. Установите: winget install -e --id JRSoftware.InnoSetup")
        return
    run(iscc, f"/DAppVersion={version()}", f"/DIconFile={icon}", ROOT / "installer.iss")
    print(f"Установщик собран: {DIST}")

def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)
    if INSIDE in sys.argv:
        build_inside()
        return
    prepare_venv()
    run(venv_python(), Path(__file__).resolve(), INSIDE)

if __name__ == "__main__":
    main()
