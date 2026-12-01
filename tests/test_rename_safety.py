import errno
import importlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import bulk_file_renamer as renamer
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    # Exercise the filesystem code on systems without the GUI dependency.
    qt = SimpleNamespace(CheckState=SimpleNamespace(Checked=True))
    with patch.dict(sys.modules, {
        "PySide6": Mock(),
        "PySide6.QtCore": Mock(Qt=qt),
        "PySide6.QtGui": Mock(),
        "PySide6.QtWidgets": Mock(QMainWindow=object),
    }):
        renamer = importlib.import_module("bulk_file_renamer")


class Cell:
    def __init__(self, checked=True):
        self.checked = checked
        self.value = ""

    def checkState(self):
        return renamer.Qt.CheckState.Checked if self.checked else 0

    def setText(self, value):
        self.value = value

    def text(self):
        return self.value

    def setForeground(self, _color):
        pass


class Preview:
    checked_rows = renamer.BulkRenamer.checked_rows
    _accept_preview = renamer.BulkRenamer._accept_preview
    _render_preview = renamer.BulkRenamer._render_preview
    rename_files = renamer.BulkRenamer.rename_files
    refresh_paths_after_rename = renamer.BulkRenamer.refresh_paths_after_rename

    def __init__(self, files, targets, unchecked):
        self.files = files
        self.targets = targets
        self.preview_revision = self.applied_preview_revision = 0
        self.cells = [[Cell(row not in unchecked)] + [Cell() for _ in range(4)]
                      for row in range(len(files))]
        self.table = SimpleNamespace(
            item=lambda row, column: self.cells[row][column],
            rowCount=lambda: len(self.cells),
            blockSignals=Mock(return_value=False),
            setUpdatesEnabled=Mock(),
        )
        self.summary = Cell()
        self.rename_btn = Mock()

    def _snapshot_preview(self):
        targets = dict(zip(self.files, self.targets))
        rules = SimpleNamespace(
            apply_rules=lambda path, _: targets[path],
            num_restart_folder=False, num_start=1, num_inc=1,
        )
        return renamer.PreviewSnapshot(tuple(self.files), frozenset(self.checked_rows()), rules)

    def rebuild_table(self):
        pass

    def statuses(self):
        return [row[4].text() for row in self.cells]


class RenameSafetyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.dialog = Mock()
        self.dialog.StandardButton = SimpleNamespace(Yes=1, No=2)
        self.dialog.question.return_value = self.dialog.StandardButton.Yes
        dialogs = patch.object(renamer, "QMessageBox", self.dialog)
        dialogs.start()
        self.addCleanup(dialogs.stop)

    def preview(self, sources, targets, unchecked=()):
        for index, name in enumerate(sources):
            (self.folder / name).write_bytes(bytes([index + 1]))
        return Preview([self.folder / name for name in sources], targets, unchecked)

    def assert_files(self, expected):
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, expected)

    def test_unchecked_destination(self):
        preview = self.preview(["a", "b"], ["b", "b"], unchecked=(1,))
        preview.rename_files()
        self.assertEqual(preview.statuses(), ["Target exists", "Skipped"])
        self.dialog.question.assert_not_called()
        self.assert_files({"a": b"\x01", "b": b"\x02"})

    def test_unchanged_destination(self):
        preview = self.preview(["a", "b"], ["b", "b"])
        preview.rename_files()
        self.assertEqual(preview.statuses(), ["Target exists", "No change"])
        self.assert_files({"a": b"\x01", "b": b"\x02"})

    def test_destination_appears_during_confirmation(self):
        preview = self.preview(["a"], ["b"])

        def confirm(*_):
            (self.folder / "b").write_bytes(b"new file")
            return self.dialog.StandardButton.Yes

        self.dialog.question.side_effect = confirm
        preview.rename_files()
        self.dialog.critical.assert_called_once()
        self.assert_files({"a": b"\x01", "b": b"new file"})

    def test_ordinary_batch(self):
        preview = self.preview(["a", "b"], ["c", "d"])
        preview.rename_files()
        self.dialog.information.assert_called_once()
        self.assert_files({"c": b"\x01", "d": b"\x02"})

    def test_two_file_swap(self):
        preview = self.preview(["a", "b"], ["b", "a"])
        preview.rename_files()
        self.dialog.information.assert_called_once()
        self.assert_files({"b": b"\x01", "a": b"\x02"})

    def test_duplicate_targets(self):
        preview = self.preview(["a", "b"], ["c", "c"])
        preview.rename_files()
        self.assertEqual(preview.statuses(), ["Duplicate target", "Duplicate target"])
        self.dialog.question.assert_not_called()
        self.assert_files({"a": b"\x01", "b": b"\x02"})

    def test_partway_failure_restores_partial_swap(self):
        preview = self.preview(["a", "b"], ["b", "a"])
        real_rename = renamer.rename_noreplace
        failed = False

        def fail_second_final(source, destination):
            nonlocal failed
            if not failed and destination.name == "a":
                self.assertEqual((self.folder / "b").read_bytes(), b"\x01")
                failed = True
                raise OSError(errno.EIO, "Injected final rename failure")
            real_rename(source, destination)

        with patch.object(renamer, "rename_noreplace", side_effect=fail_second_final):
            preview.rename_files()
        self.dialog.critical.assert_called_once()
        self.assertIn("were restored", self.dialog.critical.call_args.args[2])
        self.assert_files({"a": b"\x01", "b": b"\x02"})

    def test_rollback_preserves_occupied_original_and_reports_staging_path(self):
        preview = self.preview(["a"], ["b"])
        real_rename = renamer.rename_noreplace

        def occupy_paths(source, destination):
            if destination.name == "b":
                (self.folder / "a").write_bytes(b"new original")
                destination.write_bytes(b"new destination")
            real_rename(source, destination)

        with patch.object(renamer, "rename_noreplace", side_effect=occupy_paths):
            preview.rename_files()
        [staged] = self.folder.glob(".__bulkrename_*")
        self.assertIn(f"{self.folder / 'a'} → {staged}", self.dialog.critical.call_args.args[2])
        self.assertEqual(preview.files, [staged])
        self.assert_files({"a": b"new original", "b": b"new destination", staged.name: b"\x01"})

    def test_staging_collision_preserves_occupant(self):
        preview = self.preview(["a"], ["b"])
        (self.folder / ".__bulkrename_collision").write_bytes(b"occupied")
        with patch.object(renamer.uuid, "uuid4", return_value=SimpleNamespace(hex="collision")):
            preview.rename_files()
        self.dialog.critical.assert_called_once()
        self.assert_files({"a": b"\x01", ".__bulkrename_collision": b"occupied"})

    def test_unsupported_safe_rename_stops_without_moving_file(self):
        preview = self.preview(["a"], ["b"])
        syscall = Mock(return_value=-1)
        with patch.object(renamer.ctypes, "CDLL", return_value=SimpleNamespace(renameat2=syscall)), \
                patch.object(renamer.ctypes, "get_errno", return_value=errno.EOPNOTSUPP):
            preview.rename_files()
        self.assertIn("unsupported by the kernel or filesystem", self.dialog.critical.call_args.args[2])
        self.assert_files({"a": b"\x01"})

    def test_dangling_symlink_destination(self):
        preview = self.preview(["a"], ["b"])
        link = self.folder / "b"
        link.symlink_to("missing")
        preview.rename_files()
        self.assertEqual(preview.statuses(), ["Target exists"])
        self.assertEqual(link.readlink(), Path("missing"))
        self.assertEqual((self.folder / "a").read_bytes(), b"\x01")

    def test_symlink_to_vacated_source_is_still_occupied(self):
        preview = self.preview(["a", "b"], ["link", "c"])
        link = self.folder / "link"
        link.symlink_to("b")
        preview.rename_files()
        self.assertEqual(preview.statuses(), ["Target exists", "Ready"])
        self.assertEqual(link.readlink(), Path("b"))
        self.assert_files({"a": b"\x01", "b": b"\x02", "link": b"\x02"})
