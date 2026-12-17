"""glTF / GLB importer for Autodesk Maya.

Public entry points (Maya imports stay lazy so the parser works without Maya):

    import ez_gltf_importer
    ez_gltf_importer.show()                         # open the drag & drop window
    ez_gltf_importer.import_file(r"C:/path/a.glb")  # import with saved options
"""
__version__ = "1.0.0"


def import_file(path, options=None, log=None):
    """Import a .glb / .gltf file into the current Maya scene. Returns the root group."""
    from ez_gltf_importer import importer
    from ez_gltf_importer.options import ImportOptions

    return importer.import_gltf(path, options or ImportOptions.load(), log)


def show():
    """Open the drag & drop importer window."""
    from ez_gltf_importer import ui

    return ui.show()


def startup():
    """Called from userSetup.py: enables viewport drag & drop of .glb / .gltf files."""
    from ez_gltf_importer import drop_hook

    drop_hook.startup()
