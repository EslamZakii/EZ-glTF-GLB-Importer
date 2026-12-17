"""Drag & drop .glb / .gltf files straight onto the Maya viewport.

Maya calls the MEL procedure ``performFileDropAction`` for every file dropped on
its main window. We keep Maya's own version under a new name and install an
override that handles glTF files and passes everything else to the original.
"""
import io
import os
import re
import traceback

from maya import cmds, mel

ORIGINAL_PROC = "ezGltfImporter_originalFileDropAction"
DROP_PATH_VAR = "ezGltfImporter_dropPath"
ENABLED_VAR = "ezGltfImporter_dropEnabled"
DROP_PROC_FILE = "performFileDropAction.mel"

OVERRIDE_MEL = r"""
global proc int performFileDropAction(string $theFile)
{
    string $ext = tolower(match("[^.]*$", $theFile));
    if ($ext == "glb" || $ext == "gltf") {
        optionVar -stringValue "%(var)s" $theFile;
        python("import ez_gltf_importer.drop_hook as _gltf_drop; _gltf_drop.handle_drop()");
        return 1;
    }
    return %(original)s($theFile);
}
""" % {"var": DROP_PATH_VAR, "original": ORIGINAL_PROC}

RESTORE_MEL = r"""
global proc int performFileDropAction(string $theFile)
{
    return %s($theFile);
}
""" % ORIGINAL_PROC

FALLBACK_ORIGINAL_MEL = r"""
global proc int %s(string $theFile)
{
    if (`exists performFileSilentImportAction`)
        return eval("performFileSilentImportAction \"" + encodeString($theFile) + "\"");
    return 0;
}
""" % ORIGINAL_PROC


def _find_original_source():
    info = mel.eval('whatIs "performFileDropAction"') or ""
    if ": " in info:
        candidate = info.split(": ", 1)[1].strip()
        if os.path.isfile(candidate):
            return candidate
    for folder in os.environ.get("MAYA_SCRIPT_PATH", "").split(os.pathsep):
        candidate = os.path.join(folder, DROP_PROC_FILE)
        if folder and os.path.isfile(candidate):
            return candidate
    return None


def _define_original():
    """Keep Maya's default drop behaviour available as ORIGINAL_PROC (once per session)."""
    if mel.eval('exists "%s"' % ORIGINAL_PROC):
        return
    source = _find_original_source()
    if source:
        try:
            with io.open(source, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            renamed, count = re.subn(
                r"(global\s+proc\s+int\s+)performFileDropAction(\s*\()", r"\g<1>%s\g<2>" % ORIGINAL_PROC, text
            )
            if count:
                mel.eval(renamed)
                return
        except (IOError, OSError, RuntimeError, ValueError):
            traceback.print_exc()
    mel.eval(FALLBACK_ORIGINAL_MEL)


def install_drop_hook():
    _define_original()
    mel.eval(OVERRIDE_MEL)


def uninstall_drop_hook():
    if mel.eval('exists "%s"' % ORIGINAL_PROC):
        mel.eval(RESTORE_MEL)


def is_enabled():
    if not cmds.optionVar(exists=ENABLED_VAR):
        return True
    return bool(cmds.optionVar(q=ENABLED_VAR))


def set_enabled(enabled):
    cmds.optionVar(intValue=(ENABLED_VAR, int(bool(enabled))))
    if enabled:
        install_drop_hook()
    else:
        uninstall_drop_hook()


def startup():
    if is_enabled():
        install_drop_hook()


def _notify(message, error=False):
    if cmds.about(batch=True):
        return
    color = "#ff6b6b" if error else "#7ee0a1"
    cmds.inViewMessage(
        assistMessage="<span style='color:%s'>glTF</span> %s" % (color, message),
        position="topCenter", fade=True, fadeStayTime=2500 if error else 1500,
    )


def handle_drop():
    """Called from the MEL override with the dropped path stored in an optionVar."""
    path = cmds.optionVar(q=DROP_PATH_VAR)
    try:
        from ez_gltf_importer import import_file, ui

        root = import_file(path, log=ui.active_log())
        _notify("Imported <hl>%s</hl>" % root.split("|")[-1])
    except Exception as exc:  # report every failure to the user, never crash the drop
        traceback.print_exc()
        cmds.warning("EZ glTF Importer: could not import %s: %s" % (os.path.basename(path), exc))
        _notify("import failed: %s" % exc, error=True)
