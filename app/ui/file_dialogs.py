"""OSYN file picker: existing Files model, paginated, no native desktop bars."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fnmatch import fnmatch
import tkinter as tk
from tkinter import ttk

from app.filesystem.explorer import FileExplorer
from app.ui.virtual_keyboard import TouchInputDialog, _fit_dialog


class FilePicker:
    PAGE_SIZE = 6

    def __init__(self, parent, *, title="Choisir un fichier", initialdir=None,
                 initialfile="", save=False, defaultextension="", filetypes=(), **_options):
        self.dialog = tk.Toplevel(parent)
        self.dialog.title(title)
        self.dialog._osyn_on_close = self.close
        self.dialog.transient(parent.winfo_toplevel())
        self.dialog.configure(background="#0B1016")
        self.dialog.grab_set()
        self.result = ""
        self.current = Path(initialdir or Path.home())
        self.name = initialfile
        self.save = save
        self.extension = defaultextension
        self.filetypes = tuple(filetypes)
        self.type_index = 0
        self._all_rows = ()
        self.rows = ()
        self.truncated = False
        self.offset = 0
        self.closed = False
        self.pending = None
        self._poll_handle = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="osyn-picker")
        self.dialog.columnconfigure(0, weight=1)
        self.dialog.rowconfigure(2, weight=1)
        ttk.Label(self.dialog, text=title, style="ScreenTitle.TLabel").grid(row=0, column=0, sticky="w", padx=22, pady=12)
        self.message = ttk.Label(self.dialog, style="ScreenMeta.TLabel", wraplength=830)
        self.message.grid(row=1, column=0, sticky="ew", padx=22)
        self.body = ttk.Frame(self.dialog, style="Root.TFrame")
        self.body.grid(row=2, column=0, sticky="nsew", padx=22, pady=8)
        self.body.columnconfigure(0, weight=1)
        controls = ttk.Frame(self.dialog, style="Root.TFrame")
        controls.grid(row=3, column=0, sticky="ew", padx=22, pady=6)
        self._page_buttons = {}
        for label, command in (("Dossier parent", lambda: self.load(self.current.parent)),
                               ("Emplacement…", self.location), ("‹", lambda: self.page(-1)),
                               ("›", lambda: self.page(1)), ("Annuler", self.close)):
            button = ttk.Button(controls, text=label, command=command, style="Touch.TButton")
            button.pack(side="left", padx=(0, 7))
            if label in {"‹", "›"}:
                self._page_buttons[label] = button
        if save:
            ttk.Button(controls, text="Enregistrer…", command=self.save_name, style="Accent.TButton").pack(side="right")
        if self.filetypes:
            self.type_button = ttk.Button(self.dialog, text="Type : " + self.filetypes[0][0] + "  ›",
                                           command=self.next_type, style="Touch.TButton")
            self.type_button.grid(row=4, column=0, sticky="ew", padx=22, pady=(0,8))
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)
        _fit_dialog(self.dialog, 940, 570)
        self.load(self.current)

    def _work(self, function, done):
        if self.closed or self.pending is not None:
            return
        self.message.configure(text="Chargement…")
        self.pending = self.executor.submit(function)
        def poll():
            self._poll_handle = None
            if self.closed:
                return
            if not self.pending.done():
                self._poll_handle = self.dialog.after(60, poll)
                return
            future, self.pending = self.pending, None
            try:
                done(future.result())
            except Exception as error:
                self.message.configure(text=str(error))
        self._poll_handle = self.dialog.after(60, poll)

    def load(self, path):
        def read():
            explorer = FileExplorer(max_entries=2000)
            return explorer.open_directory(path)
        def done(view):
            if view.error:
                raise ValueError(view.error)
            self.current, self._all_rows, self.offset = view.current, view.entries, 0
            self.truncated = view.truncated
            self.filter_rows()
        self._work(read, done)

    def filter_rows(self):
        patterns=self.filetypes[self.type_index][1] if self.filetypes else "*"
        patterns=patterns.split() if isinstance(patterns,str) else patterns
        self.rows=tuple(row for row in self._all_rows if row.can_open_directory or any(fnmatch(row.name.casefold(), p.casefold()) for p in patterns))
        self.offset=0
        self.render()

    def next_type(self):
        self.type_index=(self.type_index+1)%len(self.filetypes)
        label, patterns=self.filetypes[self.type_index]
        first=patterns.split()[0] if isinstance(patterns,str) else patterns[0]
        if self.save and first.startswith("*.") and "*" not in first[2:]:
            self.extension=first[1:]
        self.type_button.configure(text="Type : "+label+"  ›")
        self.filter_rows()

    def render(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.message.configure(text=str(self.current) + (" · Liste limitée : utilisez Emplacement pour un chemin précis." if self.truncated else ""))
        self._page_buttons["‹"].state(("!disabled",) if self.offset else ("disabled",))
        self._page_buttons["›"].state(("!disabled",) if self.offset+self.PAGE_SIZE < len(self.rows) else ("disabled",))
        for index, row in enumerate(self.rows[self.offset:self.offset + self.PAGE_SIZE]):
            label = ("Dossier · " if row.can_open_directory else "") + row.name
            button = ttk.Button(self.body, text=label[:105], style="Touch.TButton",
                                command=lambda value=row: self.load(value.path) if value.can_open_directory else self.choose(value.path))
            button.grid(row=index, column=0, sticky="ew", pady=3)

    def page(self, direction):
        self.offset = max(0, min(max(0, (len(self.rows)-1)//self.PAGE_SIZE*self.PAGE_SIZE), self.offset + direction*self.PAGE_SIZE))
        self.render()

    def location(self):
        value = TouchInputDialog.ask(self.dialog, "Emplacement", initial=str(self.current), max_length=2048)
        if value:
            path = Path(value).expanduser()
            self._work(lambda: path.is_dir(), lambda directory: self.load(path) if directory else self.choose(path))
        if not self.closed:
            self.dialog.grab_set()

    def save_name(self):
        name = TouchInputDialog.ask(self.dialog, "Nom du fichier", initial=self.name, max_length=200)
        if name:
            if Path(name).name != name or name in {".", ".."}:
                self.message.configure(text="Saisissez un nom simple ; choisissez le dossier avec Emplacement.")
            else:
                self.choose(self.current / name)
        if not self.closed:
            self.dialog.grab_set()

    def choose(self, path):
        if self.save and self.extension and not path.suffix:
            path = path.with_suffix(self.extension)
        def validate():
            if self.save:
                if not path.parent.is_dir() or path.is_dir():
                    raise ValueError("Dossier de destination indisponible")
            elif not path.is_file():
                raise ValueError("Fichier indisponible")
            return str(path)
        def done(value):
            self.result = value
            self.close()
        self._work(validate, done)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self._poll_handle is not None:
            self.dialog.after_cancel(self._poll_handle)
            self._poll_handle = None
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.dialog.destroy()


def _ask(save, **options):
    parent = options.pop("parent", None) or tk._default_root
    picker = FilePicker(parent, save=save, **options)
    picker.dialog.wait_window()
    return picker.result


def askopenfilename(**options):
    return _ask(False, **options)


def asksaveasfilename(**options):
    return _ask(True, **options)
