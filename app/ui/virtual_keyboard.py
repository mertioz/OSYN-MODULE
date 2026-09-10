from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from tkinter import ttk
from typing import Protocol


FULL_KEYBOARD_HEIGHT = 230
NUMERIC_KEYBOARD_HEIGHT = 190


class KeyboardMode(str, Enum):
    TEXT = "text"
    NUMERIC = "numeric"


class KeyAction(str, Enum):
    CHARACTER = "character"
    SPACE = "space"
    BACKSPACE = "backspace"
    ENTER = "enter"
    TAB = "tab"
    SHIFT = "shift"
    CAPS = "caps"
    SYMBOLS = "symbols"
    LETTERS = "letters"
    LEFT = "left"
    RIGHT = "right"
    UP = "up"
    DOWN = "down"
    HIDE = "hide"


@dataclass(frozen=True, slots=True)
class KeyboardSpec:
    mode: KeyboardMode = KeyboardMode.TEXT
    decimal: bool = False
    signed: bool = False
    extra_characters: str = ""
    secret: bool = False
    max_length: int | None = None

    def __post_init__(self) -> None:
        if self.max_length is not None and self.max_length < 1:
            raise ValueError("max_length doit être positif")
        if len(set(self.extra_characters)) != len(self.extra_characters):
            raise ValueError("extra_characters ne doit pas contenir de doublons")

    @classmethod
    def text(
        cls, *, secret: bool = False, max_length: int | None = None
    ) -> KeyboardSpec:
        return cls(secret=secret, max_length=max_length)

    @classmethod
    def numeric(
        cls,
        *,
        decimal: bool = False,
        signed: bool = False,
        extra_characters: str = "",
        secret: bool = False,
        max_length: int | None = None,
    ) -> KeyboardSpec:
        return cls(
            mode=KeyboardMode.NUMERIC,
            decimal=decimal,
            signed=signed,
            extra_characters=extra_characters,
            secret=secret,
            max_length=max_length,
        )


@dataclass(frozen=True, slots=True)
class VirtualKey:
    label: str
    action: KeyAction
    value: str = ""
    weight: int = 1
    active: bool = False


@dataclass(frozen=True, slots=True)
class KeyboardLayoutReport:
    width: int
    height: int
    rows: int
    widest_row: int
    minimum_key_width: int
    remaining_content_height: int

    @property
    def touch_friendly(self) -> bool:
        return self.minimum_key_width >= 60 and (self.height - 8) // self.rows >= 42

    @property
    def active_input_visible(self) -> bool:
        return self.remaining_content_height >= 330


def keyboard_layout_report(
    mode: KeyboardMode = KeyboardMode.TEXT,
    *,
    width: int = 1024,
    height: int = 600,
) -> KeyboardLayoutReport:
    if width < 1 or height < 1:
        raise ValueError("dimensions de clavier invalides")
    model = KeyboardModel(KeyboardSpec(mode=mode))
    rows = model.rows()
    panel_height = (
        NUMERIC_KEYBOARD_HEIGHT if mode is KeyboardMode.NUMERIC else FULL_KEYBOARD_HEIGHT
    )
    widest = max(sum(key.weight for key in row) for row in rows)
    return KeyboardLayoutReport(
        width=width,
        height=panel_height,
        rows=len(rows),
        widest_row=widest,
        minimum_key_width=max(0, (width - 24) // widest),
        remaining_content_height=max(0, height - panel_height),
    )


class KeyboardModel:
    """Small state machine for Shift/Caps/layers, independent from Tk."""

    _SHIFTED_DIGITS = dict(zip("1234567890", "!@#$%^&*()"))

    def __init__(self, spec: KeyboardSpec | None = None) -> None:
        self.spec = spec or KeyboardSpec.text()
        self.shift = False
        self.caps = False
        self.symbols = False

    def reset(self, spec: KeyboardSpec) -> None:
        self.spec = spec
        self.shift = False
        self.caps = False
        self.symbols = False

    def toggle_shift(self) -> None:
        self.shift = not self.shift

    def toggle_caps(self) -> None:
        self.caps = not self.caps

    def show_symbols(self) -> None:
        if self.spec.mode is KeyboardMode.TEXT:
            self.symbols = True
            self.shift = False

    def show_letters(self) -> None:
        self.symbols = False
        self.shift = False

    def character(self, value: str) -> str:
        if len(value) != 1:
            raise ValueError("une touche caractère doit contenir un caractère")
        result = value
        if not self.symbols and self.spec.mode is KeyboardMode.TEXT:
            if value.isalpha():
                result = value.upper() if self.caps ^ self.shift else value.lower()
            elif self.shift and value in self._SHIFTED_DIGITS:
                result = self._SHIFTED_DIGITS[value]
        if self.shift:
            self.shift = False
        return result

    def rows(self) -> tuple[tuple[VirtualKey, ...], ...]:
        if self.spec.mode is KeyboardMode.NUMERIC:
            return self._numeric_rows()
        if self.symbols:
            return self._symbol_rows()
        return self._letter_rows()

    def _letter_rows(self) -> tuple[tuple[VirtualKey, ...], ...]:
        digits = tuple(
            _character(
                self._SHIFTED_DIGITS[value] if self.shift else value,
                value,
            )
            for value in "1234567890"
        )
        letters = lambda values: tuple(
            _character(
                value.upper() if self.caps ^ self.shift else value,
                value,
            )
            for value in values
        )
        return (
            (*digits, _key("⌫", KeyAction.BACKSPACE, weight=2)),
            (*letters("qwertyuiop"), _character("["), _character("]")),
            (
                _key("Caps", KeyAction.CAPS, weight=2, active=self.caps),
                *letters("asdfghjkl"),
                _character(";"),
                _character("'"),
                _key("Entrée", KeyAction.ENTER, weight=2),
            ),
            (
                _key("⇧", KeyAction.SHIFT, weight=2, active=self.shift),
                *letters("zxcvbnm"),
                _character(","),
                _character("."),
                _character("/"),
                _key("⇧", KeyAction.SHIFT, weight=2, active=self.shift),
            ),
            (
                _key("123#", KeyAction.SYMBOLS, weight=2),
                _key("Tab", KeyAction.TAB, weight=2),
                _key("Espace", KeyAction.SPACE, weight=6),
                _key("←", KeyAction.LEFT),
                _key("↑", KeyAction.UP),
                _key("↓", KeyAction.DOWN),
                _key("→", KeyAction.RIGHT),
                _key("Masquer", KeyAction.HIDE, weight=2),
            ),
        )

    def _symbol_rows(self) -> tuple[tuple[VirtualKey, ...], ...]:
        return (
            (*tuple(_character(value) for value in "1234567890"), _key("⌫", KeyAction.BACKSPACE, weight=2)),
            tuple(_character(value) for value in "()[]{}:;="),
            tuple(_character(value) for value in "+-*/%<>_"),
            tuple(_character(value) for value in ".,'\"#\\|&!?@"),
            (
                _key("ABC", KeyAction.LETTERS, weight=2),
                _key("Tab", KeyAction.TAB, weight=2),
                _key("Espace", KeyAction.SPACE, weight=5),
                _key("Entrée", KeyAction.ENTER, weight=2),
                _key("←", KeyAction.LEFT),
                _key("↑", KeyAction.UP),
                _key("↓", KeyAction.DOWN),
                _key("→", KeyAction.RIGHT),
                _key("Masquer", KeyAction.HIDE, weight=2),
            ),
        )

    def _numeric_rows(self) -> tuple[tuple[VirtualKey, ...], ...]:
        last: list[VirtualKey] = []
        if self.spec.signed:
            last.append(_character("-"))
        last.append(_character("0", weight=2))
        if self.spec.decimal:
            last.append(_character("."))
        last.extend(_character(value) for value in self.spec.extra_characters)
        last.extend(
            (
                _key("Entrée", KeyAction.ENTER, weight=2),
                _key("Masquer", KeyAction.HIDE, weight=2),
            )
        )
        return (
            (*tuple(_character(value) for value in "789"), _key("⌫", KeyAction.BACKSPACE)),
            (*tuple(_character(value) for value in "456"), _key("←", KeyAction.LEFT)),
            (*tuple(_character(value) for value in "123"), _key("→", KeyAction.RIGHT)),
            tuple(last),
        )


class EditableTarget(Protocol):
    @property
    def writable(self) -> bool: ...

    def focus(self) -> None: ...

    def insert(self, text: str, max_length: int | None = None) -> None: ...

    def backspace(self) -> None: ...

    def enter(self) -> None: ...

    def tab(self) -> None: ...

    def move(self, action: KeyAction) -> None: ...


class VirtualKeyboardSession:
    """Routes keys directly to the focused editable target."""

    def __init__(
        self,
        *,
        on_visibility: Callable[[bool, KeyboardSpec], None] | None = None,
        on_layout: Callable[[], None] | None = None,
    ) -> None:
        self.model = KeyboardModel()
        self.target: EditableTarget | None = None
        self.visible = False
        self._on_visibility = on_visibility
        self._on_layout = on_layout

    @property
    def spec(self) -> KeyboardSpec:
        return self.model.spec

    def focus(self, target: EditableTarget, spec: KeyboardSpec) -> bool:
        if not target.writable:
            return False
        changed = target is not self.target or spec != self.model.spec
        self.target = target
        if changed:
            self.model.reset(spec)
        was_visible = self.visible
        self.visible = True
        target.focus()
        if self._on_layout is not None:
            self._on_layout()
        if not was_visible and self._on_visibility is not None:
            self._on_visibility(True, spec)
        elif changed and self._on_visibility is not None:
            self._on_visibility(True, spec)
        return True

    def hide(self) -> None:
        if not self.visible:
            self.target = None
            return
        spec = self.model.spec
        self.visible = False
        self.target = None
        if self._on_visibility is not None:
            self._on_visibility(False, spec)

    def press(self, action: KeyAction, value: str = "") -> None:
        if action is KeyAction.HIDE:
            self.hide()
            return
        target = self.target
        if not self.visible or target is None or not target.writable:
            return
        rerender = False
        if action is KeyAction.SHIFT:
            self.model.toggle_shift()
            rerender = True
        elif action is KeyAction.CAPS:
            self.model.toggle_caps()
            rerender = True
        elif action is KeyAction.SYMBOLS:
            self.model.show_symbols()
            rerender = True
        elif action is KeyAction.LETTERS:
            self.model.show_letters()
            rerender = True
        elif action is KeyAction.CHARACTER:
            was_shifted = self.model.shift
            target.insert(self.model.character(value), self.spec.max_length)
            rerender = was_shifted
        elif action is KeyAction.SPACE:
            target.insert(" ", self.spec.max_length)
        elif action is KeyAction.BACKSPACE:
            target.backspace()
        elif action is KeyAction.ENTER:
            target.enter()
        elif action is KeyAction.TAB:
            target.tab()
        elif action in {
            KeyAction.LEFT,
            KeyAction.RIGHT,
            KeyAction.UP,
            KeyAction.DOWN,
        }:
            target.move(action)
        if self.visible:
            target.focus()
        if rerender and self._on_layout is not None:
            self._on_layout()


class TkEditableTarget:
    def __init__(self, widget: tk.Misc, ensure_visible: Callable[[], None] | None = None) -> None:
        self.widget = widget
        self._ensure_visible = ensure_visible

    @property
    def writable(self) -> bool:
        return is_writable_widget(self.widget)

    def focus(self) -> None:
        try:
            self.widget.focus_set()
            if isinstance(self.widget, tk.Text):
                self.widget.see("insert")
            if self._ensure_visible is not None:
                self._ensure_visible()
        except tk.TclError:
            return

    def insert(self, text: str, max_length: int | None = None) -> None:
        if not text:
            return
        selection = self._selection()
        current = self._content()
        selection_length = 0 if selection is None else selection[1] - selection[0]
        if max_length is not None:
            available = max_length - (len(current) - selection_length)
            if available <= 0:
                return
            text = text[:available]
        self._delete_selection(selection)
        if isinstance(self.widget, tk.Text):
            self.widget.insert("insert", text)
        else:
            position = int(self.widget.index("insert"))
            self.widget.insert(position, text)
            self.widget.icursor(position + len(text))

    def backspace(self) -> None:
        selection = self._selection()
        if selection is not None:
            self._delete_selection(selection)
            return
        if isinstance(self.widget, tk.Text):
            if self.widget.compare("insert", ">", "1.0"):
                self.widget.delete("insert-1c", "insert")
        else:
            position = int(self.widget.index("insert"))
            if position > 0:
                self.widget.delete(position - 1, position)

    def enter(self) -> None:
        if isinstance(self.widget, tk.Text):
            self._delete_selection(self._selection())
            line_start = self.widget.index("insert linestart")
            prefix = self.widget.get(line_start, "insert")
            indentation = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]
            if prefix.rstrip().endswith(":"):
                indentation += "    "
            self.widget.insert("insert", f"\n{indentation}")
            return
        self.widget.event_generate("<<OSYNVirtualEnter>>")

    def tab(self) -> None:
        self.insert("    ")

    def move(self, action: KeyAction) -> None:
        if isinstance(self.widget, tk.Text):
            self._move_text(action)
            return
        position = int(self.widget.index("insert"))
        if action is KeyAction.LEFT:
            self.widget.icursor(max(0, position - 1))
        elif action is KeyAction.RIGHT:
            self.widget.icursor(min(len(self._content()), position + 1))

    def _move_text(self, action: KeyAction) -> None:
        selection = self._selection_indices()
        if action is KeyAction.LEFT:
            target = selection[0] if selection else self.widget.index("insert-1c")
        elif action is KeyAction.RIGHT:
            target = selection[1] if selection else self.widget.index("insert+1c")
        else:
            line, column = (int(value) for value in self.widget.index("insert").split("."))
            last_line = int(self.widget.index("end-1c").split(".")[0])
            line += -1 if action is KeyAction.UP else 1
            line = min(last_line, max(1, line))
            line_end = int(self.widget.index(f"{line}.0 lineend").split(".")[1])
            target = f"{line}.{min(column, line_end)}"
        self.widget.tag_remove("sel", "1.0", "end")
        self.widget.mark_set("insert", target)
        self.widget.see("insert")

    def _content(self) -> str:
        if isinstance(self.widget, tk.Text):
            return self.widget.get("1.0", "end-1c")
        return str(self.widget.get())

    def _selection(self) -> tuple[int, int] | None:
        if isinstance(self.widget, tk.Text):
            indices = self._selection_indices()
            if not indices:
                return None
            return (
                int(self.widget.count("1.0", indices[0], "chars")[0]),
                int(self.widget.count("1.0", indices[1], "chars")[0]),
            )
        try:
            return int(self.widget.index("sel.first")), int(self.widget.index("sel.last"))
        except tk.TclError:
            return None

    def _selection_indices(self) -> tuple[str, str] | None:
        ranges = self.widget.tag_ranges("sel")
        if len(ranges) != 2:
            return None
        return str(ranges[0]), str(ranges[1])

    def _delete_selection(self, selection: tuple[int, int] | None) -> None:
        if selection is None:
            return
        if isinstance(self.widget, tk.Text):
            indices = self._selection_indices()
            if indices:
                self.widget.delete(indices[0], indices[1])
        else:
            self.widget.delete(selection[0], selection[1])


class VirtualKeyboardPanel(ttk.Frame):
    def __init__(
        self,
        parent,
        command: Callable[[KeyAction, str], None],
    ) -> None:
        super().__init__(parent, style="Keyboard.TFrame", padding=(6, 4))
        from app.ui.sound import KEYBOARD_TOUCH
        self._osyn_sound_profile = KEYBOARD_TOUCH
        self._command = command
        self._row_count = 0

    def render(self, rows: Sequence[Sequence[VirtualKey]]) -> None:
        for child in self.winfo_children():
            child.destroy()
        for row_index in range(self._row_count):
            self.rowconfigure(row_index, weight=0)
        for row_index, keys in enumerate(rows):
            self.rowconfigure(row_index, weight=1, uniform="keyboard-row")
            row = ttk.Frame(self, style="Keyboard.TFrame")
            row.grid(row=row_index, column=0, sticky="nsew")
            for column, key in enumerate(keys):
                row.columnconfigure(column, weight=key.weight, uniform="keyboard-key")
                style = "Active.Keyboard.TButton" if key.active else "Keyboard.TButton"
                ttk.Button(
                    row,
                    text=key.label,
                    style=style,
                    takefocus=False,
                    command=lambda selected=key: self._command(
                        selected.action, selected.value
                    ),
                ).grid(row=0, column=column, sticky="nsew", padx=2, pady=2)
        self.columnconfigure(0, weight=1)
        self._row_count = len(rows)


@dataclass(slots=True)
class _Registration:
    spec: KeyboardSpec
    ensure_visible: Callable[[], None] | None = None


class VirtualKeyboardController:
    """Auto-discovers writable Tk inputs in one root or Toplevel."""

    def __init__(
        self,
        owner: tk.Misc,
        host: tk.Misc,
        *,
        placement: Callable[[VirtualKeyboardPanel, bool, int], None] | None = None,
    ) -> None:
        self.owner = owner
        self.host = host
        self._placement = placement
        self._registrations: dict[tk.Misc, _Registration | None] = {}
        self._hide_handle: str | None = None
        self.session = VirtualKeyboardSession(
            on_visibility=self._visibility_changed,
            on_layout=self._render,
        )
        self.panel = VirtualKeyboardPanel(host, self.press)
        self._bindings = (
            ("<FocusIn>", owner.bind("<FocusIn>", self._focus_in, add="+")),
            ("<FocusOut>", owner.bind("<FocusOut>", self._focus_out, add="+")),
            ("<Button-1>", owner.bind("<Button-1>", self._touch, add="+")),
        )

    @property
    def visible(self) -> bool:
        return self.session.visible

    @property
    def target_widget(self) -> tk.Misc | None:
        target = self.session.target
        return target.widget if isinstance(target, TkEditableTarget) else None

    def register(
        self,
        widget: tk.Misc,
        spec: KeyboardSpec,
        *,
        ensure_visible: Callable[[], None] | None = None,
    ) -> None:
        self._registrations[widget] = _Registration(spec, ensure_visible)
        widget.bind("<Destroy>", lambda _event, item=widget: self._registrations.pop(item, None), add="+")

    def exclude(self, widget: tk.Misc) -> None:
        self._registrations[widget] = None

    def show_for(self, widget: tk.Misc) -> bool:
        if not self._same_toplevel(widget):
            return False
        registration = self._registrations.get(widget, "automatic")
        if registration is None:
            return False
        if registration == "automatic":
            if not is_writable_widget(widget):
                return False
            spec = keyboard_spec_for_widget(widget)
            ensure_visible = None
        else:
            spec = registration.spec
            ensure_visible = registration.ensure_visible
        feedback = getattr(self.owner._root(), "_osyn_keyboard_feedback", None)
        if feedback is not None:
            feedback.attach(widget)
        current = self.session.target
        if (
            isinstance(current, TkEditableTarget)
            and current.widget is widget
            and self.session.spec == spec
            and self.session.visible
        ):
            current.focus()
            return True
        return self.session.focus(TkEditableTarget(widget, ensure_visible), spec)

    def press(self, action: KeyAction, value: str = "") -> None:
        self.session.press(action, value)

    def hide(self) -> None:
        self.session.hide()

    def close(self) -> None:
        try:
            self.hide()
        except tk.TclError:
            self.session.visible = False
            self.session.target = None
        if self._hide_handle is not None:
            try:
                self.owner.after_cancel(self._hide_handle)
            except tk.TclError:
                pass
            self._hide_handle = None
        for sequence, identifier in self._bindings:
            if identifier:
                try:
                    self.owner.unbind(sequence, identifier)
                except tk.TclError:
                    pass

    def _focus_in(self, event) -> None:
        if self._inside_panel(event.widget):
            return
        self.show_for(event.widget)

    def _focus_out(self, _event) -> None:
        self._schedule_hide_check()

    def _touch(self, event) -> None:
        if self._inside_panel(event.widget):
            return
        if not self.show_for(event.widget):
            self._schedule_hide_check()

    def _schedule_hide_check(self) -> None:
        if self._hide_handle is not None:
            try:
                self.owner.after_cancel(self._hide_handle)
            except tk.TclError:
                pass
        try:
            self._hide_handle = self.owner.after(70, self._hide_if_focus_left)
        except tk.TclError:
            self._hide_handle = None

    def _hide_if_focus_left(self) -> None:
        self._hide_handle = None
        try:
            focused = self.owner.focus_get()
        except tk.TclError:
            focused = None
        if focused is self.target_widget or self._inside_panel(focused):
            return
        if focused is not None and self.show_for(focused):
            return
        self.hide()

    def _visibility_changed(self, visible: bool, spec: KeyboardSpec) -> None:
        height = (
            NUMERIC_KEYBOARD_HEIGHT
            if spec.mode is KeyboardMode.NUMERIC
            else FULL_KEYBOARD_HEIGHT
        )
        if visible:
            self._render()
        try:
            if self._placement is not None:
                self._placement(self.panel, visible, height)
            elif visible:
                self.panel.configure(height=height)
                self.panel.pack_propagate(False)
                self.panel.pack(side="bottom", fill="x")
            else:
                self.panel.pack_forget()
        except tk.TclError:
            return
        if visible and self.session.target is not None:
            try:
                self.owner.after_idle(self.session.target.focus)
            except tk.TclError:
                pass

    def _render(self) -> None:
        if self.session.visible:
            self.panel.render(self.session.model.rows())

    def _same_toplevel(self, widget: tk.Misc) -> bool:
        try:
            return widget.winfo_toplevel() is self.owner.winfo_toplevel()
        except (AttributeError, tk.TclError):
            return False

    def _inside_panel(self, widget: tk.Misc | None) -> bool:
        current = widget
        while current is not None:
            if current is self.panel:
                return True
            current = getattr(current, "master", None)
        return False


class TouchInputDialog:
    """Reusable path/text/secret prompt backed by the same virtual keyboard."""

    @staticmethod
    def ask(
        parent,
        title: str,
        *,
        prompt: str | None = None,
        initial: str = "",
        spec: KeyboardSpec | None = None,
        secret: bool = False,
        max_length: int | None = None,
        allow_empty: bool = False,
        accept_label: str = "Valider",
    ) -> str | None:
        selected_spec = spec or KeyboardSpec.text(secret=secret)
        if secret or max_length is not None:
            selected_spec = replace(
                selected_spec,
                secret=secret or selected_spec.secret,
                max_length=max_length or selected_spec.max_length,
            )
        dialog = tk.Toplevel(parent)
        dialog.title(title)
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        value = tk.StringVar(value=initial)
        result: dict[str, str | None] = {"value": None}
        ttk.Label(dialog, text=title, style="ScreenTitle.TLabel").pack(
            anchor="w", padx=22, pady=(14, 3)
        )
        if prompt:
            ttk.Label(
                dialog,
                text=prompt,
                style="ScreenMeta.TLabel",
                wraplength=900,
            ).pack(anchor="w", padx=22, pady=(0, 5))
        entry = ttk.Entry(
            dialog,
            textvariable=value,
            show="•" if selected_spec.secret else "",
            font=("TkFixedFont", 14),
        )
        entry.pack(fill="x", padx=22, pady=(0, 6), ipady=7)
        buttons = ttk.Frame(dialog, style="Root.TFrame")
        buttons.pack(fill="x", padx=22, pady=(0, 5))
        controller = VirtualKeyboardController(dialog, dialog)
        controller.register(entry, selected_spec)

        updating = {"value": False}

        def sanitize(*_args) -> None:
            if updating["value"]:
                return
            current = value.get()
            if selected_spec.mode is KeyboardMode.NUMERIC:
                allowed = set("0123456789" + selected_spec.extra_characters)
                if selected_spec.decimal:
                    allowed.add(".")
                if selected_spec.signed:
                    allowed.add("-")
                current = "".join(character for character in current if character in allowed)
            if selected_spec.max_length is not None:
                current = current[: selected_spec.max_length]
            if current != value.get():
                updating["value"] = True
                value.set(current)
                updating["value"] = False

        value.trace_add("write", sanitize)

        def finish(accepted: bool) -> None:
            current = value.get()
            if accepted and not current and not allow_empty:
                return
            if accepted:
                result["value"] = current
            controller.close()
            value.set("")
            dialog.destroy()

        ttk.Button(
            buttons,
            text="Annuler",
            style="Touch.TButton",
            command=lambda: finish(False),
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))
        ttk.Button(
            buttons,
            text=accept_label,
            style="Accent.TButton",
            command=lambda: finish(True),
        ).pack(side="left", expand=True, fill="x", padx=(5, 0))
        dialog.bind("<<OSYNVirtualEnter>>", lambda _event: finish(True))
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        _fit_dialog(dialog, 960, 570)
        dialog.after_idle(lambda: controller.show_for(entry))
        dialog.wait_window()
        return result["value"]


def is_writable_widget(widget: tk.Misc) -> bool:
    if isinstance(widget, tk.Text):
        return str(widget.cget("state")) == "normal"
    if isinstance(widget, tk.Entry):
        return str(widget.cget("state")) == "normal"
    if isinstance(widget, (ttk.Entry, ttk.Spinbox, ttk.Combobox)):
        state = set(widget.state())
        return "disabled" not in state and "readonly" not in state
    return False


def keyboard_spec_for_widget(widget: tk.Misc) -> KeyboardSpec:
    try:
        secret = bool(widget.cget("show"))
    except tk.TclError:
        secret = False
    return KeyboardSpec.text(secret=secret)


def _key(
    label: str,
    action: KeyAction,
    *,
    weight: int = 1,
    active: bool = False,
) -> VirtualKey:
    return VirtualKey(label, action, weight=weight, active=active)


def _character(label: str, value: str | None = None, *, weight: int = 1) -> VirtualKey:
    return VirtualKey(label, KeyAction.CHARACTER, value if value is not None else label, weight)


def _fit_dialog(dialog: tk.Toplevel, width: int, height: int) -> None:
    parent_dialog = dialog.master.winfo_toplevel() if dialog.master is not None else None
    if isinstance(parent_dialog, tk.Toplevel):
        if parent_dialog.attributes("-topmost"):
            dialog.attributes("-topmost", True)
        def restore_parent(event):
            if event.widget is dialog:
                try:
                    if parent_dialog.winfo_exists():
                        parent_dialog.grab_set()
                except tk.TclError:
                    pass
        dialog.bind("<Destroy>", restore_parent, add="+")
    owner = dialog.master
    while owner is not None and not isinstance(owner, tk.Tk):
        owner = getattr(owner, "master", None)
    # labwc may retain the initial small transient's position while its client
    # area grows. Appliance dialogs own their close controls and must fit the
    # physical screen without decorations or window-manager repositioning.
    if owner is not None and (owner.winfo_class().casefold() == "osynappliance" or bool(owner.attributes("-fullscreen"))):
        dialog.overrideredirect(True)
    dialog.update_idletasks()
    screen_width = dialog.winfo_screenwidth()
    screen_height = dialog.winfo_screenheight()
    actual_width = min(width, screen_width)
    actual_height = min(height, screen_height)
    x = max(0, (screen_width - actual_width) // 2)
    y = max(0, (screen_height - actual_height) // 2)
    dialog.geometry(f"{actual_width}x{actual_height}+{x}+{y}")
    dialog.lift()
