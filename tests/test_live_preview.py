import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic
from unittest.mock import patch

try:
    from PySide6.QtTest import QTest
    import bulk_file_renamer as renamer
except ModuleNotFoundError as exc:
    if not exc.name.startswith("PySide6"):
        raise
    QTest = None


@unittest.skipIf(QTest is None, "PySide6 is required for the live preview test")
class LivePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = renamer.QApplication.instance() or renamer.QApplication(
            ["nameforge-test", "-platform", "offscreen", "-platformtheme", ""]
        )

    def wait_for(self, predicate):
        deadline = monotonic() + 5
        while not predicate():
            self.assertLess(monotonic(), deadline, "Timed out waiting for preview")
            QTest.qWait(5)

    def test_superseded_worker_result_cannot_update_table_or_enable_rename(self):
        main_thread = get_ident()
        old_started, release_old = Event(), Event()
        new_started, release_new = Event(), Event()
        calculated = []
        worker_threads = []
        original = renamer.calculate_preview

        def delayed_preview(snapshot, _cancelled):
            prefix = snapshot.rules.prefix
            worker_threads.append(get_ident())
            calculated.append(prefix)
            # Finish the old result despite cancellation to exercise stale delivery.
            if prefix == "old-":
                old_started.set()
                release_old.wait(5)
            elif prefix == "new-":
                new_started.set()
                release_new.wait(5)
            return original(snapshot)

        with TemporaryDirectory() as directory:
            source = Path(directory) / "a.txt"
            source.write_bytes(b"original")
            window = renamer.BulkRenamer()
            try:
                window._add_paths([source])
                self.wait_for(lambda: window.applied_preview_revision == window.preview_revision)
                with patch.object(renamer, "calculate_preview", side_effect=delayed_preview), \
                        patch.object(window, "_render_preview", wraps=window._render_preview) as render:
                    window.prefix.setText("old-")
                    self.wait_for(old_started.is_set)
                    old_revision = window.preview_revision
                    window.prefix.setText("intermediate-")
                    window.prefix.setText("new-")
                    release_old.set()
                    self.wait_for(new_started.is_set)
                    render.assert_not_called()
                    self.assertFalse(window.rename_btn.isEnabled())
                    self.assertEqual(window.table.item(0, 2).text(), "a.txt")
                    window.rename_files()
                    self.assertEqual(source.read_bytes(), b"original")

                    release_new.set()
                    self.wait_for(lambda: window.rename_btn.isEnabled())
                    self.assertEqual(window.table.item(0, 2).text(), "new-a.txt")
                    render.assert_called_once()
                    stale = renamer.PreviewResult((("old-a.txt", "Ready"),), 1, 1, 0)
                    window._accept_preview(old_revision, stale)
                    self.assertEqual(window.table.item(0, 2).text(), "new-a.txt")
                    render.assert_called_once()
                    self.assertEqual(calculated, ["old-", "new-"])
                    self.assertTrue(all(thread != main_thread for thread in worker_threads))
            finally:
                release_old.set()
                release_new.set()
                window.close()
