# glTF / GLB Importer for Maya

Drag any `.glb` or `.gltf` file onto the Maya viewport and it comes in with its
hierarchy, PBR materials, textures, skinning and animation. No plugins and no
third-party packages are needed.

Works with Maya 2022 and newer (PySide2 or PySide6). Tested on Maya 2026.

## Install (about 10 seconds)

1. Keep `install_gltf_importer.py` and the `gltf_importer` folder together.
2. Drag `install_gltf_importer.py` from Explorer onto the Maya viewport.
3. Done. A **glTF** button appears on your current shelf, the importer window
   opens, and viewport drag & drop now works in every Maya session.

To update, drop the new `install_gltf_importer.py` the same way.
To remove everything, drop `uninstall_gltf_importer.py`.
Using another Maya version? Drop the installer once in that version too.

<details>
<summary>What the installer changes</summary>

- Copies the tool to `Documents/maya/gltf_importer_tool/`.
- Adds one clearly marked block to `Documents/maya/<version>/scripts/userSetup.py`
  (`# >>> gltf_importer ... >>>` … `# <<< gltf_importer <<<`). An existing
  `userSetup.py` is backed up once as `userSetup.py.before_gltf_importer`.
- Adds a shelf button.

The uninstaller removes exactly those things.
</details>

## Use

| How | What happens |
|---|---|
| Drag `.glb` / `.gltf` onto the **viewport** | Imports with your saved options |
| **glTF** shelf button → drop files on the window | Same, plus options and a log |
| Click the drop zone or **Import…** | File browser (pick several at once) |
| Script: `import gltf_importer; gltf_importer.import_file(r"C:/a.glb")` | For your own pipelines |

Each import goes into a group named `<file>_gltf`. Delete the group to remove it.
Embedded textures are saved next to the model in `<file>_textures/`.

### Options (saved between sessions)

- **Scale**: *Real-world size* multiplies by 100 (glTF metres → Maya centimetres),
  so a 1.8 m character is 180 cm. *Raw units* keeps the numbers as they are.
- **Animation**: first clip, all clips back to back (frame ranges are stored on the
  root group's `gltfClips` attribute), or none.
- **Materials & textures**, **Skinning**, **Merge split vertices**,
  **Fit timeline to animation**.
- **Also accept drops on the Maya viewport**: turns the viewport hook on or off.

## What is imported

| glTF | Maya |
|---|---|
| Node hierarchy (TRS or matrix) | Transforms / joints |
| Triangles, strips, fans | Polygon mesh (one per glTF mesh, primitives merged) |
| Normals, UV0/UV1, vertex colors | Locked normals, `map1`/`map2`, `colorSet1` |
| PBR metallic-roughness | `standardSurface` + file textures (correct sRGB/Raw color spaces) |
| Normal, emissive, alpha (BLEND/MASK) | bump2d (tangent space), emission, opacity |
| WebP textures (`EXT_texture_webp`) | Converted to PNG with Maya's own Qt (Maya can't read WebP) |
| `KHR_texture_transform`, `KHR_materials_emissive_strength`, `KHR_materials_unlit`, `KHR_mesh_quantization` | Supported |
| Skins | `skinCluster` using the file's exact inverse bind matrices |
| Translation / rotation / scale animation | Anim curves (LINEAR, STEP, CUBICSPLINE values) |

**Not imported yet:** morph targets (blend shapes), cameras, lights.
Draco- or meshopt-compressed files and KTX2 textures show a clear error. Re-export
them without compression first (for example from Blender).

Other notes:
- Undo is switched off during the import, because API-created nodes cannot be
  undone cleanly. Delete the `_gltf` group instead.
- If an import fails partway, everything it created is removed again.
- Viewport drops of every other file type still go to Maya's normal handler.
- Known gaps: mirrored (negative-scale) nodes can show flipped normals,
  MASK `alphaCutoff` and texture rotation are not applied, and textures that use
  UV set 2 must be linked by hand in the UV Linking editor.

## Tests

```powershell
python -m unittest discover -s tests -v
```

The commands below run inside Maya. Always use a throwaway prefs folder:

```powershell
$env:MAYA_APP_DIR = "$env:TEMP\gltf_maya_prefs"; $env:QT_QPA_PLATFORM = "offscreen"
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" tests\maya_integration_test.py
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" tests\maya_install_test.py
```
