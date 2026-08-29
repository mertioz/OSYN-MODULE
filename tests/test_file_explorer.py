import tempfile
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.filesystem.explorer import FileExplorer
from app.ui.appliance_screens import is_python_entry_openable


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
        self.assertTrue(view.entries[0].permissions.startswith("d"))
        self.assertTrue(view.entries[1].owner)
        self.assertTrue(view.entries[1].group)

    def test_only_readable_python_files_are_candidates_for_python_editor(self):
        script = self.root / "tool.py"
        script.write_text("print('ok')\n", encoding="utf-8")
        entries = {entry.name: entry for entry in self.explorer.view().entries}

        self.assertTrue(is_python_entry_openable(entries["tool.py"]))
        self.assertFalse(is_python_entry_openable(entries["note.txt"]))
        self.assertFalse(is_python_entry_openable(entries["folder"]))

    def test_default_root_is_filesystem_root_and_home_is_user_home(self):
        explorer = FileExplorer(max_entries=1)
        expected_root = Path("/") if os.name == "posix" else Path(Path.home().anchor)

        self.assertEqual(explorer.root, expected_root.resolve())
        self.assertEqual(explorer.home, Path.home().resolve())

    def test_open_back_and_up_navigation_are_bounded(self):
        opened = self.explorer.open_directory("folder")

        self.assertEqual(opened.relative_path, "Home / folder")
        self.assertTrue(opened.can_go_back)
        self.assertTrue(opened.can_go_up)
        self.assertEqual(self.explorer.open_directory("nested").relative_path, "Home / folder/nested")
        self.assertEqual(self.explorer.back().relative_path, "Home / folder")
        self.assertEqual(self.explorer.up().relative_path, "Home")
        self.assertFalse(self.explorer.up().can_go_up)

    def test_root_and_home_shortcuts_are_distinct_and_history_aware(self):
        home = self.root / "folder"
        explorer = FileExplorer(self.root, home=home)

        root_view = explorer.go_root()
        home_view = explorer.go_home()

        self.assertEqual(root_view.current, self.root.resolve())
        self.assertEqual(str(root_view.relative_path), str(self.root.resolve()))
        self.assertEqual(home_view.relative_path, "Home")
        self.assertTrue(home_view.can_go_back)

    def test_permission_denied_is_a_clean_directory_state(self):
        with patch("app.filesystem.explorer.os.scandir", side_effect=PermissionError("denied")):
            view = self.explorer.view()

        self.assertEqual(view.entries, ())
        self.assertEqual(view.error, "Permission refusée")

    def test_opening_inaccessible_directory_keeps_path_and_allows_back(self):
        with patch("app.filesystem.explorer.os.scandir", side_effect=PermissionError("denied")):
            view = self.explorer.open_directory("folder")

        self.assertEqual(view.current, (self.root / "folder").resolve())
        self.assertEqual(view.error, "Permission refusée")
        self.assertTrue(view.can_go_back)

    def test_broken_symlink_is_visible_in_metadata_when_supported(self):
        link = self.root / "broken-link"
        try:
            link.symlink_to(self.root / "missing-target")
        except OSError as exc:
            self.skipTest(f"symlink indisponible: {exc}")

        entry = next(item for item in self.explorer.view().entries if item.name == link.name)

        self.assertEqual(entry.kind, "symlink")
        self.assertTrue(entry.broken_symlink)
        self.assertFalse(entry.can_open_directory)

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
