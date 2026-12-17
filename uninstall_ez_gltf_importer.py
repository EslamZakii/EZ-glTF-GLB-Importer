"""EZ glTF / GLB Importer for Maya - uninstaller.

Drag this file onto the Maya viewport. It removes the userSetup.py block,
the shelf button, the viewport drop override and <Documents>/maya/ez_gltf_importer_tool.
Your imported scenes and extracted textures are not touched.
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


def strip_block(text):
    start = text.find(BLOCK_BEGIN)
    end = text.find(BLOCK_END, start) if start >= 0 else -1
    if start < 0 or end < 0:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"  # keep the file's own line endings
    before = text[:start].rstrip("\r\n")
    after = text[end + len(BLOCK_END):].lstrip("\r\n")
    remaining = (before + newline + after).strip("\r\n")
    return remaining + newline if remaining else ""


def _clean_user_setup(user_setup):
    if not os.path.isfile(user_setup):
        return
    with io.open(user_setup, "r", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        text = handle.read()
    cleaned = strip_block(text)
    if cleaned == text:
        return
    if cleaned.strip():
        temp = user_setup + ".gltf_tmp"
        with io.open(temp, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
            handle.write(cleaned)
        os.replace(temp, user_setup)
    else:
        os.remove(user_setup)  # the file only ever contained our block


def _remove_ui(cmds, mel):
    if cmds.about(batch=True):
        return
    for button in cmds.lsUI(type="shelfButton") or []:
        if cmds.shelfButton(button, query=True, docTag=True) == SHELF_TAG:
            cmds.deleteUI(button)
    mel.eval("saveAllShelves $gShelfTopLevel")
    module = sys.modules.get(PACKAGE + ".ui")
    window = getattr(module, "_window", None) if module else None
    if window is not None:
        try:
            window.close()
        except RuntimeError:
            pass


def uninstall(confirm=True):
    from maya import cmds, mel

    if confirm and not cmds.about(batch=True):
        answer = cmds.confirmDialog(title="EZ glTF Importer", message="Remove the EZ glTF / GLB Importer?",
                                    button=["Remove", "Cancel"], defaultButton="Remove",
                                    cancelButton="Cancel", dismissString="Cancel")
        if answer != "Remove":
            return False

    drop_hook = sys.modules.get(PACKAGE + ".drop_hook")
    if drop_hook is not None:
        drop_hook.uninstall_drop_hook()
    _remove_ui(cmds, mel)
    _clean_user_setup(os.path.join(cmds.internalVar(userScriptDir=True), "userSetup.py"))
    for var in cmds.optionVar(list=True) or []:
        if var.startswith(OPTION_VAR_PREFIX):
            cmds.optionVar(remove=var)

    install_root = os.path.join(cmds.internalVar(userAppDir=True), INSTALL_DIRNAME)
    if os.path.isdir(install_root) and os.path.basename(os.path.normpath(install_root)) == INSTALL_DIRNAME:
        shutil.rmtree(install_root, ignore_errors=True)
    for name in [m for m in sys.modules if m == PACKAGE or m.startswith(PACKAGE + ".")]:
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if os.path.basename(os.path.normpath(p)) != INSTALL_DIRNAME]

    if not cmds.about(batch=True):
        cmds.confirmDialog(title="EZ glTF Importer", message="EZ glTF Importer removed.", button=["OK"])
    return True


def onMayaDroppedPythonFile(*_args):
    uninstall()


if __name__ == "__main__":
    uninstall()
