# idTech Bridge: the idTech renderer museum in Blender

*[Русская версия](README.ru.md)*

Blender sends its scene (camera, meshes, materials, lights) to an external process that runs an **original**
id Software engine (Quake to Doom 3 BFG) and shows the frame rendered by the game's real renderer, in the viewport
and on **Render → Render Image (F12)**. Each exhibit is its own host. Renderer and engine code are never modified:
only build compatibility for VS2022+, and the bridge attaches from outside. Built the same way
as [blender-xray](../blender-xray) (the X-Ray museum): same transport, same build and add-on layout.

Protocol: [doc/protocol.md](doc/protocol.md). Museum stages: [doc/museum.md](doc/museum.md). What each exhibit
supports, Quake to BFG: [doc/support.md](doc/support.md) (Russian). Example frames: `_example/` (Git LFS).

| Exhibit | Renderer | Host | Status (17.12) |
|---|---|---|---|
| Doom 3, GPL (`DOOM-3` @ `a9c49da`, 1.3.1 code) | `r_renderer` back ends: ARB, ARB2, NV10, NV20, R200, switched live | `hosts/doom3` (`gamex86.dll` replaces the game) | works; the Bistro scene exceeds the engine's buffers |
| Doom 3 BFG Edition, GPL (`DOOM-3-BFG` @ `1caba19`) | GLSL | `hosts/doom3-bfg` (one file in a copy of the exe project) | works on room-sized scenes; Bistro does not fit the 64 MB geometry budget |
| Quake (`Quake` @ `bf4ac42`, WinQuake) | software, 8-bit palette | `hosts/quake` (`sys_idb.c`, `vid_idb.c` instead of the Win32 platform) | works with the original 1996 limits: simple scenes (8192 leafs, ~30k triangles) |
| Quake 2 (`Quake-2` @ `372afde`, 3.21) | `ref_gl.dll`, coloured lightmaps | `hosts/quake2` (name substitution in `sys_win.c`, `vid_dll.c`) | works |
| Quake III Arena (`Quake-III-Arena` @ `dbe4ddb`, 1.32) | OpenGL, lightmaps, shaders | `hosts/quake3` (name substitution in `win_main.c`, `win_glimp.c`) | works |
| Return to Castle Wolfenstein, single player (`RTCW-SP` @ `70951bc`) | OpenGL (idTech 3) | `hosts/rtcw` | works |
| Wolfenstein: Enemy Territory (`Enemy-Territory` @ `40342a9`, 2.60b) | OpenGL (idTech 3) | `hosts/et` | works (the free 2.60b release) |

The map exhibits (Quake, Quake 2, idTech 3) take the scene as a map the add-on builds (BSP29, BSP38, BSP46/47) with
lightmaps baked by the add-on, the way the game's map tools did.

## Screenshots

A part of the Bistro scene, the frame of each game's own renderer:

| Doom 3 | Doom 3 BFG Edition (GLSL) |
|---|---|
| ![Doom 3](_example/doom3.png) | ![Doom 3 BFG](_example/doom3BFG.png) |

The test room of `tools/f12.py` (checker floor and walls, two cubes, Suzanne, a sphere, one lamp),
the same scene in each map exhibit:

| Quake | Quake 2 | Quake III Arena |
|---|---|---|
| ![Quake](_example/quake.png) | ![Quake 2](_example/quake2.png) | ![Quake III Arena](_example/quake3.png) |

| Return to Castle Wolfenstein | Wolfenstein: Enemy Territory | |
|---|---|---|
| ![RTCW](_example/rtcw.png) | ![Enemy Territory](_example/et.png) | |

Quake: 256-colour palette and monochrome light; Quake 2: coloured lightmaps, textures in the game's palette;
idTech 3: lightmaps on flat faces, vertex light on smooth meshes. RTCW and ET textures are blurred by the engine
itself (`r_rmse`: flat-colour textures are downsized).

## What the add-on does

- A Blender 4.2+ extension with the render engine **idTech (museum)**: Rendered viewport and F12 show engine frames.
- Meshes become static engine models built in memory (same tangents and silhouette edges for stencil shadows as map
  models); object scale is baked into vertices. Blender meters → Doom units (inches, 39.37 per meter).
- Materials: Principled BSDF → Doom 3 material text (`diffusemap`, `bumpmap`, `specularmap`, `alphaTest`,
  `blend add`), images as TGA next to the host. A game material: custom property `idtech_material`.
- Lights: point, spot (projected), **Sun** (parallel light over the scene), World colour → ambient light. A game
  light projection: custom property `idtech_texture` on the light.
- Stage: an empty world for the Blender objects, or a game map (`.proc` plus lights and static models of its `.map`),
  with "Camera at player start".
- English, Russian and Ukrainian UI.

## Quick check without the engine

1. Install the add-on (`build.bat` makes `runtime\idtech_bridge.zip`).
2. `python tools\fake_host.py`
3. Add-on preferences: Host = Attach, port 47101. Render Engine = idTech (museum), viewport → Rendered.

## With the engine

1. git, Visual Studio 2022+ with C++ for Win32 (v143; without it the newest toolset, v145 for VS2026); **MFC** for
   Doom 3 (the GPL DOOM3.exe links the editors); **DirectX SDK June 2010** for BFG (XAudio2 2.7, `DXSDK_DIR`).
2. The games; their data are read in place: Doom 3 (1.3.1), Doom 3 BFG, Quake (`id1\pak0.pak`), Quake 2
   (`baseq2\pak0.pak`), Quake III Arena (`baseq3`), RTCW (`Main`), Enemy Territory (`etmain`).
3. `git clone --recursive`, then `build.bat -Doom3Game "C:\Games\Doom 3" -Q2Game "...\Quake 2" ...`
   (`-Exhibit quake2,quake3` builds only those; local id-Software clones are taken from `-Sources`, default
   `C:\OSPanel6\home\references\idtech`).
4. Install `runtime\idtech_bridge.zip`, pick the engine in the idTech panel, press F12. Game folders: add-on
   preferences or `runtime\<exhibit>\game_path.txt`.

Logs: `runtime\<exhibit>\home\idb_addon.log` and the engine's `qconsole.log` under `runtime\<exhibit>\home`.

Headless check of one exhibit: `blender -b --factory-startup --python tools\f12.py -- --profile quake2 --scene room
--out frame.png` (a test room with a checker floor, cubes, Suzanne and a sphere).

## Tests

`test.bat` (inside Blender) or `test.bat -Python python` (unit tests only): 69 unit + 21 Blender tests (Blender 5.1).

License: GPL-3.0-or-later, like the id Software sources. Game data are not included.
