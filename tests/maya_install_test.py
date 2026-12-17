"""Install / uninstall round trip + UI smoke test inside mayapy.

ONLY run with MAYA_APP_DIR pointing at a throwaway folder - it edits userSetup.py there:

    set MAYA_APP_DIR=%TEMP%\\gltf_maya_prefs
    set QT_QPA_PLATFORM=offscreen
    mayapy tests/maya_install_test.py
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.environ.get("MAYA_APP_DIR", "")
if not APP_DIR or "maya" == os.path.basename(os.path.normpath(APP_DIR)).lower():
    sys.stderr.write("Refusing to run: set MAYA_APP_DIR to a throwaway folder first.\n")
    sys.exit(2)

try:  # widgets need a QApplication; maya.standalone would otherwise create a QGuiApplication
    from PySide6 import QtWidgets
except ImportError:
    from PySide2 import QtWidgets
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])

import maya.standalone  # noqa: E402

maya.standalone.initialize(name="python")

from maya import cmds, mel  # noqa: E402
from maya.app.general.executeDroppedPythonFile import executeDroppedPythonFile  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tests"))
import make_samples  # noqa: E402

INSTALLER = os.path.join(ROOT, "install_gltf_importer.py")
UNINSTALLER = os.path.join(ROOT, "uninstall_gltf_importer.py")
PREEXISTING = "print('my own startup code')\n"


class InstallRoundTrip(unittest.TestCase):
    def test_round_trip(self):
        user_setup = os.path.join(cmds.internalVar(userScriptDir=True), "userSetup.py")
        os.makedirs(os.path.dirname(user_setup), exist_ok=True)
        with open(user_setup, "w") as handle:
            handle.write(PREEXISTING)

        # 1. drop the installer exactly like Maya does, twice (update must not duplicate)
        executeDroppedPythonFile(INSTALLER, "")
        executeDroppedPythonFile(INSTALLER, "")
        install_root = os.path.join(cmds.internalVar(userAppDir=True), "gltf_importer_tool")
        self.assertTrue(os.path.isfile(os.path.join(install_root, "gltf_importer", "importer.py")))
        self.assertTrue(os.path.isfile(os.path.join(install_root, "gltf_importer", "icons", "gltf_importer.png")))
        with open(user_setup) as handle:
            text = handle.read()
        self.assertTrue(text.startswith(PREEXISTING.strip()))
        self.assertEqual(text.count("# >>> gltf_importer"), 1)
        self.assertTrue(os.path.isfile(user_setup + ".before_gltf_importer"))

        import gltf_importer
        self.assertTrue(gltf_importer.__file__.replace("\\", "/").startswith(install_root.replace("\\", "/")))

        # 2. the userSetup block itself runs cleanly (simulates a Maya restart)
        exec(compile(text[text.index("# >>> gltf_importer"):], "userSetup_block", "exec"), {})
        cmds.flushIdleQueue()
        self.assertTrue(mel.eval('exists "gltfImporter_originalFileDropAction"'))

        # 3. viewport drop through Maya's MEL entry point
        sample = make_samples.make_all(tempfile.mkdtemp(prefix="gltf_inst_"))["cube"].replace("\\", "/")
        cmds.file(new=True, force=True)
        self.assertEqual(mel.eval('performFileDropAction "%s"' % sample), 1)
        self.assertTrue(cmds.ls("textured_cube_gltf"))

        # 4. the window builds (offscreen) and reflects saved options
        from gltf_importer import ui
        from gltf_importer.options import ImportOptions
        ImportOptions(scale=1.0, animation="all").save()
        window = ui.ImporterWindow(None)
        self.assertEqual(window.current_options().scale, 1.0)
        self.assertEqual(window.current_options().animation, "all")
        self.assertEqual(window.scale_preset.currentIndex(), 1)
        window.import_paths([sample])
        self.assertIn("Imported", window.log_view.toPlainText())
        window.close()

        # 5. uninstall restores everything
        import uninstall_gltf_importer
        self.assertTrue(uninstall_gltf_importer.uninstall(confirm=False))
        with open(user_setup) as handle:
            self.assertEqual(handle.read(), PREEXISTING)
        self.assertFalse(os.path.isdir(install_root))
        self.assertNotIn("gltf_importer", sys.modules)
        self.assertFalse(cmds.optionVar(exists="gltfImporter_scale"))

        # 6. a half-deleted block (start marker only) is refused, not duplicated or truncated
        import install_gltf_importer
        broken = PREEXISTING + install_gltf_importer.BLOCK_BEGIN + "\nstuff\n"
        with open(user_setup, "w") as handle:
            handle.write(broken)
        with self.assertRaises(RuntimeError):
            install_gltf_importer.write_user_setup(user_setup, install_root)
        with open(user_setup) as handle:
            self.assertEqual(handle.read(), broken)


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    outcome = unittest.main(exit=False, verbosity=2).result
    maya.standalone.uninitialize()
    os._exit(0 if outcome.wasSuccessful() else 1)
