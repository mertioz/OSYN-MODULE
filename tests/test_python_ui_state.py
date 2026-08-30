import unittest

from app.python_runner.runner import ExecutionState
from app.ui.python_screen import PythonUIState, execution_controls, python_workspace_layout


class PythonUIStateTests(unittest.TestCase):
    def test_beginner_view_hides_file_tools_and_advanced_controls(self):
        state = PythonUIState()

        self.assertFalse(state.file_tools_open)
        self.assertFalse(state.advanced_open)
        self.assertEqual(state.toggle_files(), PythonUIState(True, False))
        self.assertEqual(state.toggle_advanced(), PythonUIState(False, True))

    def test_progressive_disclosure_keeps_only_one_secondary_panel_open(self):
        state = PythonUIState(True, False).toggle_advanced()

        self.assertEqual(state, PythonUIState(False, True))
    def test_1024x600_content_keeps_editor_and_console_usable(self):
        layout = python_workspace_layout()

        self.assertEqual((layout.width, layout.content_height), (1024, 434))
        self.assertGreaterEqual(layout.editor_width, 520)
        self.assertGreaterEqual(layout.console_width, 340)
        self.assertGreaterEqual(layout.workspace_height, 280)
        self.assertTrue(layout.usable)

    def test_invalid_layout_is_rejected(self):
        with self.assertRaises(ValueError):
            python_workspace_layout(width=0)

    def test_keyboard_reflow_keeps_python_workspace_visible(self):
        layout = python_workspace_layout(content_height=354)

        self.assertGreaterEqual(layout.workspace_height, 200)
        self.assertTrue(layout.usable)

    def test_run_and_stop_controls_follow_every_execution_state(self):
        expected = {
            ExecutionState.READY: (True, False),
            ExecutionState.RUNNING: (False, True),
            ExecutionState.STOPPING: (False, False),
            ExecutionState.SUCCEEDED: (True, False),
            ExecutionState.FAILED: (True, False),
            ExecutionState.CANCELLED: (True, False),
            ExecutionState.TIMED_OUT: (True, False),
        }

        for state, values in expected.items():
            with self.subTest(state=state):
                controls = execution_controls(state)
                self.assertEqual(
                    (controls.run_enabled, controls.stop_enabled), values
                )


if __name__ == "__main__":
    unittest.main()
