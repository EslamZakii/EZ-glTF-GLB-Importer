# EZ glTF / GLB Importer for Maya

[![Tests](https://github.com/EslamZakii/EZ-glTF-GLB-Importer/actions/workflows/tests.yml/badge.svg)](https://github.com/EslamZakii/EZ-glTF-GLB-Importer/actions/workflows/tests.yml)
![Maya 2022+](https://img.shields.io/badge/Maya-2022%2B-37a5cc)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Drag any `.glb` or `.gltf` file onto the Maya viewport and it comes in with its
hierarchy, PBR materials, textures, skinning and animation.

- **No plugins, no pip installs.** Pure Python that runs on what ships with Maya.
- **10-second setup.** Drag one file onto Maya and you're done.
- Works with **Maya 2022 and newer** on Windows, macOS and Linux. Tested on Maya 2026.

<p align="center"><img src="docs/window.png" alt="The EZ glTF / GLB Importer window" width="420"></p>

---

## Setup

### 1. Download

**[⬇ Download the ZIP](https://github.com/EslamZakii/EZ-glTF-GLB-Importer/archive/refs/heads/main.zip)**
(or the green **Code** button → **Download ZIP**), then extract it anywhere.

You'll get a folder like this. Keep these two items together:

```
EZ-glTF-GLB-Importer-main/
├── install_ez_gltf_importer.py    ← drag this onto Maya
├── ez_gltf_importer/              ← the tool itself
└── uninstall_ez_gltf_importer.py
```

### 2. Install

1. Open Maya.
2. Drag **`install_ez_gltf_importer.py`** from Explorer / Finder onto the Maya **viewport**.
3. Click **Great** in the confirmation. That's it.

The importer window opens, a **glTF** button appears on your current shelf, and
viewport drag & drop now works in every Maya session from now on.
You can delete the downloaded folder afterwards.

> **Several Maya versions?** Drop the installer once in each version.
>
> **Can't drag files onto Maya?** Open the Script Editor (Python tab), load
> `install_ez_gltf_importer.py` with *File → Load Script*, press *Execute*, and
> pick the extracted folder when Maya asks for it.

### 3. Import

| How | What happens |
|---|---|
| Drag `.glb` / `.gltf` onto the **viewport** | Imports with your saved options |
| **glTF** shelf button, then drop files on the window | Same, plus options and a log |
| Click the drop zone or **Import…** | File browser (pick several at once) |
| Python: `import ez_gltf_importer; ez_gltf_importer.import_file(r"C:/a.glb")` | For your own scripts and pipelines |

Each import goes into a group named `<file>_gltf`. Delete the group to remove it.
Embedded textures are saved next to the model in a `<file>_textures/` folder.

### Update / uninstall

- **Update:** download the new ZIP and drop `install_ez_gltf_importer.py` again.
- **Uninstall:** drop `uninstall_ez_gltf_importer.py` onto the viewport.

<details>
<summary>Exactly what the installer changes</summary>

- Copies the tool to `Documents/maya/ez_gltf_importer_tool/`.
- Adds one clearly marked block to `Documents/maya/<version>/scripts/userSetup.py`
  (`# >>> ez_gltf_importer ... >>>` … `# <<< ez_gltf_importer <<<`), so the
  viewport drop works after a restart. An existing `userSetup.py` is backed up
  once as `userSetup.py.before_ez_gltf_importer`.
- Adds the **glTF** shelf button.
- If the first release (`gltf_importer`) is installed, it is removed and its
  saved options are carried over.

The uninstaller removes exactly those things and leaves the rest of your
`userSetup.py` untouched.
</details>

---

## Options (saved between sessions)

- **Scale**: *Real-world size* multiplies by 100 (glTF metres → Maya centimetres),
  so a 1.8 m character is 180 cm tall. *Raw units* keeps the numbers as they are.
- **Animation**: first clip, all clips back to back (frame ranges are stored on the
  root group's `gltfClips` attribute), or none.
- **Materials & textures**, **Skinning**, **Merge split vertices**,
  **Fit timeline to animation**.
- **Also accept drops on the Maya viewport**: turns the viewport hook on or off.

## What gets imported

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
them without those extensions first (for example from Blender).

Good to know:
- Undo is switched off during an import, because API-created nodes cannot be
  undone cleanly. Delete the `_gltf` group instead.
- If an import fails partway, everything it created is removed again.
- Viewport drops of every other file type still go to Maya's normal handler.
- Known gaps: mirrored (negative-scale) nodes can show flipped normals,
  MASK `alphaCutoff` and texture rotation are not applied, and textures that use
  UV set 2 must be linked by hand in the UV Linking editor.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Could not find the 'ez_gltf_importer' folder" | Keep the installer next to the `ez_gltf_importer` folder (extract the whole ZIP). |
| Dropping a file on the viewport does Maya's normal import | Open the window from the shelf and tick *Also accept drops on the Maya viewport*. |
| A file fails to import | The reason is printed in the window's log and the Script Editor. Please [open an issue](https://github.com/EslamZakii/EZ-glTF-GLB-Importer/issues) with that message. |

## Development

```
ez_gltf_importer/
├── gltf_reader.py     glTF / GLB parsing (pure Python, no Maya)
├── geometry.py        vertex welding, triangles → mesh data (pure Python)
├── quaternion.py      slerp densification for rotation keys (pure Python)
├── importer.py        builds the scene in Maya
├── maya_mesh.py, maya_materials.py, maya_skin.py, maya_anim.py
├── image_convert.py   WebP → PNG through Qt
├── drop_hook.py       viewport drag & drop (MEL performFileDropAction override)
└── ui.py              the drop window (PySide2 / PySide6)
```

Pure-Python tests (run on GitHub Actions on every push):

```powershell
python -m unittest discover -s tests -v
```

Maya tests. Always point `MAYA_APP_DIR` at a throwaway folder, because the install
test edits `userSetup.py` there:

```powershell
$env:MAYA_APP_DIR = "$env:TEMP\gltf_maya_prefs"; $env:QT_QPA_PLATFORM = "offscreen"
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" tests\maya_integration_test.py
& "C:\Program Files\Autodesk\Maya2026\bin\mayapy.exe" tests\maya_install_test.py
```

## License

[MIT](LICENSE) © Eslam Zaki
