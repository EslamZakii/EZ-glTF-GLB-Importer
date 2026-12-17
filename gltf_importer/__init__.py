"""glTF / GLB importer for Autodesk Maya.

Public entry points (Maya imports stay lazy so the parser works without Maya):

    import gltf_importer
    gltf_importer.show()                         # open the drag & drop window
    gltf_importer.import_file(r"C:/path/a.glb")  # import with saved options
"""
__version__ = "1.0.0"


def import_file(path, options=None, log=None):
    """Import a .glb / .gltf file into the current Maya scene. Returns the root group."""
    from gltf_importer import importer
    from gltf_importer.options import ImportOptions

    return importer.import_gltf(path, options or ImportOptions.load(), log)


def show():
    """Open the drag & drop importer window."""
    from gltf_importer import ui

    return ui.show()


def startup():
    """Called from userSetup.py: enables viewport drag & drop of .glb / .gltf files."""
    from gltf_importer import drop_hook

    drop_hook.startup()
