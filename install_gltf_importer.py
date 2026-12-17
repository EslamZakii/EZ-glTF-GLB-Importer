"""glTF / GLB Importer for Maya - installer.

HOW TO INSTALL: drag this file from Explorer / Finder onto the Maya viewport.

It copies the tool to  <Documents>/maya/gltf_importer_tool , adds a small,
clearly marked block to this Maya version's userSetup.py (so viewport drag & drop
works after every restart), adds a "glTF" shelf button and opens the importer.
Drop it again to update. Drop uninstall_gltf_importer.py to remove everything.
"""
import io
import os
import shutil
import sys

PACKAGE = "gltf_importer"
INSTALL_DIRNAME = "gltf_importer_tool"
BLOCK_BEGIN = "# >>> gltf_importer (added by install_gltf_importer.py) >>>"
BLOCK_END = "# <<< gltf_importer <<<"
SHELF_TAG = "gltf_importer"

USERSETUP_TEMPLATE = '''{begin}
def _gltf_importer_startup():
    import sys
    path = {path!r}
    if path not in sys.path:
        sys.path.append(path)
    try:
        import gltf_importer
        gltf_importer.startup()
    except Exception as exc:
        print("glTF Importer failed to start: %s" % exc)


try:
    import maya.utils
    maya.utils.executeDeferred(_gltf_importer_startup)
except Exception as _gltf_exc:
    print("glTF Importer: %s" % _gltf_exc)
{end}
'''


def _source_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:  # pasted / exec'd in the Script Editor
        from maya import cmds

        picked = cmds.fileDialog2(fileMode=3, caption="Select the folder that contains install_gltf_importer.py")
        return picked[0] if picked else None


def strip_block(text):
    """Remove a previously installed block (so re-installing never duplicates it)."""
    start = text.find(BLOCK_BEGIN)
    if start < 0:
        return text
    end = text.find(BLOCK_END, start)
    if end < 0:
        return text
    remaining = text[:start].rstrip("\n") + "\n" + text[end + len(BLOCK_END):].lstrip("\n")
    remaining = remaining.strip("\n")
    return remaining + "\n" if remaining else ""


def read_text(path):
    # surrogateescape + newline="" round-trips any bytes and line endings unchanged
    with io.open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        return handle.read()


def write_text_atomic(path, text):
    temp = path + ".gltf_tmp"
    with io.open(temp, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(text)
    os.replace(temp, path)


def write_user_setup(user_setup, install_root):
    existing = read_text(user_setup) if os.path.isfile(user_setup) else ""
    start = existing.find(BLOCK_BEGIN)
    if start >= 0 and existing.find(BLOCK_END, start) < 0:
        raise RuntimeError("%s contains a glTF Importer start marker without its end marker. "
                           "Remove the broken block by hand, then install again." % user_setup)
    if existing:
        backup = user_setup + ".before_gltf_importer"
        if start < 0 and not os.path.exists(backup):
            shutil.copy2(user_setup, backup)
    folder = os.path.dirname(user_setup)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    block = USERSETUP_TEMPLATE.format(begin=BLOCK_BEGIN, end=BLOCK_END, path=install_root.replace("\\", "/"))
    body = strip_block(existing).strip("\n")
    write_text_atomic(user_setup, (body + "\n\n" if body else "") + block)


def copy_package(source_pkg, install_root):
    """Copy to a staging folder first, then swap, so a failed copy never removes a working install."""
    target_pkg = os.path.join(install_root, PACKAGE)
    if os.path.normcase(os.path.abspath(source_pkg)) == os.path.normcase(os.path.abspath(target_pkg)):
        return target_pkg
    staging, previous = target_pkg + ".new", target_pkg + ".old"
    for leftover in (staging, previous):
        if os.path.isdir(leftover):
            shutil.rmtree(leftover)
    shutil.copytree(source_pkg, staging, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if os.path.isdir(target_pkg):
        os.rename(target_pkg, previous)
    os.rename(staging, target_pkg)
    shutil.rmtree(previous, ignore_errors=True)
    return target_pkg


def _reload(install_root):
    for name in [m for m in sys.modules if m == PACKAGE or m.startswith(PACKAGE + ".")]:
        del sys.modules[name]
    while install_root in sys.path:
        sys.path.remove(install_root)
    sys.path.insert(0, install_root)  # the installed copy wins over the dropped folder
    import gltf_importer

    return gltf_importer


def add_shelf_button(icon_path):
    from maya import cmds, mel

    if cmds.about(batch=True):
        return None
    for button in cmds.lsUI(type="shelfButton") or []:
        if cmds.shelfButton(button, query=True, docTag=True) == SHELF_TAG:
            cmds.deleteUI(button)
    top = mel.eval("$_gltf_tmp = $gShelfTopLevel")
    shelf = cmds.tabLayout(top, query=True, selectTab=True)
    cmds.shelfButton(
        parent=shelf,
        label="glTF",
        annotation="glTF / GLB Importer - drag & drop window",
        image=icon_path if os.path.isfile(icon_path) else "pythonFamily.png",
        imageOverlayLabel="glTF",
        command="import gltf_importer; gltf_importer.show()",
        sourceType="python",
        docTag=SHELF_TAG,
    )
    mel.eval("saveAllShelves $gShelfTopLevel")
    return shelf


def install():
    from maya import cmds

    source = _source_dir()
    source_pkg = os.path.join(source or "", PACKAGE)
    if not source or not os.path.isdir(source_pkg):
        cmds.confirmDialog(title="glTF Importer", button=["OK"],
                           message="Could not find the '%s' folder next to this installer.\n"
                                   "Keep install_gltf_importer.py and the %s folder together." % (PACKAGE, PACKAGE))
        return False

    install_root = os.path.join(cmds.internalVar(userAppDir=True), INSTALL_DIRNAME).replace("\\", "/")
    user_setup = os.path.join(cmds.internalVar(userScriptDir=True), "userSetup.py")
    try:
        target_pkg = copy_package(source_pkg, install_root)
        write_user_setup(user_setup, install_root)
    except (OSError, RuntimeError) as exc:
        if not cmds.about(batch=True):
            cmds.confirmDialog(title="glTF Importer", message="Install failed:\n\n%s" % exc, button=["OK"])
        raise

    gltf_importer = _reload(install_root)
    gltf_importer.startup()
    shelf = add_shelf_button(os.path.join(target_pkg, "icons", "gltf_importer.png").replace("\\", "/"))
    if cmds.about(batch=True):
        return True
    gltf_importer.show()
    cmds.confirmDialog(
        title="glTF Importer %s installed" % gltf_importer.__version__,
        message="Ready!\n\n"
                "• Drag any .glb / .gltf file onto the Maya viewport, or\n"
                "• use the drop window (glTF button on the '%s' shelf).\n\n"
                "Installed to:\n%s" % (shelf, install_root),
        button=["Great"],
    )
    return True


def onMayaDroppedPythonFile(*_args):
    """Maya calls this when the file is dragged onto the viewport."""
    install()


if __name__ == "__main__":  # exec'd from the Script Editor
    install()
