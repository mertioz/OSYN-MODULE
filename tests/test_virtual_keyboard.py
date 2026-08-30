import tkinter as tk
import unittest
from dataclasses import dataclass
from tkinter import ttk
from unittest.mock import patch

from app.configuration import PythonRunnerSettings
from app.python_runner.runner import PythonRunner
from app.ui.network_screen import TouchSecretDialog
from app.ui.python_screen import PythonScreen
from app.ui.theme import configure_osyn_theme
from app.ui.virtual_keyboard import (
    KeyboardMode,
    KeyboardModel,
    KeyboardSpec,
    KeyAction,
    TouchInputDialog,
    VirtualKeyboardController,
    VirtualKeyboardSession,
    keyboard_layout_report,
)


@dataclass
class FakeEditable:
    text: str = ""
    cursor: int = 0
    selection: tuple[int, int] | None = None
    writable: bool = True
    focused: int = 0

    def focus(self):
        self.focused += 1

    def insert(self, value: str, max_length=None):
        start, end = self.selection or (self.cursor, self.cursor)
        available = None if max_length is None else max_length - (len(self.text) - (end - start))
        if available is not None:
            value = value[: max(0, available)]
        self.text = self.text[:start] + value + self.text[end:]
        self.cursor = start + len(value)
        self.selection = None

    def backspace(self):
        if self.selection:
            start, end = self.selection
            self.text = self.text[:start] + self.text[end:]
            self.cursor = start
            self.selection = None
        elif self.cursor:
            self.text = self.text[: self.cursor - 1] + self.text[self.cursor :]
            self.cursor -= 1

    def enter(self):
        line_start = self.text.rfind("\n", 0, self.cursor) + 1
        prefix = self.text[line_start : self.cursor]
        indentation = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]
        if prefix.rstrip().endswith(":"):
            indentation += "    "
        self.insert("\n" + indentation)

    def tab(self):
        self.insert("    ")

    def move(self, action):
        if action is KeyAction.LEFT:
            self.cursor = max(0, self.cursor - 1)
        elif action is KeyAction.RIGHT:
            self.cursor = min(len(self.text), self.cursor + 1)
        elif action is KeyAction.UP:
            self.cursor = max(0, self.text.rfind("\n", 0, max(0, self.cursor - 1)) + 1)
        elif action is KeyAction.DOWN:
            following = self.text.find("\n", self.cursor)
            self.cursor = len(self.text) if following < 0 else following + 1
        self.selection = None


class KeyboardModelTests(unittest.TestCase):
    def test_full_layout_contains_letters_digits_and_all_python_symbols(self):
        model = KeyboardModel()
        letter_values = _characters(model.rows())
        model.show_symbols()
        symbol_values = _characters(model.rows())

        self.assertTrue(set("abcdefghijklmnopqrstuvwxyz0123456789") <= letter_values)
        self.assertTrue(set("()[]{}:;=+-*/%<>_.,'\"#\\|&!?@") <= symbol_values)

    def test_shift_is_one_shot_and_caps_is_persistent(self):
        model = KeyboardModel()

        model.toggle_shift()
        self.assertEqual(model.character("a"), "A")
        self.assertFalse(model.shift)
        self.assertEqual(model.character("a"), "a")
        model.toggle_caps()
        self.assertEqual(model.character("b"), "B")
        self.assertEqual(model.character("c"), "C")
        model.toggle_shift()
        self.assertEqual(model.character("d"), "d")

    def test_shifted_digits_and_symbol_layer(self):
        model = KeyboardModel()
        model.toggle_shift()
        self.assertEqual(model.character("1"), "!")
        model.show_symbols()
        self.assertTrue(model.symbols)
        model.show_letters()
        self.assertFalse(model.symbols)

    def test_numeric_keypad_only_adds_decimal_and_sign_when_supported(self):
        plain = _characters(KeyboardModel(KeyboardSpec.numeric()).rows())
        extended = _characters(
            KeyboardModel(
                KeyboardSpec.numeric(decimal=True, signed=True, extra_characters="/:,")
            ).rows()
        )

        self.assertEqual(plain, set("0123456789"))
        self.assertTrue(set("0123456789.-/:,") <= extended)

    def test_1024x600_layout_keeps_touch_targets_and_input_visible(self):
        full = keyboard_layout_report()
        numeric = keyboard_layout_report(KeyboardMode.NUMERIC)

        self.assertTrue(full.touch_friendly)
        self.assertTrue(full.active_input_visible)
        self.assertTrue(numeric.touch_friendly)
        self.assertTrue(numeric.active_input_visible)
        self.assertLess(numeric.height, full.height)


class KeyboardSessionTests(unittest.TestCase):
    def setUp(self):
        self.visibility = []
        self.layouts = 0
        self.session = VirtualKeyboardSession(
            on_visibility=lambda visible, spec: self.visibility.append((visible, spec)),
            on_layout=self._layout,
        )

    def _layout(self):
        self.layouts += 1

    def test_open_switch_password_numeric_and_dismiss(self):
        first = FakeEditable()
        password = FakeEditable()
        numeric = FakeEditable()

        self.assertTrue(self.session.focus(first, KeyboardSpec.text()))
        self.assertTrue(self.session.visible)
        self.assertTrue(self.session.focus(password, KeyboardSpec.text(secret=True)))
        self.assertTrue(self.session.spec.secret)
        self.assertTrue(self.session.focus(numeric, KeyboardSpec.numeric(decimal=True)))
        self.assertIs(self.session.spec.mode, KeyboardMode.NUMERIC)
        self.session.press(KeyAction.HIDE)

        self.assertFalse(self.session.visible)
        self.assertIsNone(self.session.target)
        self.assertEqual(self.visibility[-1][0], False)

    def test_read_only_target_never_opens(self):
        target = FakeEditable(writable=False)

        self.assertFalse(self.session.focus(target, KeyboardSpec.text()))
        self.assertFalse(self.session.visible)

    def test_letters_digits_shift_symbols_and_max_length(self):
        target = FakeEditable()
        self.session.focus(target, KeyboardSpec.text(max_length=4))

        self.session.press(KeyAction.CHARACTER, "a")
        self.session.press(KeyAction.CHARACTER, "1")
        self.session.press(KeyAction.SHIFT)
        self.session.press(KeyAction.CHARACTER, "b")
        self.session.press(KeyAction.SYMBOLS)
        self.session.press(KeyAction.CHARACTER, "(")
        self.session.press(KeyAction.CHARACTER, "x")

        self.assertEqual(target.text, "a1B(")

    def test_selection_backspace_enter_tab_arrows_and_cursor_position(self):
        target = FakeEditable("printx", cursor=6, selection=(5, 6))
        self.session.focus(target, KeyboardSpec.text())
        self.session.press(KeyAction.CHARACTER, "(")
        self.session.press(KeyAction.CHARACTER, ")")
        self.session.press(KeyAction.LEFT)
        self.session.press(KeyAction.BACKSPACE)
        self.session.press(KeyAction.RIGHT)
        self.session.press(KeyAction.ENTER)
        self.session.press(KeyAction.TAB)

        self.assertEqual(target.text, "print)\n    ")
        self.assertEqual(target.cursor, len(target.text))

    def test_python_indentation_after_colon(self):
        target = FakeEditable("if ready:", cursor=9)
        self.session.focus(target, KeyboardSpec.text())

        self.session.press(KeyAction.ENTER)
        self.session.press(KeyAction.CHARACTER, "x")

        self.assertEqual(target.text, "if ready:\n    x")


class TkVirtualKeyboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
            configure_osyn_theme(cls.root)
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk indisponible: {exc}")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "root"):
            cls.root.destroy()

    def setUp(self):
        self.host = ttk.Frame(self.root)
        self.host.pack(fill="both", expand=True)
        self.controller = VirtualKeyboardController(self.root, self.host)

    def tearDown(self):
        self.controller.close()
        self.host.destroy()
        self.root.update_idletasks()

    def test_writable_focus_opens_password_is_masked_and_read_only_does_not_open(self):
        entry = ttk.Entry(self.host, show="•")
        entry.pack()
        readonly = tk.Text(self.host, state="disabled")
        readonly.pack()
        self.root.update_idletasks()

        entry.event_generate("<FocusIn>")
        self.root.update()
        self.assertTrue(self.controller.visible)
        self.assertTrue(self.controller.session.spec.secret)
        self.assertEqual(entry.cget("show"), "•")

        self.controller.hide()
        readonly.event_generate("<FocusIn>")
        self.root.update()
        self.assertFalse(self.controller.visible)

    def test_numeric_registration_focus_switch_and_hide(self):
        text = ttk.Entry(self.host)
        number = ttk.Entry(self.host)
        text.pack()
        number.pack()
        self.controller.register(number, KeyboardSpec.numeric(decimal=True, signed=True))

        self.assertTrue(self.controller.show_for(text))
        self.assertIs(self.controller.session.spec.mode, KeyboardMode.TEXT)
        self.assertTrue(self.controller.show_for(number))
        self.assertIs(self.controller.target_widget, number)
        self.assertIs(self.controller.session.spec.mode, KeyboardMode.NUMERIC)
        self.controller.press(KeyAction.HIDE)
        self.assertFalse(self.controller.visible)

    def test_focus_leaving_for_non_editable_control_hides_keyboard(self):
        entry = ttk.Entry(self.host)
        button = ttk.Button(self.host, text="Run")
        entry.pack()
        button.pack()
        self.controller.show_for(entry)

        with patch.object(self.root, "focus_get", return_value=button):
            self.controller._hide_if_focus_left()

        self.assertFalse(self.controller.visible)

    def test_actual_text_cursor_selection_and_python_punctuation(self):
        editor = tk.Text(self.host)
        editor.pack()
        editor.insert("1.0", "abc")
        editor.tag_add("sel", "1.1", "1.3")
        editor.mark_set("insert", "1.3")
        self.controller.show_for(editor)

        self.controller.press(KeyAction.SYMBOLS)
        self.controller.press(KeyAction.CHARACTER, "(")
        self.controller.press(KeyAction.CHARACTER, ")")
        self.controller.press(KeyAction.LEFT)
        self.controller.press(KeyAction.CHARACTER, "#")

        self.assertEqual(editor.get("1.0", "end-1c"), "a(#)")
        self.assertEqual(editor.index("insert"), "1.3")

    def test_actual_entry_selection_backspace_and_text_vertical_arrows(self):
        entry = ttk.Entry(self.host)
        entry.pack()
        entry.insert(0, "abcd")
        entry.selection_range(1, 3)
        entry.icursor(3)
        self.controller.show_for(entry)
        self.controller.press(KeyAction.CHARACTER, "X")
        self.controller.press(KeyAction.BACKSPACE)
        self.assertEqual(entry.get(), "ad")
        self.assertEqual(entry.index("insert"), 1)

        editor = tk.Text(self.host)
        editor.pack()
        editor.insert("1.0", "abc\ndefgh")
        editor.mark_set("insert", "2.4")
        self.controller.show_for(editor)
        self.controller.press(KeyAction.UP)
        self.assertEqual(editor.index("insert"), "1.3")
        self.controller.press(KeyAction.DOWN)
        self.assertEqual(editor.index("insert"), "2.3")

    def test_python_editor_can_be_written_only_through_virtual_keyboard(self):
        runner = PythonRunner(
            PythonRunnerSettings(
                cpu_time_seconds=0,
                memory_limit_mb=0,
                process_limit=0,
                file_descriptor_limit=0,
            )
        )
        screen = PythonScreen(self.host, runner)
        screen.pack(fill="both", expand=True)
        self.controller.show_for(screen._editor)

        _press_text(self.controller, "if ")
        self.controller.press(KeyAction.SHIFT)
        self.controller.press(KeyAction.CHARACTER, "t")
        _press_text(self.controller, "rue")
        self.controller.press(KeyAction.SYMBOLS)
        self.controller.press(KeyAction.CHARACTER, ":")
        self.controller.press(KeyAction.LETTERS)
        self.controller.press(KeyAction.ENTER)
        _press_text(self.controller, "print")
        self.controller.press(KeyAction.SYMBOLS)
        _press_text(self.controller, '("')
        self.controller.press(KeyAction.LETTERS)
        _press_text(self.controller, "ok")
        self.controller.press(KeyAction.SYMBOLS)
        _press_text(self.controller, '")')
        self.root.update()

        self.assertEqual(
            screen._editor.get("1.0", "end-1c"),
            'if True:\n    print("ok")',
        )
        self.assertTrue(screen.document.dirty)
        screen.close()
        screen.destroy()

    @patch("app.ui.network_screen.TouchInputDialog.ask", return_value="masked-secret")
    def test_wifi_secret_dialog_uses_shared_password_keyboard(self, ask):
        value = TouchSecretDialog.ask(self.host, "Wi-Fi", max_length=64)

        self.assertEqual(value, "masked-secret")
        spec = ask.call_args.kwargs["spec"]
        self.assertTrue(spec.secret)
        self.assertEqual(spec.max_length, 64)


def _characters(rows):
    return {
        key.value
        for row in rows
        for key in row
        if key.action is KeyAction.CHARACTER
    }


def _press_text(controller, text):
    for character in text:
        if character == " ":
            controller.press(KeyAction.SPACE)
        else:
            controller.press(KeyAction.CHARACTER, character)


if __name__ == "__main__":
    unittest.main()
