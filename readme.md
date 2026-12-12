<p align="center">
  <img src="resources/images/reasy_editor_logo.png" alt="REasy Editor" width="300">
</p>

<p align="center">
  A file editor and modding toolkit for RE Engine games.
</p>

<p align="center">
  <a href="https://github.com/seifhassine/REasy/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/seifhassine/REasy"></a>
  <a href="https://github.com/seifhassine/REasy/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/seifhassine/REasy/total"></a>
  <a href="https://github.com/seifhassine/REasy/actions/workflows/build.yml"><img alt="Build" src="https://github.com/seifhassine/REasy/actions/workflows/build.yml/badge.svg"></a>
  <a href="https://linktr.ee/seifhassine"><img alt="Support REasy" src="https://img.shields.io/badge/Support_REasy-db61a2?logo=githubsponsors&logoColor=white"></a>
</p>

<div align="center">
<table>
  <tr>
    <td><a href=".github/images/strands-game-lighting.png"><img alt="RE9 hair strands in Game lighting" src=".github/images/strands-game-lighting.png" width="400"></a></td>
    <td><a href=".github/images/scene-game-shaders.png"><img alt="A scene drawn with the game's shaders" src=".github/images/scene-game-shaders.png" width="400"></a></td>
  </tr>
  <tr>
    <td align="center"><sub>Hair strands in a prefab's 3D tab</sub></td>
    <td align="center"><sub>A scene drawn with the game's shaders</sub></td>
  </tr>
</table>
</div>

REasy opens, edits and repacks the files used by Capcom's RE Engine. It covers RE2, RE3 and RE7 (RT and non-RT), RE4, RE8, RE9, RE Resistance, DMC5, SF6, MH Rise, MH Wilds, MH Stories 3, Dragon's Dogma 2, Onimusha: Way of the Sword, Pragmata, Kunitsu-Gami, Dead Rising Deluxe Remaster and O2.

The interface is available in English, Chinese, Russian and Spanish.

## Monster Hunter tools

| Resource | Editor and workflow |
| --- | --- |
| Rise and Sunbreak | MOTFSM2 graph editing, MOTLIST 528 and CLIP authoring, RCOL request editing and EFX hit preview |
| Wilds | MOTLIST inspection, import into Rise, collision names and effect references |
| Ascendance Beta | Select MHWA for its file list, enums and RSZ registry. MHWilds OBT remains available under RSZ presets. The extended beta MESH header is read-only. |
| World and XX | LMT preview and motion conversion. World also has MOD3 and EFX inspection. |

The visual editor opens by default for MOTLIST .528 and .992 and for MOTFSM2 .43 with the Rise RSZ preset. Use the selector above the editor to switch to **Monster Hunter tools**. Switching transfers current edits and starts a new undo history. Save before switching to a read-only preview. The .1296 reader always uses the Wilds tools. Settings → Game → **Open Monster Hunter tools first for MOTLIST and Rise FSM** changes the initial choice.

In a Rise .528 list, use **Rise** in the visual editor to bake local segments, import a Wilds .992 or .1296 motion, or bake Wilds or XX LMT segments. Select an embedded motion to replace it. Cross-game operations require the Rise player rig and a compatible idle template. Each operation creates one undo step. Rise camera intervals that match the keys follow edits in the visual timeline. Custom intervals stay independent.

The EFX **Curves** dialog supports dragging keys and tangents, double-clicking to insert keys, and pressing F to fit the view. **Preview** follows selection, edits and undo. The particle approximation samples position, scale and color curves. **Hit preview** draws Sunbreak billboards, ribbons, lightning, polygons and mesh particles with CPU or desktop OpenGL 3.3. Both use the same approximate geometry, lighting and blending. The layer list reports unavailable emitters. Use the anchor control to position bone-bound strain ribbons.

In the Rise FSM variable inspector, **Add condition to branch** joins a condition to a selected Boolean result with AND or OR. **Toggle NOT** inverts a branch or removes a negation. Operator fields show the corresponding node indices. The [resource CLI](docs/cli.md) can edit these branches, render preview frames and transfer selected MDF, RSZ and MSG values.

Select Blender in Settings to import or export actions. Motion-only workflows support Blender 4.5 and newer. Including meshes requires Blender 5.0 or newer for custom normals.

Run `.\.venv315\Scripts\python.exe -m tools --help` for the [resource CLI](docs/cli.md), including [FSM operations](docs/fsm_cli.md) and [Rise motion builds](docs/mhr_motion_writer.md). Run `.\.venv315\Scripts\python.exe scripts/run_tests.py` for regression tests. Tests requiring unavailable game samples are skipped.

## Supported files

- **Edit:** EFX, EFCSV, SCN, PFB, USER, UVAR, RCOL, CFIL, MSG, UVS, MDF, MMTR, SDF, SDFTEX (baked from a mesh), MESH, TEX (import DDS, PNG and TGA; export by lane), MOT, MOTLIST, MOTTREE, MOTBANK, MCAMBANK, JCNS, FBXSKEL, SKELETON, REFSKEL, MABA, CLIP, MOTCLIP, TML, UCURVE, DLGTML, BHVT, FSM, FSMV2, MOTFSM, MOTFSM2, TMLFSM2, GUI, GCF, IFT, OFT, BNK, PCK, WEL, WCC and other headless sound files, hair strands
- **View:** FOL, STMESH, RTEX, light probes (in SCN scenes)
- **Other:** PAK through *Tools > PAK Browser*, MOV in your default video player

<details>
<summary>Game limits</summary>

- **MESH**: view only for RE7, O2, MH Stories 3, Kunitsu-Gami and one older RE3/Resistance version; DRDR meshes don't open.
- **MMTR, SDF**: not RE7 non-RT. Older DD2 and the Onimusha demo: pixel shaders only. Graph edits don't rebuild what passes read through `UserMaterialInstances` in MH Rise, MH Stories 3, O2, RE Resistance, older DD2 and the Onimusha demo. Billboard, polygon and ribbon effects copy only as many parameters as their .efx file records, so a parameter you add can't reach their passes: give them another value with Where Available.
- **RCOL** supports Wilds .38 with the matching RSZ registry. RE7 non-RT .2 remains unsupported.
- **Hair strands**: edit in RE9 and Pragmata, view in RE4.
- **GUI**: DMC5 only.
- **MOT, MOTLIST, MOTTREE**: not RE7 non-RT, MH Stories 3, O2, Kunitsu-Gami or DRDR.
- **WEL**: RE2, RE3, RE7 RT, RE8, DMC5, MH Rise.
- **BNK, PCK**: no audio replacement for RE7 non-RT, RE Resistance, MH Stories 3, O2, Kunitsu-Gami or DRDR.
- **Light probes**: not RE7 non-RT, RE Resistance or DRDR.
- **STMESH**: RE4, SF6, MH Wilds, DD2, Onimusha, Pragmata.
- **SDFTEX**: RE4, MH Wilds, DD2, Onimusha, Pragmata, RE9.
- **CLIP, TML, UCURVE, DLGTML**: tested up to MH Wilds. A dialogue timeline's sequence-track ranges and its properties' key tables and flags follow key edits the way Capcom's tool bakes them (every shipped file reproduced); boxes with no keys, past the timeline's end or never baked, are kept as authored.

</details>

The list follows the source code; the latest release may be behind.

## Getting started

Use this checkout for the game-specific tools. The [upstream releases](https://github.com/seifhassine/REasy/releases/latest) follow the main project.

REasy downloads the tools some features need into its `downloads` folder the first time you use them, after asking: SPIR-V Tools (Vulkan shader editing), Blender (.blend export and import) and, on Windows 10, Microsoft's Direct3D 12 runtime (3D views). If a download fails, REasy names the page to get the tool from and the folder to put it in. Replacing game audio needs the Wwise version REasy names for that game, installed from [Audiokinetic](https://www.audiokinetic.com/en/download/).

To run from source on Windows you need Python 3.15 (`py -3.15 --version` should work), Git, and the [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with the "Desktop development with C++" workload, which includes the Windows SDK (10.0.22621 or newer; the current Windows 11 SDK works). The SDK is the C++ one with the Direct3D 12 headers, not .NET. Running a release `REasy.exe` needs neither.

- Install Git LFS and run `git lfs pull` to obtain the full Ascendance registry.
- `run_reasy.bat` sets up `.venv315` on first launch and starts REasy.
- `build.bat` builds a standalone `REasy.exe` into `dist`.

The first setup fetches and compiles the native GDeflate sources, so it needs network access. Later runs reuse the cache. If you'd rather launch `REasy.py` yourself, run `python setup.py build_ext --inplace` first.

On Linux, if REasy stops with "Aborted" on launch, install `libxcb-cursor0`.

## Guides

- [REasy Wiki](https://github.com/seifhassine/REasy-Wiki/blob/main/README.md) (work in progress)
- [Adding new flags to RE4R](https://www.nexusmods.com/residentevil42023/articles/346). Around 20k extra flags is safe; at 50k the game crashes on save.
- [Modding weapons and items in RE8](https://www.nexusmods.com/residentevilvillage/articles/45) by [matalayudasleazy](https://next.nexusmods.com/profile/matalayudasleazy?gameId=3669)

**Settings → Game → Automatic RSZ JSON** uses the project's registry or the selected game's built-in registry. For individual files, REasy checks RSZ type IDs and CRCs. If several libraries match and the current game cannot resolve the choice, select one for that tab.

Use **Presets** or **Browse** to pin a registry for the selected game. This takes priority over project settings. Check **Automatic RSZ JSON** again to clear that game's override. Release builds extract registries on demand. Source builds read [resources/data/dumps](resources/data/dumps).

## Contributing

PRs are welcome and I review them. AI-assisted contributions are fine as long as a human has reviewed them properly: keep the code clean, include correctness tests, and stick to one file format or submodule per PR.

## Support REasy

REasy is free to use. If it helps your modding, you can support its development [here](https://linktr.ee/seifhassine).

## Credits

- [@alphazolam](https://github.com/alphazolam) for the 010 RE templates
- @TrikzMe for RE's MurmurHash3
- [@praydog](https://github.com/praydog) for the RSZ JSON dumps and REFramework
- @don for help with exe debugging
- @shadowcookie for advice and many updated file structures (REE Lib)
- @Ekey for the PAK decryption algorithms
- @NSACloud for older mesh format research (Now reworked)
- @brewedenhell for contributions to the [Wiki](https://github.com/seifhassine/REasy-Wiki/tree/main)

## License and use

The versioned EFX schemas include REE-Lib's [MIT notice](resources/data/efx/LICENSE).
The separate World EFX inspection program bundles code from MHW-EFX-Editor v0.7.7 under
[GPL-3.0-or-later](resources/scripts/mhw_efx/LICENSE). See [UPSTREAM.json](resources/scripts/mhw_efx/UPSTREAM.json) for its revision and scope.

REasy is released under the [MIT License](LICENSE.txt). It uses [PySide6](https://pypi.org/project/PySide6/) (Qt for Python) under the [LGPL v3](https://www.gnu.org/licenses/lgpl-3.0.html); see [Qt licensing](https://www.qt.io/licensing/). Release builds ship the license texts of every bundled component in `resources\licenses`, indexed by `THIRD-PARTY-NOTICES.txt`.

The REasy name and logo are covered by [TRADEMARKS.md](TRADEMARKS.md). They may not be used to credit REasy for sexually explicit or NSFW content, or for anything that breaks Capcom's terms.

REasy is meant for lawful modding, research and preservation, mainly in offline and single-player games. It does not support cheating, interfering with anti-cheat or online services, or distributing copyrighted material, and related issues or content may be removed from REasy's platforms. You are responsible for following the law and each game's terms. None of this changes the rights the MIT License grants.

REasy is an independent project and is not affiliated with or endorsed by Capcom.

## Sponsors

<table>
  <tr>
    <td align="center"><img alt="SignPath" src="https://avatars.githubusercontent.com/u/34448643" height="30"></td>
    <td>Free code signing on Windows provided by <a href="https://signpath.io/">SignPath.io</a>, certificate by <a href="https://signpath.org/">SignPath Foundation</a></td>
  </tr>
</table>
