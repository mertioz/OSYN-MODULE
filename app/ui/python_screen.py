from __future__ import annotations

from app.ui.scrolling import bind_scroll

import shlex
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import messagebox, ttk

from app.python_runner.document import DocumentError, PythonDocument
from app.python_runner.runner import (
    ExecutionSnapshot,
    ExecutionState,
    PythonRunner,
    RunnerError,
)
from app.ui.components import StatusBadge
from app.ui import file_dialogs
from app.ui.design import ACCENT, MUTED, RED, SURFACE_ALT
from app.ui.viewmodels import UISnapshot
from app.ui.virtual_keyboard import KeyboardSpec, TouchInputDialog


@dataclass(frozen=True, slots=True)
class PythonWorkspaceLayout:
    width: int
    content_height: int
    editor_width: int
    console_width: int
    workspace_height: int

    @property
    def usable(self) -> bool:
        return (
            self.editor_width >= 520
            and self.console_width >= 340
            and self.workspace_height >= 200
        )


@dataclass(frozen=True, slots=True)
class ExecutionControls:
    run_enabled: bool
    stop_enabled: bool


@dataclass(frozen=True, slots=True)
class PythonUIState:
    file_tools_open: bool = False
    advanced_open: bool = False

    def toggle_files(self) -> PythonUIState:
        return PythonUIState(not self.file_tools_open, False)

    def toggle_advanced(self) -> PythonUIState:
        return PythonUIState(False, not self.advanced_open)


def python_workspace_layout(
    width: int = 1024, content_height: int = 434
) -> PythonWorkspaceLayout:
    if width < 1 or content_height < 1:
        raise ValueError("dimensions Python invalides")
    available_width = max(0, width - 40)
    editor_width = available_width * 3 // 5
    return PythonWorkspaceLayout(
        width=width,
        content_height=content_height,
        editor_width=editor_width,
        console_width=available_width - editor_width,
        workspace_height=max(0, content_height - 112),
    )


def execution_controls(state: ExecutionState) -> ExecutionControls:
    active = state in {ExecutionState.RUNNING, ExecutionState.STOPPING}
    return ExecutionControls(
        run_enabled=not active,
        stop_enabled=state is ExecutionState.RUNNING,
    )


class _LineNumbers(tk.Canvas):
    def __init__(self, parent, editor: tk.Text) -> None:
        super().__init__(
            parent,
            width=42,
            background=SURFACE_ALT,
            highlightthickness=0,
            borderwidth=0,
        )
        self.editor = editor

    def redraw(self, _event=None) -> None:
        self.delete("all")
        index = self.editor.index("@0,0")
        while True:
            details = self.editor.dlineinfo(index)
            if details is None:
                break
            y = details[1]
            line = index.split(".", 1)[0]
            self.create_text(
                36,
                y,
                anchor="ne",
                text=line,
                fill=MUTED,
                font=("TkFixedFont", 9),
            )
            index = self.editor.index(f"{index}+1line")


class PythonScreen(ttk.Frame):
    """Touch-oriented editor and console; no script runs in the Tk process."""

    CONSOLE_LIMIT_CHARS = 280_000

    def __init__(self, parent, runner: PythonRunner) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(16, 5, 16, 8))
        self.runner = runner
        self.document = PythonDocument()
        self._poll_handle: str | None = None
        self._line_handle: str | None = None
        self._loading_editor = False
        self._last_execution_id: str | None = None
        self._autoscroll = tk.BooleanVar(value=True)
        self._cwd = tk.StringVar(value=self.runner.settings.working_directory or "")
        self._arguments = tk.StringVar()
        self._ui_state = PythonUIState()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._build_toolbar()
        self._build_metadata()
        self._build_run_options()
        self._build_workspace()
        self._load_editor_text("")
        self._set_execution_state(None)
        self._poll_handle = self.after(60, self._poll_runner)

    def render(self, _snapshot: UISnapshot) -> None:
        return

    def open_path(self, path: str | Path) -> bool:
        if not self._confirm_replace_document():
            return False
        try:
            self.document.open(path)
        except DocumentError as exc:
            self._show_error("Ouverture impossible", exc)
            return False
        self._load_editor_text(self.document.text)
        self._message.configure(
            text=(
                "Ouvert en lecture seule"
                if self.document.read_only
                else "Script ouvert · aucune exécution automatique"
            )
        )
        return True

    def confirm_close(self) -> bool:
        return self._confirm_replace_document()

    def close(self) -> None:
        if self._poll_handle is not None:
            try:
                self.after_cancel(self._poll_handle)
            except tk.TclError:
                pass
            self._poll_handle = None
        if self._line_handle is not None:
            try:
                self.after_cancel(self._line_handle)
            except tk.TclError:
                pass
            self._line_handle = None
        self.runner.close()

    def _build_toolbar(self) -> None:
        toolbar = ttk.Frame(self, style="Root.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        toolbar.columnconfigure(6, weight=1)
        for index, (label, command) in enumerate((("Nouveau", self._new_document), ("Ouvrir", self._open_document))):
            ttk.Button(toolbar, text=label, style="Touch.TButton", command=command).grid(row=0, column=index, padx=(0, 6))
        self._run_button = ttk.Button(toolbar, text="▶ Exécuter", style="Accent.TButton", command=self._run_script)
        self._run_button.grid(row=0, column=2, padx=(8, 6))
        self._stop_button = ttk.Button(toolbar, text="Stop", style="Touch.TButton", command=self._stop_script)
        self._stop_button.grid(row=0, column=3, padx=(0, 12))
        ttk.Button(toolbar, text="Enregistrer", style="Touch.TButton", command=self._save_document).grid(row=0, column=4, padx=(0, 6))
        self._files_button = ttk.Button(toolbar, text="Plus…", style="Touch.TButton", command=self._toggle_file_tools)
        self._files_button.grid(row=0, column=5)

    def _build_metadata(self) -> None:
        metadata = ttk.Frame(self, style="Root.TFrame")
        metadata.grid(row=1, column=0, sticky="ew", pady=(0, 3))
        metadata.columnconfigure(0, weight=1)
        self._path = ttk.Label(metadata, style="ScreenMeta.TLabel", anchor="w")
        self._path.grid(row=0, column=0, sticky="ew")
        self._message = ttk.Label(metadata, style="ScreenMeta.TLabel", anchor="e")
        self._message.grid(row=0, column=1, sticky="e", padx=(10, 8))
        self._state = StatusBadge(metadata, "READY")
        self._state.grid(row=0, column=2, sticky="e")

    def _build_run_options(self) -> None:
        disclosure = ttk.Frame(self, style="Root.TFrame")
        disclosure.grid(row=2, column=0, sticky="ew", pady=(0, 5))
        disclosure.columnconfigure(0, weight=1)
        self._file_options = ttk.Frame(disclosure, style="Surface.TFrame", padding=(8, 5))
        self._file_options.grid(row=0, column=0, sticky="ew")
        for index, (label, command) in enumerate(
            (
                ("Effacer le résultat", self._clear_console),
                ("Enregistrer sous…", self._save_as),
            )
        ):
            ttk.Button(
                self._file_options,
                text=label,
                style="Touch.TButton",
                command=command,
            ).pack(side="left", padx=(0, 5))
        self._advanced_button = ttk.Button(self._file_options, text="Options avancées", style="Touch.TButton", command=self._toggle_advanced)
        self._advanced_button.pack(side="left", padx=6)
        self._file_options.grid_remove()
        options = ttk.Frame(disclosure, style="Surface.TFrame", padding=(8, 5))
        self._advanced_options = options
        options.grid(row=0, column=0, sticky="ew")
        options.columnconfigure(1, weight=3)
        options.columnconfigure(3, weight=2)
        ttk.Label(options, text="Arguments", style="ScreenMeta.TLabel").grid(
            row=0, column=0, padx=(0, 5)
        )
        self._arguments_entry = ttk.Entry(
            options, textvariable=self._arguments, font=("TkFixedFont", 9)
        )
        self._arguments_entry.grid(
            row=0, column=1, sticky="ew", ipady=4, padx=(0, 10)
        )
        ttk.Label(options, text="Dossier", style="ScreenMeta.TLabel").grid(
            row=0, column=2, padx=(0, 5)
        )
        self._cwd_entry = ttk.Entry(
            options, textvariable=self._cwd, font=("TkFixedFont", 9)
        )
        self._cwd_entry.grid(
            row=0, column=3, sticky="ew", ipady=4, padx=(0, 6)
        )
        ttk.Button(
            options, text="…", width=3, style="Touch.TButton", command=self._choose_cwd
        ).grid(row=0, column=4)
        limits = self.runner.settings
        ttk.Label(
            options,
            text=(
                f"Timeout {limits.timeout_seconds:g}s · CPU {limits.cpu_time_seconds or '—'}s · "
                f"RAM {limits.memory_limit_mb or '—'} Mio · processus {limits.process_limit or '—'} · "
                f"descripteurs {limits.file_descriptor_limit or '—'}"
            ),
            style="Muted.Surface.TLabel",
        ).grid(row=1, column=0, columnspan=5, sticky="w", pady=(5, 0))
        self._advanced_options.grid_remove()

    def _build_workspace(self) -> None:
        workspace = ttk.Panedwindow(self, orient="horizontal", style="OSYN.TPanedwindow")
        workspace.grid(row=3, column=0, sticky="nsew")
        editor_panel = ttk.Frame(workspace, style="Code.TFrame", padding=(1, 1))
        editor_panel.rowconfigure(1, weight=1)
        heading = ttk.Label(editor_panel, text="Code", style="CardTitle.TLabel")
        heading.grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=5)
        editor_panel.columnconfigure(1, weight=1)
        self._editor = tk.Text(
            editor_panel,
            undo=True,
            maxundo=100,
            autoseparators=True,
            wrap="word",
            tabs=("2c",),
            relief="flat",
            highlightthickness=1,
            font=("TkFixedFont", 10),
            padx=8,
            pady=7,
        )
        self._line_numbers = _LineNumbers(editor_panel, self._editor)
        self._editor.configure(yscrollcommand=self._editor_scrolled)
        bind_scroll(self._editor)
        self._line_numbers.grid(row=1, column=0, sticky="ns")
        self._editor.grid(row=1, column=1, sticky="nsew")
        self._placeholder = tk.Label(self._editor, text='Écrivez votre code ici…\n\nPar exemple : print("Bonjour !")', foreground=MUTED, background=SURFACE_ALT, justify="left", font=("TkFixedFont", 10))
        for surface in (heading, editor_panel, self._line_numbers, self._placeholder):
            surface.bind("<Button-1>", self._focus_editor, add="+")
        self._editor.bind("<<Modified>>", self._editor_modified)
        self._editor.bind("<Configure>", self._schedule_line_numbers)
        self._editor.bind("<KeyRelease>", self._schedule_line_numbers)
        self._editor.bind("<Tab>", self._insert_spaces)
        try:
            self._editor.bind("<ISO_Left_Tab>", self._unindent)
        except tk.TclError:
            pass  # Some Windows Tk builds only expose Shift-Tab.
        self._editor.bind("<Shift-Tab>", self._unindent)
        self._editor.bind("<Return>", self._newline_with_indent)
        self._editor.bind("<Control-s>", lambda _event: self._shortcut(self._save_document))
        self._editor.bind("<Control-o>", lambda _event: self._shortcut(self._open_document))
        self._editor.bind("<Control-n>", lambda _event: self._shortcut(self._new_document))
        self._editor.bind("<Control-a>", self._select_all)

        right = ttk.Frame(workspace, style="Root.TFrame")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        notebook = ttk.Notebook(right, style="OSYN.TNotebook")
        notebook.grid(row=0, column=0, sticky="nsew")
        console_panel = ttk.Frame(notebook, style="Card.TFrame", padding=(5, 5))
        console_panel.rowconfigure(2, weight=1)
        console_panel.columnconfigure(0, weight=1)
        self._execution_meta = ttk.Label(
            console_panel, text="Prêt", style="CardMeta.TLabel", anchor="w"
        )
        self._execution_meta.grid(row=0, column=0, sticky="ew")
        self._command = ttk.Label(
            console_panel,
            text="",
            style="CardMeta.TLabel",
            anchor="w",
            wraplength=370,
        )
        self._command.grid(row=1, column=0, sticky="ew", pady=(2, 4))
        self._command.grid_remove()
        console_frame = ttk.Frame(console_panel, style="Card.TFrame")
        console_frame.grid(row=2, column=0, sticky="nsew")
        console_frame.rowconfigure(0, weight=1)
        console_frame.columnconfigure(0, weight=1)
        self._console = tk.Text(
            console_frame,
            relief="flat",
            highlightthickness=1,
            wrap="word",
            font=("TkFixedFont", 9),
            padx=8,
            pady=6,
            state="disabled",
        )
        self._console.tag_configure("stderr", foreground=RED)
        self._console.tag_configure("meta", foreground=ACCENT)
        self._console.grid(row=0, column=0, sticky="nsew")
        bind_scroll(self._console)

        notebook.add(console_panel, text="Résultat")

        history_panel = ttk.Frame(notebook, style="Card.TFrame", padding=(3, 3))
        history_panel.rowconfigure(0, weight=1)
        history_panel.columnconfigure(0, weight=1)
        self._history = ttk.Treeview(
            history_panel,
            columns=("state", "script", "duration", "code"),
            show="headings",
            style="Compact.OSYN.Treeview",
        )
        for name, label, width in (
            ("state", "État", 92),
            ("script", "Script", 150),
            ("duration", "Durée", 58),
            ("code", "Code", 46),
        ):
            self._history.heading(name, text=label)
            self._history.column(name, width=width, minwidth=40, stretch=name == "script")
        self._history.grid(row=0, column=0, sticky="nsew")
        bind_scroll(self._history)
        notebook.add(history_panel, text="Historique")
        notebook.hide(history_panel)
        self._notebook = notebook
        self._history_panel = history_panel

        workspace.add(editor_panel, weight=3)
        workspace.add(right, weight=2)
        workspace.bind("<Configure>", lambda event: workspace.sashpos(0, int(event.width * 0.60)))
        self._workspace = workspace
        self.after_idle(lambda: self._placeholder.configure(background=self._editor.cget("background")))

    def _focus_editor(self, event=None):
        if event is not None and event.widget is self._line_numbers:
            y = max(0, event.y_root - self._editor.winfo_rooty())
            self._editor.mark_set("insert", self._editor.index(f"@0,{y}"))
        self._editor.focus_set()
        self._editor.see("insert")

    def _select_all(self, _event=None):
        self._editor.tag_add("sel", "1.0", "end-1c")
        return "break"

    def _toggle_file_tools(self) -> None:
        self._ui_state = self._ui_state.toggle_files()
        self._sync_disclosure()

    def _toggle_advanced(self) -> None:
        self._ui_state = self._ui_state.toggle_advanced()
        self._sync_disclosure()

    def _sync_disclosure(self) -> None:
        if self._ui_state.file_tools_open:
            self._file_options.grid()
        else:
            self._file_options.grid_remove()
        if self._ui_state.advanced_open:
            self._advanced_options.grid()
            self._command.grid()
            self._notebook.add(self._history_panel, text="Historique")
        else:
            self._advanced_options.grid_remove()
            self._command.grid_remove()
            self._notebook.hide(self._history_panel)
        self._files_button.configure(
            style="Active.Touch.TButton" if self._ui_state.file_tools_open else "Touch.TButton"
        )
        self._advanced_button.configure(
            style="Active.Touch.TButton" if self._ui_state.advanced_open else "Touch.TButton"
        )

    def _new_document(self) -> None:
        if not self._confirm_replace_document():
            return
        self.document.new()
        self._load_editor_text("")
        self._message.configure(text="Nouveau script")

    def _open_document(self) -> None:
        selected = file_dialogs.askopenfilename(parent=self, title="Ouvrir un script", filetypes=(("Python", "*.py"),))
        if selected:
            self.open_path(selected)

    def _save_document(self) -> bool:
        self._sync_document()
        if self.document.path is None:
            return self._save_as()
        try:
            self.document.save()
        except DocumentError as exc:
            self._show_error("Enregistrement impossible", exc)
            return False
        self._refresh_document_status()
        self._message.configure(text="Enregistré")
        return True

    def _save_as(self) -> bool:
        self._sync_document()
        selected = file_dialogs.asksaveasfilename(parent=self, title="Enregistrer le script", defaultextension=".py",
            initialfile=self.document.path.name if self.document.path else "script.py", filetypes=(("Python", "*.py"),), confirmoverwrite=False)
        if not selected:
            return False
        target = Path(selected)
        overwrite = False
        if target.exists() and target.resolve() != self.document.path:
            overwrite = messagebox.askyesno(
                "Remplacer le fichier ?",
                f"{target.name} existe déjà. Le remplacer ?",
                parent=self,
            )
            if not overwrite:
                return False
        try:
            self.document.save_as(target, overwrite=overwrite)
        except DocumentError as exc:
            self._show_error("Enregistrement impossible", exc)
            return False
        self._refresh_document_status()
        self._message.configure(text="Enregistré sous un nouveau nom")
        return True

    def _run_script(self) -> None:
        self._sync_document()
        if self.document.path is None or self.document.dirty:
            if not self._save_document():
                return
        assert self.document.path is not None
        cwd = self._cwd.get().strip() or None
        try:
            snapshot = self.runner.start(
                self.document.path,
                arguments=self._arguments.get(),
                working_directory=cwd,
            )
        except (RunnerError, OSError, ValueError) as exc:
            self._show_error("Exécution impossible", exc)
            return
        self._last_execution_id = snapshot.execution_id
        self._clear_console()
        self._append_console(
            "Exécution en cours…\n",
            "meta",
        )
        self._set_execution_state(snapshot)

    def _stop_script(self) -> None:
        if self.runner.stop():
            self._message.configure(text="Arrêt propre en cours…")

    def _poll_runner(self) -> None:
        terminal = False
        for event in self.runner.drain_events(192):
            if event.execution_id != self._last_execution_id:
                continue
            if event.kind == "output":
                self._append_console(event.text, event.stream or "stdout")
            elif event.state is not None:
                terminal = event.state.terminal
        snapshot = self.runner.current()
        if snapshot is not None and snapshot.execution_id == self._last_execution_id:
            self._set_execution_state(snapshot)
            if terminal:
                self._rebuild_terminal_console(snapshot)
                self._render_history()
        try:
            self._poll_handle = self.after(60, self._poll_runner)
        except tk.TclError:
            self._poll_handle = None

    def _set_execution_state(self, snapshot: ExecutionSnapshot | None) -> None:
        if snapshot is None:
            self._state.set_status("READY")
            self._execution_meta.configure(text="Prêt · aucun script actif")
            self._command.configure(text="")
            self._run_button.state(("!disabled",))
            self._stop_button.state(("disabled",))
            return
        labels = {"RUNNING": "En cours", "STOPPING": "Arrêt…", "SUCCEEDED": "Terminé", "FAILED": "Erreur", "CANCELLED": "Arrêté", "TIMED_OUT": "Temps écoulé", "READY": "Prêt"}
        label = labels[snapshot.state.value]
        self._state.set_status(snapshot.state.value, label)
        code = "—" if snapshot.exit_code is None else str(snapshot.exit_code)
        self._execution_meta.configure(
            text=f"{label} · {snapshot.duration_seconds:.1f} s"
        )
        self._command.configure(text=f"$ {shlex.join(snapshot.command)}")
        controls = execution_controls(snapshot.state)
        self._run_button.state(
            ("!disabled",) if controls.run_enabled else ("disabled",)
        )
        self._stop_button.state(
            ("!disabled",) if controls.stop_enabled else ("disabled",)
        )
        if snapshot.reason:
            self._message.configure(text=snapshot.reason)

    def _rebuild_terminal_console(self, snapshot: ExecutionSnapshot) -> None:
        self._console.configure(state="normal")
        content = self._console.get("1.0", "end-1c")
        marker = "\n" + {"SUCCEEDED": "Terminé", "FAILED": "Erreur · consultez la ligne indiquée ci-dessus", "CANCELLED": "Arrêté", "TIMED_OUT": "Temps maximal écoulé"}.get(snapshot.state.value, snapshot.state.value)
        if marker.strip() not in content:
            if snapshot.stdout_dropped_bytes or snapshot.stderr_dropped_bytes:
                self._console.insert(
                    "end",
                    "\n[OSYN] Sortie ancienne tronquée pour protéger la mémoire.\n",
                    "meta",
                )
            self._console.insert("end", marker, "meta")
            self._console.insert(
                "end",
                f" · code {snapshot.exit_code if snapshot.exit_code is not None else '—'}",
                "meta",
            )
            if snapshot.reason:
                self._console.insert("end", f" · {snapshot.reason}", "meta")
            self._console.insert("end", "\n", "meta")
        self._trim_console()
        self._console.configure(state="disabled")
        if self._autoscroll.get():
            self._console.see("end")

    def _render_history(self) -> None:
        self._history.delete(*self._history.get_children())
        for index, entry in enumerate(self.runner.history()):
            self._history.insert(
                "",
                "end",
                iid=f"run-{index}",
                values=(
                    entry.state.value,
                    Path(entry.script_path).name,
                    f"{entry.duration_seconds:.1f}s",
                    "—" if entry.exit_code is None else entry.exit_code,
                ),
            )

    def _clear_console(self) -> None:
        self._console.configure(state="normal")
        self._console.delete("1.0", "end")
        self._console.configure(state="disabled")

    def _append_console(self, text: str, tag: str) -> None:
        self._console.configure(state="normal")
        self._console.insert("end", text, tag)
        self._trim_console()
        self._console.configure(state="disabled")
        if self._autoscroll.get():
            self._console.see("end")

    def _trim_console(self) -> None:
        count = int(self._console.count("1.0", "end-1c", "chars")[0])
        if count > self.CONSOLE_LIMIT_CHARS:
            remove = count - self.CONSOLE_LIMIT_CHARS
            self._console.delete("1.0", f"1.0+{remove}c")

    def _confirm_replace_document(self) -> bool:
        self._sync_document()
        if not self.document.dirty:
            return True
        decision = messagebox.askyesnocancel(
            "Modifications non enregistrées",
            "Enregistrer les modifications avant de continuer ?",
            parent=self,
        )
        if decision is None:
            return False
        if decision:
            return self._save_document()
        return True

    def _choose_cwd(self) -> None:
        initial = self._cwd.get().strip()
        if not initial:
            initial = str(self.document.path.parent if self.document.path else Path.home())
        selected = TouchInputDialog.ask(
            self,
            title="Dossier de travail",
            prompt="Chemin complet utilisé comme dossier courant du script.",
            initial=initial,
            spec=KeyboardSpec.text(),
            accept_label="Utiliser",
        )
        if selected:
            self._cwd.set(selected)

    def _load_editor_text(self, text: str) -> None:
        self._loading_editor = True
        self._editor.delete("1.0", "end")
        self._editor.insert("1.0", text)
        self._editor.edit_reset()
        self._editor.edit_modified(False)
        self._loading_editor = False
        self._refresh_document_status()
        self._schedule_line_numbers()

    def _sync_document(self) -> None:
        self.document.replace_text(self._editor.get("1.0", "end-1c"))
        self._refresh_document_status()

    def _editor_modified(self, _event=None) -> None:
        if self._editor.edit_modified():
            if not self._loading_editor:
                self._sync_document()
            self._editor.edit_modified(False)
        self._schedule_line_numbers()

    def _refresh_document_status(self) -> None:
        if self.document.text:
            self._placeholder.place_forget()
        else:
            self._placeholder.place(x=12, y=10)
        suffix = "  · à enregistrer" if self.document.dirty else ""
        readonly = "  · LECTURE SEULE" if self.document.read_only else ""
        self._path.configure(text=f"{self.document.display_path}{suffix}{readonly}")

    def _editor_scrolled(self, first: str, last: str) -> None:
        self._schedule_line_numbers()

    def _schedule_line_numbers(self, _event=None) -> None:
        if self._line_handle is not None:
            try:
                self.after_cancel(self._line_handle)
            except tk.TclError:
                pass
        self._line_handle = self.after_idle(self._redraw_line_numbers)

    def _redraw_line_numbers(self) -> None:
        self._line_handle = None
        self._line_numbers.redraw()

    def _insert_spaces(self, _event=None) -> str:
        self._editor.insert("insert", "    ")
        return "break"

    def _unindent(self, _event=None) -> str:
        try:
            first = int(self._editor.index("sel.first").split(".")[0])
            last = int(self._editor.index("sel.last").split(".")[0])
        except tk.TclError:
            first = last = int(self._editor.index("insert").split(".")[0])
        for line in range(first, last + 1):
            start = f"{line}.0"
            prefix = self._editor.get(start, f"{start}+4c")
            remove = min(4, len(prefix) - len(prefix.lstrip(" ")))
            if remove:
                self._editor.delete(start, f"{start}+{remove}c")
        return "break"

    def _newline_with_indent(self, _event=None) -> str:
        line_start = self._editor.index("insert linestart")
        prefix = self._editor.get(line_start, "insert")
        indentation = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]
        if prefix.rstrip().endswith(":"):
            indentation += "    "
        self._editor.insert("insert", f"\n{indentation}")
        return "break"

    @staticmethod
    def _shortcut(command) -> str:
        command()
        return "break"

    def _show_error(self, title: str, error: Exception) -> None:
        self._message.configure(text=str(error))
        messagebox.showerror(title, str(error), parent=self)
