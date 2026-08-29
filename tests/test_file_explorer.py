import tempfile
import unittest
from pathlib import Path

from app.filesystem.explorer import FileExplorer


class FileExplorerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "folder" / "nested").mkdir(parents=True)
        (self.root / "note.txt").write_text("OSYN", encoding="utf-8")
        (self.root / "folder" / "inside.bin").write_bytes(b"123456")
        self.explorer = FileExplorer(self.root)

    def test_view_sorts_folders_first_and_exposes_metadata(self):
        view = self.explorer.view()

        self.assertEqual([entry.name for entry in view.entries], ["folder", "note.txt"])
        self.assertTrue(view.entries[0].is_directory)
        self.assertEqual(view.entries[1].size_bytes, 4)
        self.assertTrue(view.entries[1].readable)
        self.assertEqual(view.relative_path, "Home")

    def test_open_back_and_up_navigation_are_bounded(self):
        opened = self.explorer.open_directory("folder")

        self.assertEqual(opened.relative_path, "Home / folder")
        self.assertTrue(opened.can_go_back)
        self.assertTrue(opened.can_go_up)
        self.assertEqual(self.explorer.open_directory("nested").relative_path, "Home / folder/nested")
        self.assertEqual(self.explorer.back().relative_path, "Home / folder")
        self.assertEqual(self.explorer.up().relative_path, "Home")
        self.assertFalse(self.explorer.up().can_go_up)

    def test_navigation_outside_user_root_is_refused_without_state_change(self):
        view = self.explorer.open_directory(self.root.parent)

        self.assertEqual(view.current, self.root.resolve())
        self.assertIn("en dehors", view.error)

    def test_file_cannot_be_opened_as_a_directory(self):
        view = self.explorer.open_directory("note.txt")

        self.assertEqual(view.current, self.root.resolve())
        self.assertIn("pas un dossier", view.error)

    def test_large_directory_is_bounded(self):
        for index in range(5):
            (self.root / f"item-{index}.txt").write_text("x", encoding="utf-8")

        view = FileExplorer(self.root, max_entries=3).view()

        self.assertEqual(len(view.entries), 3)
        self.assertTrue(view.truncated)


if __name__ == "__main__":
    unittest.main()
