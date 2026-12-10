from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from .categories import CATEGORY_ORDER, CATEGORY_TITLES, format_counts, parse_categories
from .detector import Detector, ModelNotFoundError
from .masking import MODES, Masker, parse_mode
from .pipeline import FileResult, display_path, process_path

EXIT_OK = 0
EXIT_FAILED = 1

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode=None,
    help="Маскирование персональных данных (Казахстан) в DOCX, XLSX, PPTX, CSV, TXT, DOC, XLS, PPT.",
)

def load_detector() -> Detector:
    return Detector()

def make_reporter(source_root: Path, output_root: Path) -> Callable[[FileResult], None]:
    def report(result: FileResult) -> None:
        source = display_path(result.source, source_root)
        if result.ok:
            output = display_path(result.output, output_root)
            typer.echo(f"[OK] {source} -> {output} ({format_counts(result.counts)})")
        else:
            typer.secho(f"[ОШИБКА] {source}: {result.error}", fg=typer.colors.RED, err=True)

    return report

def _checked(parse: Callable[[str], object], value: str):
    try:
        return parse(value)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

@app.command()
def main(
    path: Annotated[Path, typer.Argument(exists=True, metavar="ПУТЬ", help="Файл или папка (папки обходятся рекурсивно).")],
    output: Annotated[Path | None, typer.Option(
        "--output", "-o", file_okay=False, help="Папка для результатов. По умолчанию — рядом с исходными файлами.",
    )] = None,
    types: Annotated[str, typer.Option(
        "--types", "-t", help=f"Категории через запятую: {','.join(CATEGORY_ORDER)} или all.",
    )] = "all",
    mode: Annotated[str, typer.Option(
        "--mode", "-m", help=f"Способ замены: {', '.join(MODES)}.",
    )] = "stars",
) -> None:
    categories = _checked(parse_categories, types)
    replace_mode = _checked(parse_mode, mode)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    typer.echo("Загрузка модели...", err=True)
    try:
        detector = load_detector()
    except ModelNotFoundError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(EXIT_FAILED) from error
    masker = Masker(detector, categories, replace_mode)
    source_root = path if path.is_dir() else path.parent
    output_root = output if output is not None else source_root
    selected = ", ".join(CATEGORY_TITLES[c] for c in CATEGORY_ORDER if c in categories)
    typer.echo(f"Категории: {selected}. Режим: {replace_mode}.", err=True)
    typer.echo(f"Результаты: {output_root}", err=True)
    results = process_path(path, masker, output, on_result=make_reporter(source_root, output_root))
    if not results:
        typer.secho("Поддерживаемые файлы не найдены.", fg=typer.colors.YELLOW, err=True)
        raise typer.Exit(EXIT_FAILED)
    failed = sum(1 for r in results if not r.ok)
    total = sum((r.counts for r in results), Counter())
    typer.echo(f"Файлов: {len(results)}, с ошибками: {failed}. Замены — {format_counts(total)}.")
    raise typer.Exit(EXIT_FAILED if failed else EXIT_OK)
