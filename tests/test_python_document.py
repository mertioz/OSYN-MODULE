import stat
import tempfile
import unittest
from pathlib import Path

from app.python_runner.document import (
    DocumentError,
    DocumentExistsError,
    DocumentPermissionError,
    PythonDocument,
)


class PythonDocumentTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = Path(self.temporary_directory.name)

    def test_open_edit_save_and_dirty_state(self):
        path = self.directory / "hello.py"
        path.write_text("print('one')\n", encoding="utf-8")
        document = PythonDocument()

        document.open(path)
        self.assertFalse(document.dirty)
        self.assertEqual(document.text, "print('one')\n")

        document.replace_text("print('two')\n")
        self.assertTrue(document.dirty)
        document.save()

        self.assertFalse(document.dirty)
        self.assertEqual(path.read_text(encoding="utf-8"), "print('two')\n")

    def test_new_clears_path_content_and_dirty_state(self):
        document = PythonDocument(text="changed", _saved_text="original")

        document.new()

        self.assertIsNone(document.path)
        self.assertEqual(document.text, "")
        self.assertFalse(document.dirty)

    def test_save_as_requires_explicit_overwrite(self):
        target = self.directory / "existing.py"
        target.write_text("old\n", encoding="utf-8")
        document = PythonDocument(text="new\n")

        with self.assertRaises(DocumentExistsError):
            document.save_as(target)

        document.save_as(target, overwrite=True)
        self.assertEqual(target.read_text(encoding="utf-8"), "new\n")

    def test_read_only_file_reports_clean_permission_error(self):
        target = self.directory / "protected.py"
        target.write_text("old\n", encoding="utf-8")
        target.chmod(stat.S_IREAD)
        self.addCleanup(target.chmod, stat.S_IREAD | stat.S_IWRITE)
        document = PythonDocument()
        document.open(target)
        document.replace_text("new\n")

        self.assertTrue(document.read_only)
        with self.assertRaisesRegex(DocumentPermissionError, "lecture seule"):
            document.save()
        self.assertEqual(target.read_text(encoding="utf-8"), "old\n")

    def test_non_python_and_missing_files_are_rejected(self):
        text = self.directory / "notes.txt"
        text.write_text("hello", encoding="utf-8")

        with self.assertRaisesRegex(DocumentError, r"\.py"):
            PythonDocument().open(text)
        with self.assertRaisesRegex(DocumentError, "introuvable"):
            PythonDocument().open(self.directory / "missing.py")

    def test_invalid_utf8_is_normalized(self):
        path = self.directory / "invalid.py"
        path.write_bytes(b"\xff\xfe")

        with self.assertRaisesRegex(DocumentError, "UTF-8"):
            PythonDocument().open(path)


if __name__ == "__main__":
    unittest.main()
