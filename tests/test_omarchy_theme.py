import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

try:
    from PySide6.QtTest import QTest
    import bulk_file_renamer as renamer
except ModuleNotFoundError as exc:
    if not exc.name.startswith("PySide6"):
        raise
    QTest = None


DARK_PALETTE = """
background = "#202430"
foreground = "#f0f4ff"
accent = "#a1c9ff"
selection_background = "#a1c9ff"
selection_foreground = "#f0f4ff"
"""
LIGHT_PALETTE = """
background = "#f8f4ef"
foreground = "#24262e"
accent = "#264c72"
selection = "#ccddef"
lighter_background = "#fffaf5"
"""


@unittest.skipIf(QTest is None, "PySide6 is required for the Omarchy theme tests")
class OmarchyThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = renamer.QApplication.instance() or renamer.QApplication(
            ["stack-renamer-test", "-platform", "offscreen", "-platformtheme", ""]
        )

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        self.state_home = home / "state"
        self.config_home = home / "config"
        environment = patch.dict(os.environ, {
            "XDG_STATE_HOME": str(self.state_home),
            "XDG_CONFIG_HOME": str(self.config_home),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.state_palette = self.palette_path(self.state_home)
        self.config_palette = self.palette_path(self.config_home)

    @staticmethod
    def palette_path(base):
        return base / "omarchy/current/theme/colors.toml"

    def write_palette(self, path, contents):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")

    def open_window(self):
        window = renamer.BulkRenamer()
        window.show()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def wait_for(self, predicate):
        deadline = monotonic() + 5
        while not predicate():
            self.assertLess(monotonic(), deadline, "Timed out waiting for theme refresh")
            QTest.qWait(10)

    def table_color(self, window, role="Base"):
        return window.table.palette().color(getattr(renamer.QPalette.ColorRole, role)).name()

    def test_active_theme_directory_replacement_and_watch_reattachment(self):
        self.write_palette(self.config_palette, LIGHT_PALETTE)
        self.write_palette(self.state_palette, DARK_PALETTE)
        window = self.open_window()
        self.assertEqual(self.table_color(window), "#202430")
        self.assertEqual(self.table_color(window, "Highlight"), "#a1c9ff")
        # The source selection text has low contrast against this highlight.
        self.assertNotEqual(self.table_color(window, "HighlightedText"), "#f0f4ff")

        theme = self.state_palette.parent
        replacement = theme.with_name("next-theme")
        self.write_palette(replacement / "colors.toml", LIGHT_PALETTE)
        theme.rename(theme.with_name("previous-theme"))
        replacement.rename(theme)
        self.wait_for(lambda: self.table_color(window) == "#f8f4ef")
        self.assertEqual(self.table_color(window, "Highlight"), "#ccddef")
        self.assertIn("background-color: #fffaf5", window.styleSheet())

        # Editing the new file in place requires a watch on its new inode.
        self.write_palette(self.state_palette, DARK_PALETTE)
        self.wait_for(lambda: self.table_color(window) == "#202430")

    def test_invalid_or_missing_palettes_restore_original_styles(self):
        role = renamer.QPalette.ColorRole
        original_palette = self.app.palette()
        self.addCleanup(self.app.setPalette, original_palette)
        dark_palette = renamer.QPalette(original_palette)
        dark_palette.setColor(role.Window, renamer.QColor("#242424"))
        self.app.setPalette(dark_palette)

        window = self.open_window()
        original_stylesheet = window.styleSheet()
        original_table = window.table.palette()
        self.assertIn("background-color: #3E444B", original_stylesheet)
        self.assertEqual(self.table_color(window), "#ffffff")

        self.write_palette(self.state_palette, DARK_PALETTE)
        self.write_palette(self.config_palette, LIGHT_PALETTE)
        self.wait_for(lambda: self.table_color(window) == "#202430")
        self.write_palette(self.state_palette, "background = [")
        self.wait_for(lambda: self.table_color(window) == "#f8f4ef")
        self.config_palette.unlink()
        self.wait_for(lambda: window.styleSheet() == original_stylesheet)
        self.assertEqual(window.table.palette(), original_table)
        self.assertEqual(window.palette().color(role.Window), dark_palette.color(role.Window))

        self.write_palette(self.state_palette, DARK_PALETTE)
        self.wait_for(lambda: self.table_color(window) == "#202430")
        self.state_palette.unlink()
        self.wait_for(lambda: window.styleSheet() == original_stylesheet)
        self.assertEqual(window.table.palette(), original_table)
