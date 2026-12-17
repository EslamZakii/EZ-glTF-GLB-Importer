"""Convert texture formats Maya's file node cannot read (WebP) to PNG.

Uses the Qt that ships with Maya (its imageformats/qwebp plugin), so no extra
packages are needed.
"""
try:
    from PySide6 import QtGui
except ImportError:  # Maya 2022-2024
    from PySide2 import QtGui

CONVERTIBLE = {".webp": "WEBP"}


def convert_to_png(payload, ext, out_path):
    """Decode ``payload`` (bytes in format ``ext``) and save it as PNG. Returns an error string or None."""
    qt_format = CONVERTIBLE.get(ext.lower())
    if qt_format is None:
        return "no converter for %s" % ext
    image = QtGui.QImage()
    if not image.loadFromData(payload, qt_format):
        return "Qt could not decode the %s data (is Maya's qwebp image plugin missing?)" % ext
    if not image.save(out_path, "PNG"):
        return "could not write %s" % out_path
    return None
