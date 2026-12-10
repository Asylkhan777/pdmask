from __future__ import annotations

import os
import queue
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image, ImageDraw

from .categories import ADDRESS, CARDS, CONTACTS, FIO, ID_DOC, IIN, format_counts
from .detector import Detector, ModelNotFoundError
from .masking import PARTIAL, STARS, TAG, Masker
from .pipeline import SUPPORTED, FileResult, display_path, iter_input_files, output_name, process_path

BG = "#ECE9D8"
FIELD = "#FFFFFF"
BORDER = "#A7A28F"
TEXT = "#000000"
TEXT_MUTED = "#5C5A50"
BUTTON = "#F5F3EA"
BUTTON_BORDER = "#8B8775"
BUTTON_HOVER = "#E2DECD"
ACCENT = "#316AC5"
ERROR = "#A61B1B"
SELECTED_TEXT = "#FFFFFF"

FONT_FAMILY = "Segoe UI"
FONT_SIZE = 13
PAD = 10
BUTTON_HEIGHT = 26
MARK_SIZE = 14
LIST_ROWS = 4
TITLE = "Маскирование персональных данных"

CATEGORY_LABELS = (
    (FIO, "ФИО"),
    (IIN, "ИИН"),
    (CONTACTS, "Телефоны и email"),
    (ADDRESS, "Адреса"),
    (ID_DOC, "Удостоверения и паспорта"),
    (CARDS, "Номера карт"),
)
MODE_LABELS = (
    (STARS, "Звёздочки", "Муратов → *******"),
    (TAG, "Теги", "Муратов → [ФИО]"),
    (PARTIAL, "Частично", "ИИН → ********1234"),
)
NEARBY = "nearby"
FOLDER = "folder"

class _Cancelled(Exception):
    pass

def draw_icon(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    s = size / 16
    left, top, right, bottom = round(2 * s), 0, size - round(2 * s) - 1, size - 1
    fold = round(4 * s)
    outline = [(left, top), (right - fold, top), (right, top + fold), (right, bottom), (left, bottom)]
    draw.polygon(outline, fill=FIELD, outline="#3C3A33")
    draw.line([(right - fold, top), (right - fold, top + fold), (right, top + fold)], fill="#3C3A33")
    bar = max(1, round(1.5 * s))
    for row, width in ((5, 8), (8, 8), (11, 5)):
        y = round(row * s)
        draw.rectangle([left + round(2 * s), y, left + round((2 + width) * s) - 1, y + bar - 1], fill=TEXT)
    return image

def target_dir(source: Path, out_dir: Path | None, used: set[Path]) -> Path | None:
    if out_dir is None or not source.is_dir():
        return out_dir
    base = out_dir / source.name
    target, number = base, 2
    while target in used:
        target, number = base.with_name(f"{base.name} ({number})"), number + 1
    used.add(target)
    return target

class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__(fg_color=BG)
        self.title(TITLE)
        self.geometry("780x640")
        self.font = ctk.CTkFont(family=FONT_FAMILY, size=FONT_SIZE)
        self.bold = ctk.CTkFont(family=FONT_FAMILY, size=FONT_SIZE, weight="bold")
        self.sources: list[Path] = []
        self.detector: Detector | None = None
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.closing = False
        self.errors: dict[str, str] = {}
        self.result_dir: Path | None = None
        self.total = self.done = self.failed = 0
        self.crash: str | None = None
        self.final_status = ""
        self.categories = {key: tk.BooleanVar(value=True) for key, _ in CATEGORY_LABELS}
        self.mode = tk.StringVar(value=STARS)
        self.place = tk.StringVar(value=NEARBY)
        self.out_dir = tk.StringVar()
        self._set_icon()
        self._style_tree()
        self._build()
        self.update_idletasks()
        scale = ctk.ScalingTracker.get_window_scaling(self)
        self.minsize(round(self.winfo_reqwidth() / scale), round(self.winfo_reqheight() / scale))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._set_status("Загрузка моделей…")
        self._refresh()
        threading.Thread(target=self._load_models, daemon=True).start()
        self.after(100, self._poll)

    def _set_icon(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdmask-") as tmp:
            path = Path(tmp) / "icon.ico"
            draw_icon(32).save(path, sizes=[(16, 16), (32, 32)], append_images=[draw_icon(16)])
            self.iconbitmap(str(path))

    def _px(self, value: float) -> int:
        return round(value * ctk.ScalingTracker.get_widget_scaling(self))

    def _style_tree(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        font = (FONT_FAMILY, -self._px(FONT_SIZE))
        style.configure(
            "Pd.Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT,
            font=font, rowheight=self._px(22), borderwidth=0, relief="flat",
        )
        style.map("Pd.Treeview", background=[("selected", ACCENT)], foreground=[("selected", SELECTED_TEXT)])
        style.layout("Pd.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure(
            "Pd.Treeview.Heading", background=BUTTON, foreground=TEXT, font=font, relief="flat",
            bordercolor=BORDER, lightcolor=BUTTON, darkcolor=BORDER, padding=(self._px(4), self._px(2)),
        )
        style.map("Pd.Treeview.Heading", background=[("active", BUTTON_HOVER)])

    def _button(self, master, text: str, command, bold: bool = False) -> ctk.CTkButton:
        font = self.bold if bold else self.font
        return ctk.CTkButton(
            master, text=text, command=command, font=font, width=font.measure(text) + 24,
            height=BUTTON_HEIGHT, corner_radius=0, border_width=1, border_color=BUTTON_BORDER,
            fg_color=BUTTON, hover_color=BUTTON_HOVER, text_color=TEXT, text_color_disabled=BORDER,
        )

    def _label(self, master, text: str = "", bold: bool = False, color: str = TEXT) -> ctk.CTkLabel:
        return ctk.CTkLabel(
            master, text=text, font=self.bold if bold else self.font, text_color=color,
            fg_color="transparent", anchor="w", justify="left", height=BUTTON_HEIGHT - 4,
        )

    def _checkbox(self, master, text: str, variable: tk.BooleanVar) -> ctk.CTkCheckBox:
        return ctk.CTkCheckBox(
            master, text=text, variable=variable, command=self._refresh, font=self.font,
            checkbox_width=MARK_SIZE, checkbox_height=MARK_SIZE, corner_radius=0, border_width=1,
            fg_color=ACCENT, border_color=BUTTON_BORDER, checkmark_color=SELECTED_TEXT, hover=False,
            text_color=TEXT, text_color_disabled=BORDER, height=BUTTON_HEIGHT - 4,
        )

    def _radio(self, master, text: str, variable: tk.StringVar, value: str, command=None) -> ctk.CTkRadioButton:
        return ctk.CTkRadioButton(
            master, text=text, variable=variable, value=value, command=command or self._refresh,
            font=self.font, radiobutton_width=MARK_SIZE, radiobutton_height=MARK_SIZE,
            corner_radius=MARK_SIZE // 2, border_width_unchecked=1, border_width_checked=4,
            fg_color=ACCENT, border_color=BUTTON_BORDER, hover=False,
            text_color=TEXT, text_color_disabled=BORDER, height=BUTTON_HEIGHT,
        )

    def _scrollbar(self, master, command) -> ctk.CTkScrollbar:
        return ctk.CTkScrollbar(
            master, command=command, width=14, height=BUTTON_HEIGHT, corner_radius=0, border_spacing=2,
            fg_color=FIELD, button_color=BORDER, button_hover_color=BUTTON_BORDER,
        )

    def _autohide(self, bar: ctk.CTkScrollbar):
        def update(first: str, last: str) -> None:
            if float(first) <= 0 and float(last) >= 1:
                bar.grid_remove()
            else:
                bar.grid()
            bar.set(first, last)

        return update

    def _boxed(self, master) -> tk.Frame:
        frame = tk.Frame(master, bg=FIELD, highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        return frame

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)
        row = {"sticky": "ew", "padx": PAD}

        self._label(self, "Файлы", bold=True).grid(row=0, column=0, pady=(PAD, 2), **row)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, **row)
        bar.grid_columnconfigure(3, weight=1)
        self.add_files = self._button(bar, "Выбрать файлы…", self._choose_files)
        self.add_folder = self._button(bar, "Выбрать папку…", self._choose_folder)
        self.clear = self._button(bar, "Очистить", self._clear)
        for column, widget in enumerate((self.add_files, self.add_folder, self.clear)):
            widget.grid(row=0, column=column, padx=(0, 6))
        self.selected = self._label(bar)
        self.selected.grid(row=0, column=4, sticky="e")

        box = self._boxed(self)
        box.grid(row=2, column=0, pady=(6, 0), **row)
        self.files = tk.Listbox(
            box, height=LIST_ROWS, font=(FONT_FAMILY, -self._px(FONT_SIZE)), bg=FIELD, fg=TEXT,
            disabledforeground=BORDER, selectbackground=ACCENT, selectforeground=SELECTED_TEXT,
            relief="flat", borderwidth=0, highlightthickness=0, activestyle="none",
        )
        self.files.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=2)
        files_scroll = self._scrollbar(box, self.files.yview)
        files_scroll.grid(row=0, column=1, sticky="ns")
        self.files.configure(yscrollcommand=self._autohide(files_scroll))

        options = ctk.CTkFrame(self, fg_color="transparent")
        options.grid(row=3, column=0, pady=(PAD, 0), **row)
        options.grid_columnconfigure(1, weight=1)
        what = ctk.CTkFrame(options, fg_color="transparent")
        what.grid(row=0, column=0, sticky="nw", padx=(0, 4 * PAD))
        self._label(what, "Что скрыть", bold=True).grid(row=0, column=0, sticky="w", pady=(0, 2))
        self.checks = [self._checkbox(what, text, self.categories[key]) for key, text in CATEGORY_LABELS]
        for index, check in enumerate(self.checks, start=1):
            check.grid(row=index, column=0, sticky="w", pady=1)

        how = ctk.CTkFrame(options, fg_color="transparent")
        how.grid(row=0, column=1, sticky="nwe")
        how.grid_columnconfigure(2, weight=1)
        self._label(how, "Как скрыть", bold=True).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 2))
        self.modes = []
        for index, (value, text, example) in enumerate(MODE_LABELS, start=1):
            radio = self._radio(how, text, self.mode, value)
            radio.grid(row=index, column=0, sticky="w")
            self._label(how, example, color=TEXT_MUTED).grid(row=index, column=1, sticky="w", padx=(PAD, 0))
            self.modes.append(radio)
        self._label(how, "Куда сохранить", bold=True).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(PAD, 2),
        )
        self.nearby = self._radio(how, "Рядом с исходными файлами", self.place, NEARBY)
        self.nearby.grid(row=5, column=0, columnspan=3, sticky="w")
        folder_row = ctk.CTkFrame(how, fg_color="transparent")
        folder_row.grid(row=6, column=0, columnspan=3, sticky="ew")
        folder_row.grid_columnconfigure(1, weight=1)
        self.to_folder = self._radio(folder_row, "В папку:", self.place, FOLDER, self._on_folder_mode)
        self.to_folder.grid(row=0, column=0, sticky="w")
        self.folder_entry = ctk.CTkEntry(
            folder_row, textvariable=self.out_dir, font=self.font, height=BUTTON_HEIGHT, corner_radius=0,
            border_width=1, border_color=BORDER, fg_color=FIELD, text_color=TEXT, width=160,
        )
        self.folder_entry.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self.change = self._button(folder_row, "Изменить…", self._change_folder)
        self.change.grid(row=0, column=2)
        self.out_dir.trace_add("write", lambda *_: self._refresh())

        action = ctk.CTkFrame(self, fg_color="transparent")
        action.grid(row=4, column=0, pady=(PAD + 4, 0), **row)
        action.grid_columnconfigure(1, weight=1)
        self.run = self._button(action, "Замаскировать", self._start, bold=True)
        self.run.grid(row=0, column=0, padx=(0, PAD))
        self.progress = ctk.CTkProgressBar(
            action, height=MARK_SIZE, corner_radius=0, border_width=1, border_color=BORDER,
            fg_color=FIELD, progress_color=ACCENT,
        )
        self.progress.set(0)
        self.progress.grid(row=0, column=1, sticky="ew")
        self.counter = self._label(action)
        self.counter.grid(row=0, column=2, sticky="e", padx=(PAD, 0))
        self.counter.configure(width=self.font.measure("Обработано 9999 из 9999"))

        box = self._boxed(self)
        box.grid(row=5, column=0, sticky="nsew", padx=PAD, pady=(PAD, 0))
        self.table = ttk.Treeview(
            box, columns=("file", "result", "output"), show="headings", style="Pd.Treeview",
            selectmode="browse", height=4,
        )
        for column, text, width in (("file", "Файл", 220), ("result", "Результат", 260), ("output", "Сохранён как", 220)):
            self.table.heading(column, text=text, anchor="w")
            self.table.column(column, width=self._px(width), minwidth=self._px(80), anchor="w", stretch=True)
        self.table.tag_configure("error", foreground=ERROR)
        self.table.grid(row=0, column=0, sticky="nsew")
        table_scroll = self._scrollbar(box, self.table.yview)
        table_scroll.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=self._autohide(table_scroll))
        self.table.bind("<<TreeviewSelect>>", self._on_select)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=6, column=0, pady=PAD, **row)
        footer.grid_columnconfigure(0, weight=1)
        self.status = self._label(footer)
        self.status.grid(row=0, column=0, sticky="ew", padx=(0, PAD))
        self.open = self._button(footer, "Открыть папку с результатами", self._open_results)
        self.open.grid(row=0, column=1, sticky="e")
        footer.bind("<Configure>", self._wrap_status)
        self.open.configure(state="disabled")

    def _wrap_status(self, event: tk.Event) -> None:
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        free = event.width - self.open.winfo_width() - self._px(PAD)
        self.status.configure(wraplength=max(round(free / scale) - 4, 100))

    def _set_status(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, text_color=ERROR if error else TEXT)

    def _busy(self) -> bool:
        return self.worker is not None

    def _refresh(self) -> None:
        idle = "disabled" if self._busy() else "normal"
        for widget in (self.add_files, self.add_folder, self.clear, *self.checks, *self.modes, self.nearby, self.to_folder):
            widget.configure(state=idle)
        folder_state = "normal" if not self._busy() and self.place.get() == FOLDER else "disabled"
        self.folder_entry.configure(state=folder_state, text_color=TEXT if folder_state == "normal" else BORDER)
        self.change.configure(state=idle)
        self.files.configure(state=idle)
        ready = (
            self.detector is not None
            and not self._busy()
            and bool(self.sources)
            and any(var.get() for var in self.categories.values())
            and (self.place.get() == NEARBY or bool(self.out_dir.get().strip()))
        )
        self.run.configure(state="normal" if ready else "disabled")
        self.selected.configure(text=f"Выбрано: {len(self.sources)}")

    def _add_sources(self, paths: list[Path]) -> None:
        for path in paths:
            path = path.resolve()
            if path in self.sources or any(src in path.parents for src in self.sources):
                continue
            if path.is_file() and path.suffix.lower() not in SUPPORTED:
                continue
            if path.is_dir():
                self.sources = [src for src in self.sources if path not in src.parents]
            self.sources.append(path)
        self.files.delete(0, "end")
        for src in self.sources:
            self.files.insert("end", str(src))
        self._refresh()

    def _choose_files(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED))
        names = filedialog.askopenfilenames(
            parent=self, title="Выбор файлов",
            filetypes=[("Поддерживаемые файлы", patterns), ("Все файлы", "*.*")],
        )
        self._add_sources([Path(name) for name in names])

    def _choose_folder(self) -> None:
        name = filedialog.askdirectory(parent=self, title="Выбор папки", mustexist=True)
        if name:
            self._add_sources([Path(name)])

    def _clear(self) -> None:
        self.sources = []
        self.files.delete(0, "end")
        self._refresh()

    def _ask_out_dir(self) -> bool:
        name = filedialog.askdirectory(parent=self, title="Папка для результатов", initialdir=self.out_dir.get() or None)
        if name:
            self.out_dir.set(str(Path(name)))
        return bool(name)

    def _on_folder_mode(self) -> None:
        if not self.out_dir.get().strip() and not self._ask_out_dir():
            self.place.set(NEARBY)
        self._refresh()

    def _change_folder(self) -> None:
        if self._ask_out_dir():
            self.place.set(FOLDER)
        self._refresh()

    def _load_models(self) -> None:
        try:
            self.events.put(("ready", Detector()))
        except ModelNotFoundError as error:
            self.events.put(("fatal", str(error)))
        except Exception as error:
            self.events.put(("fatal", f"Не удалось загрузить модели ({type(error).__name__})."))

    def _start(self) -> None:
        categories = frozenset(key for key, var in self.categories.items() if var.get())
        out_dir = Path(self.out_dir.get().strip()) if self.place.get() == FOLDER else None
        masker = Masker(self.detector, categories, self.mode.get())
        first = self.sources[0]
        self.result_dir = out_dir or (first if first.is_dir() else first.parent)
        self.table.delete(*self.table.get_children())
        self.errors.clear()
        self.total = self.done = self.failed = 0
        self.crash = None
        self.final_status = ""
        self.progress.set(0)
        self.counter.configure(text="")
        self.open.configure(state="disabled")
        self._set_status("Подсчёт файлов…")
        self.cancel.clear()
        self.worker = threading.Thread(target=self._work, args=(list(self.sources), masker, out_dir))
        self.worker.start()
        self._refresh()

    def _work(self, sources: list[Path], masker: Masker, out_dir: Path | None) -> None:
        try:
            used: set[Path] = set()
            plan = [(src, target_dir(src, out_dir, used)) for src in sources]
            total = sum(
                1 for src, target in plan if src.exists()
                for _ in iter_input_files(src, target if src.is_dir() else None)
            )
            self.events.put(("total", total))
            saved: set[Path] = set()
            for src, target in plan:
                if self.cancel.is_set():
                    break
                self._work_source(src, target, masker, saved)
        except _Cancelled:
            pass
        except Exception as error:
            self.events.put(("crash", type(error).__name__))
        finally:
            self.events.put(("done", None))

    def _work_source(self, src: Path, target: Path | None, masker: Masker, saved: set[Path]) -> None:
        root = src.parent
        out_root = target.parent if target is not None and src.is_dir() else target or root

        def report(result: FileResult) -> None:
            output = display_path(result.output, out_root) if result.output else ""
            self.events.put(("result", display_path(result.source, root), result, output))
            if self.cancel.is_set():
                raise _Cancelled

        if not src.exists():
            report(FileResult(source=src, error="файл или папка не найдены"))
            return
        if src.is_file() and target is not None:
            planned = target / output_name(src)
            if planned in saved:
                report(FileResult(source=src, error="в папке результатов уже есть файл с таким именем из этого запуска"))
                return
            saved.add(planned)
        process_path(src, masker, target, on_result=report)

    def _poll(self) -> None:
        try:
            while True:
                self._handle(*self.events.get_nowait())
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _handle(self, kind: str, *payload) -> None:
        if kind == "ready":
            self.detector = payload[0]
            self._set_status("Выберите файлы или папку.")
        elif kind == "fatal":
            self._set_status(payload[0], error=True)
        elif kind == "total":
            self.total = payload[0]
            self._show_progress()
            self._set_status("Обработка…")
        elif kind == "result":
            self._add_row(*payload)
        elif kind == "crash":
            self.crash = payload[0]
        elif kind == "done":
            self._finish()
        self._refresh()

    def _add_row(self, source: str, result: FileResult, output: str) -> None:
        self.done += 1
        if result.ok:
            item = self.table.insert("", "end", values=(source, format_counts(result.counts), output))
        else:
            self.failed += 1
            message = result.error[:1].upper() + result.error[1:]
            item = self.table.insert("", "end", values=(source, message, ""), tags=("error",))
            self.errors[item] = f"{source}: {message}"
        self.table.see(item)
        self._show_progress()

    def _show_progress(self) -> None:
        self.progress.set(self.done / self.total if self.total else 1)
        self.counter.configure(text=f"Обработано {self.done} из {self.total}")

    def _finish(self) -> None:
        self.worker.join()
        self.worker = None
        if self.closing:
            self.destroy()
            return
        if self.crash:
            self.final_status = f"Обработка прервана из-за ошибки ({self.crash})."
        elif not self.done:
            self.final_status = "Поддерживаемые файлы не найдены."
        else:
            self.final_status = f"Готово. Файлов: {self.done}, с ошибками: {self.failed}"
        self._set_status(self.final_status, error=self.crash is not None)
        self.open.configure(state="normal" if self.result_dir and self.result_dir.exists() else "disabled")

    def _on_select(self, _event) -> None:
        selection = self.table.selection()
        if self._busy() or not self.final_status:
            return
        message = self.errors.get(selection[0]) if selection else None
        self._set_status(message or self.final_status, error=message is not None)

    def _open_results(self) -> None:
        if self.result_dir and self.result_dir.exists():
            os.startfile(self.result_dir)

    def _on_close(self) -> None:
        if not self._busy():
            self.destroy()
            return
        if messagebox.askyesno(TITLE, "Обработка ещё идёт. Остановить её и закрыть программу?", parent=self):
            self.closing = True
            self.cancel.set()
            self.withdraw()

def main() -> None:
    ctk.set_appearance_mode("light")
    App().mainloop()

if __name__ == "__main__":
    main()
