"""EZ glTF / GLB Importer for Maya - installer.

HOW TO INSTALL: drag this file from Explorer / Finder onto the Maya viewport.

It copies the tool to  <Documents>/maya/ez_gltf_importer_tool , adds a small,
clearly marked block to this Maya version's userSetup.py (so viewport drag & drop
works after every restart), adds a "glTF" shelf button and opens the importer.
Drop it again to update. Drop uninstall_ez_gltf_importer.py to remove everything.
"""
import io
import os
import shutil
import sys

PACKAGE = "ez_gltf_importer"
INSTALL_DIRNAME = "ez_gltf_importer_tool"
BLOCK_BEGIN = "# >>> ez_gltf_importer (added by install_ez_gltf_importer.py) >>>"
BLOCK_END = "# <<< ez_gltf_importer <<<"
SHELF_TAG = "ez_gltf_importer"
OPTION_VAR_PREFIX = "ezGltfImporter_"

# Names used by the first release, before the tool was renamed. Installing removes them.
LEGACY_PACKAGE = "gltf_importer"
LEGACY_INSTALL_DIRNAME = "gltf_importer_tool"
LEGACY_BLOCK_BEGIN = "# >>> gltf_importer (added by install_gltf_importer.py) >>>"
LEGACY_BLOCK_END = "# <<< gltf_importer <<<"
LEGACY_SHELF_TAG = "gltf_importer"
LEGACY_OPTION_VAR_PREFIX = "gltfImporter_"

USERSETUP_TEMPLATE = '''{begin}
def _ez_gltf_importer_startup():
    import sys
    path = {path!r}
    if path not in sys.path:
        sys.path.append(path)
    try:
        import ez_gltf_importer
        ez_gltf_importer.startup()
    except Exception as exc:
        print("EZ glTF Importer failed to start: %s" % exc)


try:
    import maya.utils
    maya.utils.executeDeferred(_ez_gltf_importer_startup)
except Exception as _gltf_exc:
    print("EZ glTF Importer: %s" % _gltf_exc)
{end}
'''


def _source_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:  # pasted / exec'd in the Script Editor
        from maya import cmds

        picked = cmds.fileDialog2(fileMode=3, caption="Select the folder that contains install_ez_gltf_importer.py")
        return picked[0] if picked else None


def strip_block(text, begin=BLOCK_BEGIN, end_marker=BLOCK_END):
    """Remove a previously installed block (so re-installing never duplicates it)."""
    start = text.find(begin)
    if start < 0:
        return text
    end = text.find(end_marker, start)
    if end < 0:
        return text
    newline = _newline_of(text)
    before = text[:start].rstrip("\r\n")
    after = text[end + len(end_marker):].lstrip("\r\n")
    remaining = (before + newline + after).strip("\r\n")
    return remaining + newline if remaining else ""


def _newline_of(text):
    """Keep the file's own line endings (Windows editors often save userSetup.py with CRLF)."""
    return "\r\n" if "\r\n" in text else "\n"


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
        raise RuntimeError("%s contains an EZ glTF Importer start marker without its end marker. "
                           "Remove the broken block by hand, then install again." % user_setup)
    if existing:
        backup = user_setup + ".before_ez_gltf_importer"
        if start < 0 and not os.path.exists(backup):
            shutil.copy2(user_setup, backup)
    folder = os.path.dirname(user_setup)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    newline = _newline_of(existing)
    block = USERSETUP_TEMPLATE.format(begin=BLOCK_BEGIN, end=BLOCK_END, path=install_root.replace("\\", "/"))
    block = block.replace("\n", newline)
    body = strip_block(existing)
    body = strip_block(body, LEGACY_BLOCK_BEGIN, LEGACY_BLOCK_END).strip("\r\n")
    write_text_atomic(user_setup, (body + newline * 2 if body else "") + block)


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
    import ez_gltf_importer

    return ez_gltf_importer


def _carry_over_settings(cmds):
    """Copy the first release's saved import options to the new names, then drop the old ones."""
    for var in cmds.optionVar(list=True) or []:
        if not var.startswith(LEGACY_OPTION_VAR_PREFIX):
            continue
        new_var = OPTION_VAR_PREFIX + var[len(LEGACY_OPTION_VAR_PREFIX):]
        value = cmds.optionVar(q=var)
        if not cmds.optionVar(exists=new_var) and not isinstance(value, list):
            if isinstance(value, int):
                cmds.optionVar(intValue=(new_var, value))
            elif isinstance(value, float):
                cmds.optionVar(floatValue=(new_var, value))
            else:
                cmds.optionVar(stringValue=(new_var, value))
        cmds.optionVar(remove=var)


def remove_legacy_install(cmds):
    """Remove what the first release (named 'gltf_importer') added, so both never run at once."""
    _carry_over_settings(cmds)
    old_ui = sys.modules.get(LEGACY_PACKAGE + ".ui")
    window = getattr(old_ui, "_window", None)
    if window is not None:
        try:
            window.close()
        except RuntimeError:  # the Qt widget is already gone
            pass
    if not cmds.about(batch=True):
        for button in cmds.lsUI(type="shelfButton") or []:
            if cmds.shelfButton(button, query=True, docTag=True) == LEGACY_SHELF_TAG:
                cmds.deleteUI(button)
    for name in [m for m in sys.modules if m == LEGACY_PACKAGE or m.startswith(LEGACY_PACKAGE + ".")]:
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if os.path.basename(os.path.normpath(p)) != LEGACY_INSTALL_DIRNAME]
    legacy_root = os.path.join(cmds.internalVar(userAppDir=True), LEGACY_INSTALL_DIRNAME)
    if os.path.isdir(legacy_root):
        shutil.rmtree(legacy_root, ignore_errors=True)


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
        annotation="EZ glTF / GLB Importer - drag & drop window",
        image=icon_path if os.path.isfile(icon_path) else "pythonFamily.png",
        imageOverlayLabel="glTF",
        command="import ez_gltf_importer; ez_gltf_importer.show()",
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
        cmds.confirmDialog(title="EZ glTF Importer", button=["OK"],
                           message="Could not find the '%s' folder next to this installer.\n"
                                   "Keep install_ez_gltf_importer.py and the %s folder together." % (PACKAGE, PACKAGE))
        return False

    install_root = os.path.join(cmds.internalVar(userAppDir=True), INSTALL_DIRNAME).replace("\\", "/")
    user_setup = os.path.join(cmds.internalVar(userScriptDir=True), "userSetup.py")
    try:
        target_pkg = copy_package(source_pkg, install_root)
        write_user_setup(user_setup, install_root)
    except (OSError, RuntimeError) as exc:
        if not cmds.about(batch=True):
            cmds.confirmDialog(title="EZ glTF Importer", message="Install failed:\n\n%s" % exc, button=["OK"])
        raise

    remove_legacy_install(cmds)
    ez_gltf_importer = _reload(install_root)
    ez_gltf_importer.startup()
    shelf = add_shelf_button(os.path.join(target_pkg, "icons", "ez_gltf_importer.png").replace("\\", "/"))
    if cmds.about(batch=True):
        return True
    ez_gltf_importer.show()
    cmds.confirmDialog(
        title="EZ glTF Importer %s installed" % ez_gltf_importer.__version__,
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
