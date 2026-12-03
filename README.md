# idTech Bridge: the idTech renderer museum in Blender

*[Русская версия](README.ru.md)*

Blender sends its scene (camera, meshes, materials, lights) to an external process that runs the **original**
idTech 4 engine and shows the frame rendered by the game's real renderer, in the viewport and on
**Render → Render Image (F12)**. Each exhibit is its own host; renderer code is never modified. Built the same way
as [blender-xray](../blender-xray) (the X-Ray museum): same transport, same build and add-on layout.

Protocol: [doc/protocol.md](doc/protocol.md). Museum stages (and what comes next: dhewm3, RBDOOM-3-BFG, Quake III,
Quake 2): [doc/museum.md](doc/museum.md). What each exhibit supports, Quake to BFG: [doc/support.md](doc/support.md) (Russian).

| Exhibit | Renderers | Host | Status |
|---|---|---|---|
| Doom 3, GPL (`id-Software/DOOM-3` @ `a9c49da`, 1.3.1 code), VS2022+ build | `r_renderer` back ends: ARB, ARB2, NV10, NV20, R200, switched live | `hosts/doom3` (`gamex86.dll` replaces the game) | code written, syntax-checked against the tree's headers; first build pending |
| Doom 3 BFG Edition, GPL (`id-Software/DOOM-3-BFG` @ `1caba19`) | GLSL | `hosts/doom3-bfg` (one file in a copy of the exe project) | same |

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

1. git, Visual Studio 2022+ with C++ for Win32; **MFC** for Doom 3 (the GPL DOOM3.exe links the editors);
   **DirectX SDK June 2010** for BFG (XAudio2 2.7, `DXSDK_DIR`).
2. The games: Doom 3 (patch 1.3.1) and/or Doom 3 BFG Edition; their data are read in place.
3. `git clone --recursive`, then `build.bat -Doom3Game "C:\Games\Doom 3" -BfgGame "...\DOOM 3 BFG Edition"`.
4. Install `runtime\idtech_bridge.zip`, set **Doom 3 host** to `runtime\doom3\bin\DOOM3.exe`, press F12.

Logs: `runtime\<exhibit>\home\idb_addon.log` and `runtime\<exhibit>\home\base\qconsole.log`.

## Tests

`test.bat` (inside Blender) or `test.bat -Python python` (unit tests only). 42 unit + 15 Blender tests
(checked with the `bpy` 5.1.2 module).

License: GPL-3.0-or-later, like the Doom 3 / BFG sources. Game data are not included.
