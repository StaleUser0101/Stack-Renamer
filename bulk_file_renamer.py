#!/usr/bin/env python3
import ctypes
import errno
import os
import re
import sys
import uuid
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from pathlib import Path
from threading import Event

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

from PySide6.QtCore import QEvent, QFileSystemWatcher, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStyle, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget
)


INVALID_FILENAME_CHARS = {"/", "\0"}
VERSION = "0.2.0"
AT_FDCWD = -100
RENAME_NOREPLACE = 1


def omarchy_palette_paths():
    home = Path.home()
    paths = []
    for variable, default in (("XDG_STATE_HOME", ".local/state"), ("XDG_CONFIG_HOME", ".config")):
        base = Path(os.environ.get(variable, ""))
        if not base.is_absolute():
            base = home / default
        paths.append(base / "omarchy/current/theme/colors.toml")
    return paths


def read_omarchy_palette(path):
    try:
        with path.open("rb") as stream:
            values = tomllib.load(stream)
    except (OSError, ValueError):
        return None

    colors = {
        key: value.lower() for key, value in values.items()
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
    }
    if "background" in colors and "foreground" in colors:
        return colors
    return None


def color_luminance(color):
    rgb = (int(color[offset:offset + 2], 16) / 255 for offset in (1, 3, 5))
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
              for value in rgb]
    return sum(weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), linear))


def readable_color(preferred, background, *alternatives):
    base = color_luminance(background)
    for color in (preferred, *alternatives, "#000000", "#ffffff"):
        luminance = color_luminance(color)
        if (max(base, luminance) + 0.05) / (min(base, luminance) + 0.05) >= 4.5:
            return color


def rename_noreplace(source: Path, destination: Path):
    """Move a directory entry atomically, failing if the destination exists."""
    if sys.platform != "linux":
        raise OSError("Safe renaming requires Linux renameat2 (RENAME_NOREPLACE).")
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise OSError("Safe renaming is unavailable: libc does not expose renameat2.") from exc
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                          ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    if renameat2(AT_FDCWD, os.fsencode(source), AT_FDCWD,
                 os.fsencode(destination), RENAME_NOREPLACE) == 0:
        return
    error = ctypes.get_errno()
    if error in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
        raise OSError(
            f"Safe renaming is unsupported by the kernel or filesystem "
            f"(renameat2 with RENAME_NOREPLACE): {source} → {destination}"
        )
    raise OSError(error, os.strerror(error), str(source), None, str(destination))


def strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch)
    )


def int_to_roman(num: int) -> str:
    if num <= 0:
        return str(num)
    pairs = [
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
        (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
        (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ]
    result = []
    for value, symbol in pairs:
        while num >= value:
            result.append(symbol)
            num -= value
    return "".join(result)


def int_to_letters(num: int) -> str:
    # 1=A, 26=Z, 27=AA
    if num <= 0:
        return str(num)
    out = []
    while num:
        num -= 1
        out.append(chr(ord("A") + (num % 26)))
        num //= 26
    return "".join(reversed(out))


@dataclass(frozen=True)
class RenameRules:
    include_ext: bool
    regex_box: bool
    regex_match: str
    regex_case: bool
    regex_replace: str
    name_mode: str
    name_box: bool
    name_text: str
    replace_find: str
    replace_box: bool
    replace_with: str
    replace_first: bool
    replace_case: bool
    case_mode: str
    case_box: bool
    case_exceptions: str
    remove_box: bool
    remove_first: int
    remove_last: int
    remove_from: int
    remove_to: int
    remove_chars: str
    remove_words: str
    remove_digits: bool
    remove_symbols: bool
    remove_accents: bool
    crop_text: str
    crop_mode: str
    trim_spaces: bool
    collapse_spaces: bool
    add_box: bool
    underscore_to_space: bool
    hyphen_to_space: bool
    prefix: str
    suffix: str
    insert_text: str
    insert_pos: int
    date_box: bool
    date_mode: str
    date_separator: str
    date_place: str
    date_pos: int
    numbering_box: bool
    num_mode: str
    num_sep: str
    num_pos: int
    date_format: str
    date_custom: str
    num_type: str
    num_case: str
    num_pad: int
    num_restart_folder: bool
    num_start: int
    num_inc: int

    def split_name(self, path: Path):
        if self.include_ext:
            return path.name, ""
        return path.stem, path.suffix

    def apply_rules(self, path: Path, seq_value: int) -> str:
        name, ext = self.split_name(path)

        # (1) RegEx
        if self.regex_box and self.regex_match:
            flags = 0 if self.regex_case else re.IGNORECASE
            try:
                name = re.sub(
                    self.regex_match,
                    self.regex_replace,
                    name,
                    flags=flags,
                )
            except re.error:
                pass

        # (2) Name
        mode = self.name_mode if self.name_box else "Keep"
        if mode == "Fixed text":
            name = self.name_text
        elif mode == "Remove":
            name = ""

        # (3) Replace
        find_text = self.replace_find if self.replace_box else ""
        if find_text:
            repl = self.replace_with
            count = 1 if self.replace_first else 0
            if self.replace_case:
                name = name.replace(find_text, repl, count)
            else:
                name = re.sub(
                    re.escape(find_text),
                    lambda _m: repl,
                    name,
                    count=count,
                    flags=re.IGNORECASE,
                )

        # (4) Case
        case_mode = self.case_mode if self.case_box else "Same"
        if case_mode == "lowercase":
            name = name.lower()
        elif case_mode == "UPPERCASE":
            name = name.upper()
        elif case_mode == "Title Case":
            name = name.title()
        elif case_mode == "Sentence case":
            name = name[:1].upper() + name[1:].lower() if name else name
        elif case_mode == "sWAP cASE":
            name = name.swapcase()

        if self.case_box and case_mode != "Same":
            exceptions = [
                word.strip() for word in self.case_exceptions.split(",")
                if word.strip()
            ]
            for word in exceptions:
                name = re.sub(rf"\b{re.escape(word)}\b", word, name, flags=re.IGNORECASE)

        # (5) Remove
        remove_enabled = self.remove_box
        first_n = self.remove_first
        last_n = self.remove_last
        if remove_enabled and first_n:
            name = name[first_n:]
        if remove_enabled and last_n:
            name = name[:-last_n] if last_n < len(name) else ""

        start = self.remove_from
        end = self.remove_to
        if remove_enabled and start > 0 and end >= start:
            # Positions are 1-based and inclusive.
            name = name[:start - 1] + name[end:]

        chars = self.remove_chars
        if remove_enabled and chars:
            name = name.translate(str.maketrans("", "", chars))

        words = [w.strip() for w in self.remove_words.split(",") if w.strip()]
        if remove_enabled:
            for word in words:
                name = re.sub(re.escape(word), "", name, flags=re.IGNORECASE)

        if remove_enabled and self.remove_digits:
            name = re.sub(r"\d", "", name)
        if remove_enabled and self.remove_symbols:
            name = "".join(ch for ch in name if ch.isalnum() or ch.isspace())
        if remove_enabled and self.remove_accents:
            name = strip_accents(name)

        crop_text = self.crop_text
        crop_mode = self.crop_mode
        if remove_enabled and crop_text and crop_text in name:
            if crop_mode == "Keep before text":
                name = name.split(crop_text, 1)[0]
            elif crop_mode == "Keep after text":
                name = name.split(crop_text, 1)[1]

        if remove_enabled and self.trim_spaces:
            name = name.strip()
        if remove_enabled and self.collapse_spaces:
            name = re.sub(r"\s+", " ", name)

        # (7) Add
        add_enabled = self.add_box
        if add_enabled and self.underscore_to_space:
            name = name.replace("_", " ")
        if add_enabled and self.hyphen_to_space:
            name = name.replace("-", " ")

        if add_enabled and self.prefix:
            name = self.prefix + name
        if add_enabled and self.suffix:
            name = name + self.suffix
        if add_enabled and self.insert_text:
            pos = min(self.insert_pos, len(name))
            name = name[:pos] + self.insert_text + name[pos:]

        # (8) Auto date
        if self.date_box and self.date_mode != "None":
            date_text = self.get_date_text(path)
            if date_text:
                sep = self.date_separator
                place = self.date_place
                if place == "Prefix":
                    name = date_text + (sep if name else "") + name
                elif place == "Suffix":
                    name = name + (sep if name else "") + date_text
                else:
                    pos = min(self.date_pos, len(name))
                    insert = date_text
                    if sep:
                        insert = sep + insert + sep
                    name = name[:pos] + insert + name[pos:]

        # (10) Numbering
        if self.numbering_box and self.num_mode != "None":
            num_text = self.format_number(seq_value)
            sep = self.num_sep
            mode = self.num_mode
            if mode == "Prefix":
                name = num_text + (sep if name else "") + name
            elif mode == "Suffix":
                name = name + (sep if name else "") + num_text
            else:
                pos = min(self.num_pos, len(name))
                insert = num_text
                if sep:
                    insert = sep + insert + sep
                name = name[:pos] + insert + name[pos:]

        return name + ext

    def get_date_text(self, path: Path) -> str:
        try:
            st = path.stat()
            source = self.date_mode
            if source == "Modified":
                ts = st.st_mtime
            elif source == "Accessed":
                ts = st.st_atime
            else:
                ts = getattr(st, "st_birthtime", st.st_ctime)

            from datetime import datetime
            dt = datetime.fromtimestamp(ts)
            fmt_mode = self.date_format
            formats = {
                "YYYY-MM-DD": "%Y-%m-%d",
                "YMD": "%Y%m%d",
                "DMY": "%d%m%Y",
                "MDY": "%m%d%Y",
            }
            fmt = self.date_custom if fmt_mode == "Custom" else formats[fmt_mode]
            return dt.strftime(fmt)
        except (OSError, ValueError):
            return ""

    def format_number(self, value: int) -> str:
        kind = self.num_type
        if kind == "Hexadecimal":
            sign = "-" if value < 0 else ""
            text = sign + format(abs(value), "X")
        elif kind == "Roman numerals":
            text = int_to_roman(value)
        elif kind == "Letters":
            text = int_to_letters(value)
        else:
            text = str(value)

        if self.num_case == "Lower":
            text = text.lower()
        else:
            text = text.upper()

        pad = self.num_pad
        if pad > 0:
            if text.startswith("-"):
                text = "-" + text[1:].zfill(pad)
            else:
                text = text.zfill(pad)
        return text

@dataclass(frozen=True)
class PreviewSnapshot:
    files: tuple[Path, ...]
    checked: frozenset[int]
    rules: RenameRules


@dataclass(frozen=True)
class PreviewResult:
    rows: tuple[tuple[str, str], ...]
    selected: int
    changed: int
    errors: int


def calculate_preview(snapshot: PreviewSnapshot, cancelled: Event | None = None):
    files, checked, rules = snapshot.files, snapshot.checked, snapshot.rules
    resolved_folders = {}
    names = []
    folders = []
    vacated_paths = set()
    target_counts = {}
    folder_counters = {}
    global_index = 0
    for row, path in enumerate(files):
        if cancelled is not None and cancelled.is_set():
            return None
        name = path.name
        folder = None
        if row in checked:
            parent = path.parent
            if parent not in resolved_folders:
                resolved_folders[parent] = parent.resolve()
            folder = resolved_folders[parent]
            if rules.num_restart_folder:
                index = folder_counters.get(folder, 0)
                folder_counters[folder] = index + 1
            else:
                index = global_index
                global_index += 1
            name = rules.apply_rules(path, rules.num_start + index * rules.num_inc)
            if (name != path.name and name and name not in (".", "..")
                    and not any(ch in name for ch in INVALID_FILENAME_CHARS)):
                vacated_paths.add(folder / path.name)
                key = (folder, name.casefold())
                target_counts[key] = target_counts.get(key, 0) + 1
        folders.append(folder)
        names.append(name)

    rows = []
    changed = errors = 0
    for row, (path, name, folder) in enumerate(zip(files, names, folders)):
        if cancelled is not None and cancelled.is_set():
            return None
        if row not in checked:
            status = "Skipped"
        elif not name or name in (".", ".."):
            status = "Invalid name"
        elif any(ch in name for ch in INVALID_FILENAME_CHARS):
            status = "Invalid character"
        elif name == path.name:
            status = "No change"
        else:
            target = folder / name
            if os.path.lexists(target) and target not in vacated_paths:
                status = "Target exists"
            elif target_counts[(folder, name.casefold())] > 1:
                status = "Duplicate target"
            else:
                status = "Ready"
        changed += status == "Ready"
        errors += status in PREVIEW_ERRORS
        rows.append((name, status))
    return PreviewResult(tuple(rows), len(checked), changed, errors)


PREVIEW_ERRORS = frozenset(("Invalid name", "Invalid character", "Duplicate target", "Target exists"))


class ModuleScrollArea(QScrollArea):
    def __init__(self, panel):
        super().__init__()
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.horizontalScrollBar().setObjectName("moduleHorizontalScroll")
        self.setWidget(panel)
        panel.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        panel.installEventFilter(self)
        self._fit_panel()

    def _fit_panel(self):
        panel = self.widget()
        if panel is None:
            return
        hint = panel.sizeHint()
        panel.setMinimumWidth(hint.width())
        panel.setFixedHeight(hint.height())
        needs_scrollbar = self.width() < hint.width()
        policy = (Qt.ScrollBarPolicy.ScrollBarAlwaysOn if needs_scrollbar
                  else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(policy)
        bar_height = self.horizontalScrollBar().sizeHint().height() if needs_scrollbar else 0
        self.setFixedHeight(hint.height() + bar_height)

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self._fit_panel()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_panel()


class BulkRenamer(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Stack Renamer")
        self.resize(1800, 900)
        self.files = []
        self.preview_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Stack Renamer preview")
        self.preview_job = None
        self.preview_revision = 0
        self.applied_preview_revision = -1
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._start_preview)
        self.preview_poll = QTimer(self)
        self.preview_poll.setInterval(8)
        self.preview_poll.timeout.connect(self._finish_preview)

        root = QWidget()
        root.setObjectName("appSurface")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)

        heading = QHBoxLayout()
        title = QLabel("Stack Renamer")
        title_font = title.font()
        title_font.setBold(True)
        title_font.setPointSizeF(max(13, title_font.pointSizeF() + 3))
        title.setFont(title_font)
        heading.addWidget(title)
        version = QLabel(f"v{VERSION}")
        version.setObjectName("appVersion")
        heading.addWidget(version, alignment=Qt.AlignmentFlag.AlignVCenter)
        heading.addStretch()
        main.addLayout(heading)
        # File controls
        top = QHBoxLayout()
        self.add_files_btn = QPushButton("Add Files")
        self.add_folder_btn = QPushButton("Add Folder")
        self.remove_btn = QPushButton("Remove Selected")
        self.clear_btn = QPushButton("Clear List")
        top.addWidget(self.add_files_btn)
        top.addWidget(self.add_folder_btn)
        top.addWidget(self.remove_btn)
        top.addWidget(self.clear_btn)
        top.addStretch(1)

        self.include_ext = QCheckBox("Apply rename rules to extension")
        self.include_ext.setToolTip(
            "Normally the file extension is preserved and only the base filename is changed."
        )
        top.addWidget(self.include_ext)
        main.addLayout(top)

        # The rules and the preview have independent scroll areas.
        self.module_panel = QWidget()
        module_grid = QGridLayout(self.module_panel)
        module_grid.setContentsMargins(0, 0, 0, 0)
        module_grid.setSpacing(8)

        self.regex_box = self._build_regex_box()
        self.name_box = self._build_name_box()
        self.replace_box = self._build_replace_box()
        self.case_box = self._build_case_box()
        self.remove_box = self._build_remove_box()
        self.add_box = self._build_add_box()
        self.date_box = self._build_date_box()
        self.numbering_box = self._build_numbering_box()

        columns = (
            (self.regex_box, self.name_box), (self.replace_box, self.case_box),
            (self.remove_box,), (self.add_box,), (self.date_box,), (self.numbering_box,),
        )
        for index, boxes in enumerate(columns):
            module_grid.setColumnStretch(index, 1)
            for row, box in enumerate(boxes):
                module_grid.addWidget(box, row, index, 2 if len(boxes) == 1 else 1, 1)

        # Preview table
        self.table = QTableWidget(0, 5)
        self.theme_paths = omarchy_palette_paths()
        self.theme_colors = None
        self.theme_watcher = QFileSystemWatcher(self)
        self.theme_timer = QTimer(self)
        self.theme_timer.setSingleShot(True)
        self.theme_timer.setInterval(100)
        self.theme_timer.timeout.connect(self._reload_theme)
        self.theme_watcher.directoryChanged.connect(self._schedule_theme_reload)
        self.theme_watcher.fileChanged.connect(self._schedule_theme_reload)
        QApplication.instance().paletteChanged.connect(self._apply_palette_style)
        self._reload_theme()
        self.table.setHorizontalHeaderLabels(
            ["Use", "Original name", "Preview", "Folder", "Status"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        # Use logical pixels from the active font and style. Keeping this
        # section fixed avoids remeasuring rows as their status text changes.
        status_labels = (
            "Skipped", "Invalid name", "Invalid character", "No change",
            "Target exists", "Duplicate target", "Ready",
        )
        metrics = self.table.fontMetrics()
        text_width = max(metrics.horizontalAdvance(label) for label in status_labels)
        focus_margin = self.table.style().pixelMetric(
            QStyle.PixelMetric.PM_FocusFrameHMargin, None, self.table
        )
        padding = max(12, 2 * (focus_margin + 1) + 1)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(4, max(header.sectionSizeHint(4), text_width + padding))
        self.table.itemChanged.connect(self._table_item_changed)

        self.module_scroll = ModuleScrollArea(self.module_panel)
        main.addWidget(self.module_scroll)
        preview_rows = 4 * self.table.verticalHeader().defaultSectionSize()
        self.table.setMinimumHeight(header.sizeHint().height() + preview_rows + 2 * self.table.frameWidth())
        main.addWidget(self.table, 1)

        # Bottom buttons
        bottom = QHBoxLayout()
        self.summary = QLabel("0 files")
        self.reset_btn = QPushButton("Reset Rules")
        self.refresh_btn = QPushButton("Refresh Preview")
        self.rename_btn = QPushButton("Rename Files")
        self.rename_btn.setDefault(True)
        bottom.addWidget(self.summary)
        bottom.addStretch(1)
        bottom.addWidget(self.reset_btn)
        bottom.addWidget(self.refresh_btn)
        bottom.addWidget(self.rename_btn)
        main.addLayout(bottom)

        self.add_files_btn.clicked.connect(self.add_files)
        self.add_folder_btn.clicked.connect(self.add_folder)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear_files)
        self.refresh_btn.clicked.connect(self.update_preview)
        self.reset_btn.clicked.connect(self.reset_rules)
        self.rename_btn.clicked.connect(self.rename_files)

        self._connect_rule_widgets()
        self.update_preview()

    def _schedule_theme_reload(self, _path):
        self.theme_timer.start()

    def _reload_theme(self):
        # The active directory and its files can be replaced while keeping their paths.
        watched = self.theme_watcher.directories() + self.theme_watcher.files()
        if watched:
            self.theme_watcher.removePaths(watched)
        paths = set()
        for path in self.theme_paths:
            base = path.parents[3]
            while not base.exists() and base != base.parent:
                base = base.parent
            for candidate in (path, *path.parents):
                if candidate.exists():
                    paths.add(str(candidate))
                if candidate == base:
                    break
        if paths:
            self.theme_watcher.addPaths(sorted(paths))

        self.theme_colors = None
        for path in self.theme_paths:
            self.theme_colors = read_omarchy_palette(path)
            if self.theme_colors is not None:
                break
        self._apply_palette_style(QApplication.palette())

    def _apply_palette_style(self, palette):
        dark = palette.color(QPalette.ColorRole.Window).lightness() < 128
        border = "#8796a3" if dark else "#627384"
        accent = "#63d7cc" if dark else "#116863"
        surface = "QWidget#appSurface { background-color: #3E444B; }" if dark else ""
        fill = "#3E444B" if dark else "palette(base)"
        disabled_fill = fill if dark else "palette(window)"
        placeholder = "QLineEdit { placeholder-text-color: #BEC8D1; }" if dark else ""
        scrollbar_track, scrollbar_handle, scrollbar_hover = "#272C32", "#63D7CC", "#83E7DD"
        table_base, table_text = "#FFFFFF", "#111111"
        selection_base, selection_text = "#D2EFEB", table_text
        grid, header_border, header_base, table_focus = "#D5DADD", "#979FA8", "#EEEEEE", "#116863"
        input_text, disabled_text = "palette(text)", "palette(mid)"
        # Keep native table checkboxes on the original light palette by default.
        table_palette = QPalette(QColor("#eeeeee"), QColor("#ffffff"))
        window_palette = QPalette()

        if self.theme_colors is not None:
            colors = self.theme_colors
            background = colors["background"]
            foreground = readable_color(colors["foreground"], background)
            control_base = colors.get("lighter_background", background)
            control_text = readable_color(foreground, control_base)
            accent = readable_color(colors.get("accent", foreground), background, foreground)
            border = readable_color(colors.get("accent", control_text), control_base, control_text)
            selection_base = colors.get("selection_background", colors.get("selection", accent))
            selection_text = readable_color(colors.get("selection_foreground", foreground),
                                            selection_base, foreground)
            header_base = colors.get("dark_background", control_base)
            header_text = readable_color(foreground, header_base)
            header_border = readable_color(border, header_base, header_text)
            grid = border
            surface = f"QWidget#appSurface {{ background-color: {background}; }}"
            placeholder = f"QLineEdit {{ placeholder-text-color: {control_text}; }}"
            fill = disabled_fill = control_base
            input_text = disabled_text = control_text
            scrollbar_track, scrollbar_handle, scrollbar_hover = background, accent, foreground
            table_base, table_text, table_focus = background, foreground, accent

            roles = {
                "Window": background, "WindowText": foreground,
                "Base": control_base, "AlternateBase": control_base, "Text": control_text,
                "Button": control_base, "ButtonText": control_text,
                "Highlight": selection_base, "HighlightedText": selection_text,
                "PlaceholderText": control_text, "ToolTipBase": control_base,
                "ToolTipText": control_text, "BrightText": foreground,
                "Light": border, "Midlight": border, "Mid": border, "Dark": border,
                "Shadow": border,
            }
            for role, color in roles.items():
                window_palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
            table_palette = QPalette(window_palette)
            table_palette.setColor(QPalette.ColorRole.Base, QColor(table_base))
            table_palette.setColor(QPalette.ColorRole.AlternateBase, QColor(table_base))
            table_palette.setColor(QPalette.ColorRole.Text, QColor(table_text))
        else:
            header_text = table_text

        self.setPalette(window_palette)
        self.table.setPalette(table_palette)
        self.setStyleSheet(surface + placeholder + f"""
            QLabel#appVersion {{ color: {accent}; }}
            QScrollBar#moduleHorizontalScroll:horizontal {{
                height: 16px;
                margin: 0;
                background: {scrollbar_track};
            }}
            QScrollBar#moduleHorizontalScroll::handle:horizontal {{
                min-width: 32px;
                background: {scrollbar_handle};
                border: 2px solid {scrollbar_track};
                border-radius: 6px;
            }}
            QScrollBar#moduleHorizontalScroll::handle:horizontal:hover {{
                background: {scrollbar_hover};
            }}
            QScrollBar#moduleHorizontalScroll::add-line:horizontal,
            QScrollBar#moduleHorizontalScroll::sub-line:horizontal {{
                width: 0;
            }}
            QScrollBar#moduleHorizontalScroll::add-page:horizontal,
            QScrollBar#moduleHorizontalScroll::sub-page:horizontal {{
                background: transparent;
            }}
            QTableWidget {{
                background-color: {table_base};
                alternate-background-color: {table_base};
                color: {table_text};
                selection-background-color: {selection_base};
                selection-color: {selection_text};
                gridline-color: {grid};
            }}
            QLineEdit, QComboBox, QSpinBox {{
                color: {input_text};
                background-color: {fill};
                border: 1px solid {border};
                border-radius: 3px;
                padding: 1px 3px;
            }}
            QSpinBox QLineEdit {{ border: none; padding: 0; }}
            QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
                color: {disabled_text};
                background-color: {disabled_fill};
            }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
            QPushButton:focus {{
                border: 2px solid {accent};
            }}
            QTableWidget:focus {{ border: 2px solid {table_focus}; }}
            QHeaderView::section {{
                color: {header_text};
                background-color: {header_base};
                border: none;
                border-bottom: 1px solid {header_border};
                border-right: 1px solid {header_border};
                padding: 3px 5px;
                font-weight: bold;
            }}
        """)

    def _module_box(self, title, reset_callback):
        box = QGroupBox(title)
        box.setSizePolicy(QSizePolicy.Policy.Minimum, box.sizePolicy().verticalPolicy())
        box.setAutoFillBackground(True)
        box.setCheckable(True)
        box.setChecked(True)
        form = QFormLayout(box)
        form.setContentsMargins(8, 8, 8, 8)
        form.setHorizontalSpacing(7)
        form.setVerticalSpacing(5)

        reset = QPushButton("R")
        reset.setFixedSize(25, 23)
        reset.setToolTip(f"Reset {title.split(' (', 1)[0]} settings")
        reset.clicked.connect(reset_callback)
        reset_row = QHBoxLayout()
        reset_row.setContentsMargins(0, 0, 0, 0)
        reset_row.addStretch(1)
        reset_row.addWidget(reset)
        form.addRow(reset_row)
        return box, form

    def _build_regex_box(self):
        box, form = self._module_box("RegEx (1)", self.reset_regex)
        self.regex_match = QLineEdit()
        self.regex_replace = QLineEdit()
        self.regex_case = QCheckBox("Match case")
        form.addRow("Match:", self.regex_match)
        form.addRow("Replace:", self.regex_replace)
        form.addRow(self.regex_case)
        return box

    def _build_name_box(self):
        box, form = self._module_box("Name (2)", self.reset_name)
        self.name_mode = QComboBox()
        self.name_mode.addItems(["Keep", "Fixed text", "Remove"])
        self.name_text = QLineEdit()
        self.name_text.setPlaceholderText("Used when mode is Fixed text")
        form.addRow("Mode:", self.name_mode)
        form.addRow("Text:", self.name_text)
        return box

    def _build_replace_box(self):
        box, form = self._module_box("Replace (3)", self.reset_replace)
        self.replace_find = QLineEdit()
        self.replace_with = QLineEdit()
        self.replace_case = QCheckBox("Match case")
        self.replace_first = QCheckBox("First occurrence only")
        form.addRow("Replace:", self.replace_find)
        form.addRow("With:", self.replace_with)
        form.addRow(self.replace_case)
        form.addRow(self.replace_first)
        return box

    def _build_case_box(self):
        box, form = self._module_box("Case (4)", self.reset_case)
        self.case_mode = QComboBox()
        self.case_mode.addItems(
            ["Same", "lowercase", "UPPERCASE", "Title Case", "Sentence case", "sWAP cASE"]
        )
        self.case_exceptions = QLineEdit()
        self.case_exceptions.setPlaceholderText("Optional comma-separated words")
        form.addRow("Mode:", self.case_mode)
        form.addRow("Except:", self.case_exceptions)
        return box

    def _build_remove_box(self):
        box, form = self._module_box("Remove (5)", self.reset_remove)
        self.remove_first = QSpinBox()
        self.remove_last = QSpinBox()
        self.remove_first.setRange(0, 9999)
        self.remove_last.setRange(0, 9999)
        ends = QHBoxLayout()
        ends.addWidget(QLabel("First"))
        ends.addWidget(self.remove_first)
        ends.addWidget(QLabel("Last"))
        ends.addWidget(self.remove_last)
        form.addRow("Ends:", ends)

        self.remove_from = QSpinBox()
        self.remove_to = QSpinBox()
        for w in (self.remove_from, self.remove_to):
            w.setRange(0, 9999)
            w.setSpecialValueText("Off")
        positions = QHBoxLayout()
        positions.addWidget(QLabel("From"))
        positions.addWidget(self.remove_from)
        positions.addWidget(QLabel("to"))
        positions.addWidget(self.remove_to)
        form.addRow("Range:", positions)

        self.remove_chars = QLineEdit()
        self.remove_words = QLineEdit()
        self.remove_chars.setPlaceholderText("Characters to remove, e.g. _-()")
        self.remove_words.setPlaceholderText("Comma-separated words")
        self.remove_digits = QCheckBox("Digits")
        self.remove_symbols = QCheckBox("Symbols")
        self.remove_accents = QCheckBox("Accents")
        form.addRow("Characters:", self.remove_chars)
        form.addRow("Words:", self.remove_words)
        filters = QHBoxLayout()
        filters.addWidget(self.remove_digits)
        filters.addWidget(self.remove_symbols)
        filters.addWidget(self.remove_accents)
        filters.addStretch(1)
        form.addRow(filters)

        self.crop_mode = QComboBox()
        self.crop_mode.addItems(["None", "Keep before text", "Keep after text"])
        self.crop_text = QLineEdit()
        self.trim_spaces = QCheckBox("Trim edges")
        self.collapse_spaces = QCheckBox("Collapse spaces")
        crop = QHBoxLayout()
        crop.addWidget(self.crop_mode)
        crop.addWidget(self.crop_text)
        form.addRow("Crop:", crop)
        trim = QHBoxLayout()
        trim.addWidget(self.trim_spaces)
        trim.addWidget(self.collapse_spaces)
        trim.addStretch(1)
        form.addRow(trim)
        return box

    def _build_add_box(self):
        box, form = self._module_box("Add (7)", self.reset_add)
        self.prefix = QLineEdit()
        self.suffix = QLineEdit()
        self.insert_text = QLineEdit()
        self.insert_pos = QSpinBox()
        self.insert_pos.setRange(0, 9999)
        form.addRow("Prefix:", self.prefix)
        form.addRow("Suffix:", self.suffix)
        form.addRow("Insert:", self.insert_text)
        form.addRow("At position:", self.insert_pos)

        self.underscore_to_space = QCheckBox("Underscores to spaces")
        self.hyphen_to_space = QCheckBox("Hyphens to spaces")
        spacing = QVBoxLayout()
        spacing.setSpacing(2)
        spacing.addWidget(self.underscore_to_space)
        spacing.addWidget(self.hyphen_to_space)
        form.addRow(spacing)
        return box

    def _build_date_box(self):
        box, form = self._module_box("Auto Date (8)", self.reset_date)
        self.date_mode = QComboBox()
        self.date_mode.addItems(["None", "Created", "Modified", "Accessed"])
        self.date_place = QComboBox()
        self.date_place.addItems(["Prefix", "Suffix", "Insert"])
        self.date_format = QComboBox()
        self.date_format.addItems(["YYYY-MM-DD", "YMD", "DMY", "MDY", "Custom"])
        self.date_custom = QLineEdit("%Y-%m-%d")
        self.date_separator = QLineEdit("_")
        self.date_separator.setMaxLength(8)
        self.date_pos = QSpinBox()
        self.date_pos.setRange(0, 9999)
        form.addRow("Date source:", self.date_mode)
        form.addRow("Placement:", self.date_place)
        form.addRow("Format:", self.date_format)
        form.addRow("Custom strftime:", self.date_custom)
        form.addRow("Separator:", self.date_separator)
        form.addRow("Insert position:", self.date_pos)
        return box

    def _build_numbering_box(self):
        box, form = self._module_box("Numbering (10)", self.reset_numbering)
        self.num_mode = QComboBox()
        self.num_mode.addItems(["None", "Prefix", "Suffix", "Insert"])
        self.num_pos = QSpinBox()
        self.num_pos.setRange(0, 9999)
        self.num_start = QSpinBox()
        self.num_start.setRange(-999999, 999999)
        self.num_start.setValue(1)
        self.num_inc = QSpinBox()
        self.num_inc.setRange(-999999, 999999)
        self.num_inc.setValue(1)
        self.num_pad = QSpinBox()
        self.num_pad.setRange(0, 12)
        self.num_sep = QLineEdit("_")
        self.num_sep.setMaxLength(8)
        self.num_type = QComboBox()
        self.num_type.addItems(["Base 10 (Decimal)", "Hexadecimal", "Roman numerals", "Letters"])
        self.num_case = QComboBox()
        self.num_case.addItems(["Upper", "Lower"])
        self.num_restart_folder = QCheckBox("Restart per folder")
        self.num_restart_folder.setToolTip("Restart numbering for each folder.")
        form.addRow("Mode:", self.num_mode)
        form.addRow("At position:", self.num_pos)
        form.addRow("Start:", self.num_start)
        form.addRow("Increment:", self.num_inc)
        form.addRow("Pad width:", self.num_pad)
        form.addRow("Separator:", self.num_sep)
        form.addRow("Type:", self.num_type)
        form.addRow("Case:", self.num_case)
        form.addRow(self.num_restart_folder)
        return box

    def _connect_rule_widgets(self):
        self.rule_readers = {}
        for field in fields(RenameRules):
            widget = getattr(self, field.name)
            if isinstance(widget, QLineEdit):
                reader, signal = widget.text, widget.textChanged
            elif isinstance(widget, QComboBox):
                reader, signal = widget.currentText, widget.currentIndexChanged
            elif isinstance(widget, QSpinBox):
                reader, signal = widget.value, widget.valueChanged
            else:
                reader, signal = widget.isChecked, widget.toggled
            self.rule_readers[field.name] = reader
            signal.connect(self.schedule_preview)

    def _invalidate_preview(self):
        self.preview_revision += 1
        self.rename_btn.setEnabled(False)
        if self.preview_job is not None:
            self.preview_job[2].set()

    def schedule_preview(self, *args):
        self._invalidate_preview()
        self.preview_timer.start(80)

    def update_preview(self):
        self._invalidate_preview()
        self.preview_timer.stop()
        self._start_preview()

    def _snapshot_preview(self):
        rules = RenameRules(**{name: read() for name, read in self.rule_readers.items()})
        return PreviewSnapshot(tuple(self.files), frozenset(self.checked_rows()), rules)

    def _start_preview(self):
        if self.preview_job is not None:
            return
        revision = self.preview_revision
        if not self.files:
            self._accept_preview(revision, PreviewResult((), 0, 0, 0))
            return
        cancelled = Event()
        future = self.preview_executor.submit(calculate_preview, self._snapshot_preview(), cancelled)
        self.preview_job = (revision, future, cancelled)
        self.preview_poll.start()

    def _finish_preview(self):
        revision, future, _cancelled = self.preview_job
        if not future.done():
            return
        self.preview_job = None
        self.preview_poll.stop()
        if revision != self.preview_revision:
            if not self.preview_timer.isActive():
                self._start_preview()
            return
        try:
            result = future.result()
        except Exception as exc:
            self.summary.setText(f"Preview failed: {exc}")
            return
        self._accept_preview(revision, result)

    def _accept_preview(self, revision, result):
        if revision != self.preview_revision:
            return
        self._render_preview(result)
        self.applied_preview_revision = revision
        self.rename_btn.setEnabled(result.changed > 0 and result.errors == 0)

    def _render_preview(self, result):
        signals_blocked = self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        try:
            for row, (name, status) in enumerate(result.rows):
                preview_item = self.table.item(row, 2)
                if preview_item.text() != name:
                    preview_item.setText(name)
                status_item = self.table.item(row, 4)
                if status_item.text() != status:
                    # Use the palette's text or selected-text color for every status.
                    status_item.setText(status)
        finally:
            self.table.blockSignals(signals_blocked)
            self.table.setUpdatesEnabled(True)
        self.summary.setText(
            f"{len(result.rows)} files • {result.selected} selected • {result.changed} changes"
            + (f" • {result.errors} problem(s)" if result.errors else "")
        )

    def closeEvent(self, event):
        self.preview_timer.stop()
        self.preview_poll.stop()
        if self.preview_job is not None:
            self.preview_job[2].set()
        self.preview_executor.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(event)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Select files to rename")
        self._add_paths(paths)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select folder")
        if not folder:
            return
        paths = [
            str(p) for p in sorted(Path(folder).iterdir())
            if p.is_file()
        ]
        self._add_paths(paths)

    def _add_paths(self, paths):
        existing = {str(p.resolve()) for p in self.files}
        for raw in paths:
            p = Path(raw)
            try:
                resolved = str(p.resolve())
            except OSError:
                continue
            if p.is_file() and resolved not in existing:
                self.files.append(p)
                existing.add(resolved)
        self.rebuild_table()

    def rebuild_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.files))
        for row, path in enumerate(self.files):
            use_item = QTableWidgetItem()
            use_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled |
                Qt.ItemFlag.ItemIsSelectable |
                Qt.ItemFlag.ItemIsUserCheckable
            )
            use_item.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, use_item)

            original = QTableWidgetItem(path.name)
            original.setFlags(original.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 1, original)

            preview = QTableWidgetItem(path.name)
            preview.setFlags(preview.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 2, preview)

            folder = QTableWidgetItem(str(path.parent))
            folder.setFlags(folder.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 3, folder)

            status = QTableWidgetItem("")
            status.setFlags(status.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 4, status)

        self.table.blockSignals(False)
        self.update_preview()

    def _table_item_changed(self, item):
        if item.column() == 0:
            self.schedule_preview()

    def remove_selected(self):
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self.files):
                del self.files[row]
        self.rebuild_table()

    def clear_files(self):
        self.files.clear()
        self.rebuild_table()

    def checked_rows(self):
        rows = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.checkState() == Qt.CheckState.Checked:
                rows.append(row)
        return rows

    def rename_files(self):
        revision = self.preview_revision
        if self.applied_preview_revision != revision:
            return
        # Recheck the current filesystem immediately before confirmation.
        snapshot = self._snapshot_preview()
        try:
            result = calculate_preview(snapshot)
        except OSError as exc:
            self._invalidate_preview()
            QMessageBox.warning(self, "Cannot rename", f"Could not validate destinations:\n{exc}")
            return
        self._accept_preview(revision, result)
        if result.errors:
            QMessageBox.warning(
                self, "Cannot rename",
                "Fix the errors listed in the Status column before renaming."
            )
            return
        operations = []

        for row, (new_name, status) in enumerate(result.rows):
            if status == "Ready":
                src = snapshot.files[row]
                operations.append((row, src, src.with_name(new_name)))

        if not operations:
            return

        reply = QMessageBox.question(
            self,
            "Confirm Rename",
            f"Rename {len(operations)} file(s)?\n\n"
            "Review the Preview column before continuing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes or revision != self.preview_revision:
            return

        staged = []
        finalized = []
        try:
            # Stage 1: move every source to a unique temporary name. This allows
            # safe swaps such as A.txt <-> B.txt.
            for row, src, target in operations:
                temp = src.with_name(f".__bulkrename_{uuid.uuid4().hex}")
                rename_noreplace(src, temp)
                staged.append((row, src, temp, target))

            # Stage 2: move temporary files to final names.
            for record in staged:
                _row, _src, temp, target = record
                rename_noreplace(temp, target)
                finalized.append(record)

        except OSError as exc:
            locations = {row: temp for row, _src, temp, _target in staged}
            # Clear finalized destinations first because they may be other
            # files' original names in a swap or rename chain.
            for row, _src, temp, target in reversed(finalized):
                locations[row] = target
                try:
                    rename_noreplace(target, temp)
                except OSError:
                    continue
                locations[row] = temp

            unrestored = []
            for row, src, _temp, _target in reversed(staged):
                location = locations[row]
                try:
                    rename_noreplace(location, src)
                except OSError as restore_error:
                    unrestored.append(f"{src.absolute()} → {location.absolute()}\n{restore_error}")
                    self.files[row] = location

            recovery = (
                "Could not restore the following files (original path → path left on disk):\n"
                + "\n".join(unrestored)
                if unrestored else "All files moved by this batch were restored."
            )
            QMessageBox.critical(
                self,
                "Rename failed",
                f"An error occurred while renaming files:\n\n{exc}\n\n"
                f"{recovery}"
            )
            self.refresh_paths_after_rename()
            return

        # Update stored paths to the new names.
        op_by_row = {row: target for row, _src, target in operations}
        for row in range(len(self.files)):
            if row in op_by_row:
                self.files[row] = op_by_row[row]

        QMessageBox.information(
            self, "Rename complete",
            f"Successfully renamed {len(operations)} file(s)."
        )
        self.rebuild_table()

    def refresh_paths_after_rename(self):
        refreshed = []
        for path in self.files:
            if path.exists():
                refreshed.append(path)
        self.files = refreshed
        self.rebuild_table()

    def reset_regex(self):
        self.regex_match.clear()
        self.regex_replace.clear()
        self.regex_case.setChecked(False)

    def reset_name(self):
        self.name_mode.setCurrentIndex(0)
        self.name_text.clear()

    def reset_replace(self):
        self.replace_find.clear()
        self.replace_with.clear()
        self.replace_case.setChecked(False)
        self.replace_first.setChecked(False)

    def reset_case(self):
        self.case_mode.setCurrentIndex(0)
        self.case_exceptions.clear()

    def reset_remove(self):
        self.remove_first.setValue(0)
        self.remove_last.setValue(0)
        self.remove_from.setValue(0)
        self.remove_to.setValue(0)
        self.remove_chars.clear()
        self.remove_words.clear()
        self.remove_digits.setChecked(False)
        self.remove_symbols.setChecked(False)
        self.remove_accents.setChecked(False)
        self.crop_mode.setCurrentIndex(0)
        self.crop_text.clear()
        self.trim_spaces.setChecked(False)
        self.collapse_spaces.setChecked(False)

    def reset_add(self):
        self.prefix.clear()
        self.suffix.clear()
        self.insert_text.clear()
        self.insert_pos.setValue(0)
        self.underscore_to_space.setChecked(False)
        self.hyphen_to_space.setChecked(False)

    def reset_date(self):
        self.date_mode.setCurrentIndex(0)
        self.date_place.setCurrentIndex(0)
        self.date_format.setCurrentIndex(0)
        self.date_custom.setText("%Y-%m-%d")
        self.date_separator.setText("_")
        self.date_pos.setValue(0)

    def reset_numbering(self):
        self.num_mode.setCurrentIndex(0)
        self.num_pos.setValue(0)
        self.num_start.setValue(1)
        self.num_inc.setValue(1)
        self.num_pad.setValue(0)
        self.num_sep.setText("_")
        self.num_type.setCurrentIndex(0)
        self.num_case.setCurrentIndex(0)
        self.num_restart_folder.setChecked(False)

    def reset_rules(self):
        self.reset_regex()
        self.reset_name()
        self.reset_replace()
        self.reset_case()
        self.reset_remove()
        self.reset_add()
        self.reset_date()
        self.reset_numbering()
        for box in (
            self.regex_box, self.name_box, self.replace_box, self.case_box,
            self.remove_box, self.add_box, self.date_box, self.numbering_box,
        ):
            box.setChecked(True)
        self.include_ext.setChecked(False)
        self.update_preview()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Stack Renamer")
    app.setApplicationDisplayName("Stack Renamer")
    app.setApplicationVersion(VERSION)
    app.setDesktopFileName("stack-renamer")
    icon = QIcon(str(Path(__file__).resolve().parent / "icons/hicolor/256x256/apps/stack-renamer.png"))
    app.setWindowIcon(icon)
    window = BulkRenamer()
    window.setWindowIcon(icon)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
