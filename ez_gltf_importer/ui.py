"""Drag & drop importer window (PySide6 in Maya 2025+, PySide2 in Maya 2022-2024)."""
import os
import traceback

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:  # Maya 2022-2024
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

import maya.OpenMayaUI as omui

import ez_gltf_importer
from ez_gltf_importer import drop_hook
from ez_gltf_importer.importer import SUPPORTED_SUFFIXES, default_log, import_gltf
from ez_gltf_importer.options import ImportOptions

WINDOW_NAME = "ezGltfImporterWindow"
SCALE_PRESETS = (("Real-world size  (1 m = 100 cm)", 100.0), ("Raw units  (x1)", 1.0), ("Custom", None))
ANIMATION_CHOICES = (("First clip", "first"), ("All clips, back to back", "all"), ("Don't import", "none"))
ACCENT = "#3fd0b6"

STYLE = """
#ezGltfImporterWindow { background: #23262b; }
#ezGltfImporterWindow QLabel, #ezGltfImporterWindow QCheckBox { color: #c9ced6; }
#title { color: #f2f4f7; font-size: 17px; font-weight: 600; }
#subtitle { color: #7f8896; font-size: 11px; }
#dropZone { border: 2px dashed #4a515c; border-radius: 12px; background: #1c1f23; }
#dropZone[hover="true"] { border-color: %(accent)s; background: #18302c; }
#dropZone:hover { border-color: #6b7482; }
#dropTitle { color: #eef1f5; font-size: 15px; font-weight: 600; }
#dropHint { color: #7f8896; }
#dropArrow { color: %(accent)s; font-size: 30px; }
QGroupBox { color: #9aa3b0; border: 1px solid #343941; border-radius: 8px; margin-top: 10px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPlainTextEdit { background: #1a1c20; color: #aeb6c2; border: 1px solid #2f343b; border-radius: 6px;
                 font-family: Consolas, Menlo, monospace; font-size: 11px; }
QPushButton#primary { background: %(accent)s; color: #0f1a18; border: none; border-radius: 6px;
                      padding: 7px 16px; font-weight: 600; }
QPushButton#primary:hover { background: #5be3cb; }
QPushButton#primary:pressed { background: #2fae98; }
""" % {"accent": ACCENT}

_window = None


def _maya_main_window():
    pointer = omui.MQtUtil.mainWindow()
    return wrapInstance(int(pointer), QtWidgets.QWidget) if pointer else None


def active_log():
    """Logger that also writes into the open window (None if it is closed)."""
    if _window is not None and _window.isVisible():
        return _window.append_log
    return None


def _local_gltf_paths(mime):
    if not mime.hasUrls():
        return []
    paths = [url.toLocalFile() for url in mime.urls()]
    return [p for p in paths if p.lower().endswith(SUPPORTED_SUFFIXES)]


class DropZone(QtWidgets.QFrame):
    files_dropped = QtCore.Signal(list)
    browse_requested = QtCore.Signal()

    def __init__(self, parent=None):
        super(DropZone, self).__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        self.setCursor(QtGui.QCursor(QtCore.Qt.PointingHandCursor))
        layout = QtWidgets.QVBoxLayout(self)
        layout.setAlignment(QtCore.Qt.AlignCenter)
        for text, name in (("⤓", "dropArrow"), ("Drop .glb / .gltf files here", "dropTitle"),
                           ("or click to browse — several files at once is fine", "dropHint")):
            label = QtWidgets.QLabel(text)
            label.setObjectName(name)
            label.setAlignment(QtCore.Qt.AlignCenter)
            layout.addWidget(label)

    def _set_hover(self, hover):
        self.setProperty("hover", hover)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event):
        if _local_gltf_paths(event.mimeData()):
            event.acceptProposedAction()
            self._set_hover(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_hover(False)

    def dropEvent(self, event):
        self._set_hover(False)
        paths = _local_gltf_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.browse_requested.emit()


class ImporterWindow(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(ImporterWindow, self).__init__(parent)
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle("EZ glTF / GLB Importer")
        self.setWindowFlags(QtCore.Qt.Window)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.resize(460, 640)
        self._loading = True
        self._busy = False
        self._build()
        self._load_options()
        self._loading = False

    # ----------------------------------------------------------------- layout
    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        title = QtWidgets.QLabel("EZ glTF / GLB Importer")
        title.setObjectName("title")
        subtitle = QtWidgets.QLabel("Meshes · PBR materials · textures · skins · animation")
        subtitle.setObjectName("subtitle")
        root.addWidget(title)
        root.addWidget(subtitle)

        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self.import_paths)
        self.drop_zone.browse_requested.connect(self.browse)
        root.addWidget(self.drop_zone)
        root.addWidget(self._build_options())

        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Import log")
        root.addWidget(self.log_view, 1)

        footer = QtWidgets.QHBoxLayout()
        self.viewport_drop = QtWidgets.QCheckBox("Also accept drops on the Maya viewport")
        self.viewport_drop.setChecked(drop_hook.is_enabled())
        self.viewport_drop.toggled.connect(drop_hook.set_enabled)
        browse = QtWidgets.QPushButton("Import…")
        browse.setObjectName("primary")
        browse.clicked.connect(self.browse)
        footer.addWidget(self.viewport_drop)
        footer.addStretch(1)
        footer.addWidget(browse)
        root.addLayout(footer)
        version = QtWidgets.QLabel("v%s" % ez_gltf_importer.__version__)
        version.setObjectName("subtitle")
        root.addWidget(version, 0, QtCore.Qt.AlignRight)

    def _build_options(self):
        box = QtWidgets.QGroupBox("Options")
        form = QtWidgets.QFormLayout(box)
        form.setLabelAlignment(QtCore.Qt.AlignRight)

        scale_row = QtWidgets.QHBoxLayout()
        self.scale_preset = QtWidgets.QComboBox()
        for label, _ in SCALE_PRESETS:
            self.scale_preset.addItem(label)
        self.scale_spin = QtWidgets.QDoubleSpinBox()
        self.scale_spin.setRange(0.0001, 100000.0)
        self.scale_spin.setDecimals(4)
        self.scale_spin.setToolTip("Multiplier applied to glTF units (metres) to get Maya centimetres.")
        self.scale_preset.currentIndexChanged.connect(self._on_preset)
        self.scale_spin.valueChanged.connect(self._save_options)
        scale_row.addWidget(self.scale_preset, 1)
        scale_row.addWidget(self.scale_spin)
        form.addRow("Scale", scale_row)

        self.animation = QtWidgets.QComboBox()
        for label, _ in ANIMATION_CHOICES:
            self.animation.addItem(label)
        self.animation.currentIndexChanged.connect(self._save_options)
        form.addRow("Animation", self.animation)

        self.checks = {}
        for key, label in (("materials", "Materials && textures"), ("skins", "Skinning (joints + weights)"),
                           ("merge_vertices", "Merge split vertices (connected mesh)"),
                           ("set_timeline", "Fit timeline to animation")):
            check = QtWidgets.QCheckBox(label)
            check.toggled.connect(self._save_options)
            self.checks[key] = check
            form.addRow("", check)
        return box

    # ---------------------------------------------------------------- options
    def _on_preset(self, index):
        value = SCALE_PRESETS[index][1]
        self.scale_spin.setEnabled(value is None)
        if value is not None:
            self.scale_spin.setValue(value)
        self._save_options()

    def _load_options(self):
        options = ImportOptions.load()
        preset = next((i for i, (_, v) in enumerate(SCALE_PRESETS) if v is not None and abs(v - options.scale) < 1e-6),
                      len(SCALE_PRESETS) - 1)
        self.scale_preset.setCurrentIndex(preset)
        self.scale_spin.setValue(options.scale)
        self.scale_spin.setEnabled(SCALE_PRESETS[preset][1] is None)
        modes = [mode for _, mode in ANIMATION_CHOICES]
        self.animation.setCurrentIndex(modes.index(options.animation))
        for key, check in self.checks.items():
            check.setChecked(getattr(options, key))

    def current_options(self):
        return ImportOptions(
            scale=float(self.scale_spin.value()),
            animation=ANIMATION_CHOICES[self.animation.currentIndex()][1],
            **{key: check.isChecked() for key, check in self.checks.items()}
        ).validated()

    def _save_options(self, *_):
        if not self._loading:
            self.current_options().save()

    # ----------------------------------------------------------------- import
    def append_log(self, message):
        default_log(message)
        self.log_view.appendPlainText(message)
        QtWidgets.QApplication.processEvents()

    def browse(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Import glTF / GLB", "", "glTF files (*.glb *.gltf);;All files (*.*)")
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths):
        if self._busy:  # the log pumps Qt events, so a second drop could arrive mid-import
            self.append_log("Still importing - drop again when the current import is done.")
            return
        options = self.current_options()
        options.save()
        self._busy = True
        self.setEnabled(False)
        try:
            for path in paths:
                self.append_log("Importing %s ..." % os.path.basename(path))
                try:
                    import_gltf(path, options, self.append_log)
                except Exception as exc:  # show every failure in the log, keep importing the rest
                    traceback.print_exc()
                    self.append_log("Warning: failed to import %s: %s" % (os.path.basename(path), exc))
        finally:
            self._busy = False
            self.setEnabled(True)


def show():
    global _window
    if _window is not None:
        try:
            _window.close()
            _window.deleteLater()
        except RuntimeError:
            pass
    _window = ImporterWindow(_maya_main_window())
    _window.show()
    _window.raise_()
    return _window
