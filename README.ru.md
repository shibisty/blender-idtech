# idTech Bridge: музей рендеров idTech в Blender

*[English version](README.md)*

Blender отдаёт сцену (камеру, меши, материалы, лампы) внешнему процессу с **оригинальным** движком id Software
(от Quake до Doom 3 BFG) и показывает кадр, нарисованный настоящим рендером игры, во вьюпорте и по
**Render → Render Image (F12)**. Каждый экспонат — свой хост; код рендера и движка не меняется: только совместимость
сборки с VS2022+, мост подключается снаружи. Устроено так же, как [blender-xray](../blender-xray) (музей X-Ray):
тот же транспорт, та же схема сборки и аддона.

Протокол: [doc/protocol.md](doc/protocol.md). Этапы музея: [doc/museum.md](doc/museum.md). Что умеет каждый
экспонат, от Quake до BFG: [doc/support.md](doc/support.md). Примеры кадров: `_example/` (Git LFS).

| Экспонат | Рендер | Хост | Состояние (17.12) |
|---|---|---|---|
| Doom 3, GPL (`DOOM-3` @ `a9c49da`, код 1.3.1) | бэкенды `r_renderer`: ARB, ARB2, NV10, NV20, R200 — переключаются на лету | `hosts/doom3` (`gamex86.dll` вместо игры) | работает; сцена Bistro не помещается в буферы движка |
| Doom 3 BFG Edition, GPL (`DOOM-3-BFG` @ `1caba19`) | GLSL | `hosts/doom3-bfg` (файл в копии проекта exe) | работает на сценах размером с комнату; Bistro не помещается в бюджет геометрии 64 МБ |
| Quake (`Quake` @ `bf4ac42`, WinQuake) | программный, палитра 256 | `hosts/quake` (`sys_idb.c`, `vid_idb.c` вместо платформы Win32) | работает с пределами 1996 года как есть: простые сцены (8192 листа, ~30 тыс. треугольников) |
| Quake 2 (`Quake-2` @ `372afde`, 3.21) | `ref_gl.dll`, цветные лайтмапы | `hosts/quake2` (подмена имён в `sys_win.c`, `vid_dll.c`) | работает |
| Quake III Arena (`Quake-III-Arena` @ `dbe4ddb`, 1.32) | OpenGL, лайтмапы, шейдеры | `hosts/quake3` (подмена имён в `win_main.c`, `win_glimp.c`) | работает |
| Return to Castle Wolfenstein, одиночная (`RTCW-SP` @ `70951bc`) | OpenGL (idTech 3) | `hosts/rtcw` | работает |
| Wolfenstein: Enemy Territory (`Enemy-Territory` @ `40342a9`, 2.60b) | OpenGL (idTech 3) | `hosts/et` | работает (бесплатный релиз 2.60b) |

Экспонаты-карты (Quake, Quake 2, idTech 3) получают сцену картой, которую строит аддон (BSP29, BSP38, BSP46/47),
со светом, запечённым аддоном в лайтмапы, — как это делали инструменты карт игры.

## Скриншоты

Фрагмент сцены Bistro, кадр собственного рендера каждой игры:

| Doom 3 | Doom 3 BFG Edition (GLSL) |
|---|---|
| ![Doom 3](_example/doom3.png) | ![Doom 3 BFG](_example/doom3BFG.png) |

Тестовая комната `tools/f12.py` (пол и стены в клетку, два куба, Сюзанна, сфера, одна лампа) — одна и та же
сцена в каждом экспонате-карте:

| Quake | Quake 2 | Quake III Arena |
|---|---|---|
| ![Quake](_example/quake.png) | ![Quake 2](_example/quake2.png) | ![Quake III Arena](_example/quake3.png) |

| Return to Castle Wolfenstein | Wolfenstein: Enemy Territory | |
|---|---|---|
| ![RTCW](_example/rtcw.png) | ![Enemy Territory](_example/et.png) | |

Quake — палитра 256 цветов и одноцветный свет; Quake 2 — цветные лайтмапы, текстуры в палитре игры; idTech 3 —
лайтмапы на плоских гранях, свет в вершинах у гладких мешей. Текстуры RTCW и ET размывает сам движок (`r_rmse`:
текстуры из плоских цветов уменьшаются).

## Что умеет аддон

- Расширение Blender 4.2+ с движком рендера **idTech (museum)**: вьюпорт в режиме Rendered и F12 показывают кадры движка.
- Сцена: меши — статические модели движка, собранные в памяти (те же касательные и рёбра силуэта для стенсильных
  теней, что у моделей карт); масштаб объекта запекается в вершины. Метры Blender → единицы Doom (дюймы, 39.37 на метр).
- Материалы: Principled BSDF → текст материала Doom 3 (`diffusemap` из Base Color или цвета, `bumpmap` из Normal Map,
  `specularmap` из Specular/Roughness, `alphaTest` из Alpha, `blend add` из Emission); картинки — TGA рядом с хостом.
  Материал игры — свойство материала `idtech_material` (например `textures/base_wall/lfwall13f3`).
- Свет: точечная лампа → point light, прожектор → projected light, **Sun** → параллельный свет на всю сцену,
  цвет мира → ambient-свет (у Doom 3 нет неба, освещающего сцену). Проекция света игры — свойство лампы
  `idtech_texture` (например `lights/round`).
- Сцена: пустой мир под объекты Blender или карта игры (`game/mars_city1`): её `.proc`, лампы и статичные модели
  из `.map`; кнопка «Камера на старт игрока».
- Время анимированных материалов — кадр таймлайна Blender или часы движка.
- Интерфейс на английском, русском и украинском ([`i18n.py`](addon/idtech_bridge/i18n.py)).

## Устройство

```
addon/idtech_bridge/   расширение Blender 4.2+ (RenderEngine "idTech (museum)")
hosts/common/          мост: протокол (TCP, JSON, кадр в общей памяти); idb_bridge.cpp — Doom 3 и BFG,
                       idb_map_bridge.cpp + idb_map.h — экспонаты-карты (Quake 2, idTech 3)
hosts/doom3/           gamex86.dll (idbGame), compat\ (DxErr.h, пустая DxErr.lib, настройки сборки), patches\
hosts/doom3-bfg/       idb_bfg.cpp (добавляется в копию проекта Doom3BFG.exe), compat\, patches\
hosts/quake/           quake_idb.vcxproj, платформа без окна (sys_idb.c, vid_idb.c), мост, patches\0001 (C-путь без asm)
hosts/quake2/          quake2_idb.vcxproj, ref_gl_idb.vcxproj, мост idb_q2_glue.c
hosts/quake3/, rtcw/, et/  проекты idTech 3; мост — hosts\quake3\idb_q3_glue.c (общий)
build.bat, build.ps1   проверка окружения, исходники, сборка, runtime одной командой
test.bat, test.ps1     тесты аддона (модульные и в Blender)
tests/                 тесты
tools/fake_host.py     хост без движка (небо и сетка пола по камере): проверка аддона и тесты
tools/f12.py           F12 без интерфейса: blender -b --python tools\f12.py -- --profile quake2 --scene room --out кадр.png
museum/                исходники экспонатов — подмодули git (id-Software)
runtime/               собранные хосты (не в репозитории)
doc/                   протокол, этапы музея
```

Мост встроен так, как встраивается игровой код, и пользуется только интерфейсами, которые движок даёт игре
(`renderSystem`, `renderModelManager`, `declManager`, `cmdSystem`): консольная команда `idb_pump` раз в кадр
обслуживает Blender между кадрами, мир сцены — свой `idRenderWorld`, кадр — кроп окна, прочитанный `glReadPixels`
тем же способом, что команда `screenshot` движка.

## Быстрая проверка без движка

1. Установи аддон: Blender → Edit → Preferences → Get Extensions → Install from Disk… → zip папки
   `addon/idtech_bridge` (`build.bat` делает `runtime\idtech_bridge.zip`).
2. `python tools\fake_host.py`
3. В настройках аддона: Host = Attach, порт 47101. Render Engine = idTech (museum), вьюпорт → Rendered.
   Появится пол с сеткой 64 единицы, красная ось X и зелёная Y.

## С движком

1. Нужно: git, Visual Studio 2022 или новее с C++ для Win32 (берётся v143, без него — самый новый набор, у VS 2026 —
   v145). Для Doom 3 — компонент **MFC** (DOOM3.exe GPL собирается вместе с редакторами). Для BFG —
   **DirectX SDK June 2010** (XAudio2 2.7, переменная `DXSDK_DIR`).
2. Игры — данные не копируются, движок читает их из папки игры: Doom 3 (патч 1.3.1, `base\pak000.pk4`…), Doom 3 BFG
   (`base\*.resources`), Quake (`id1\pak0.pak`), Quake 2 (`baseq2\pak0.pak`), Quake III Arena (`baseq3`),
   RTCW (`Main`), Enemy Territory (`etmain`).
3. `git clone --recursive <этот репозиторий>`, затем
   `build.bat -Doom3Game "C:\Games\Doom 3" -Q2Game "C:\...\Quake 2" -Q3Game ... -RtcwGame ... -EtGame ...`
   (пути запоминаются в `runtime\<экспонат>\game_path.txt`; `-Exhibit quake2,quake3` — только эти). Если рядом есть
   клоны id-Software, подмодули берутся из них (`-Sources`, по умолчанию `C:\OSPanel6\home\references\idtech`).
4. Установи `runtime\idtech_bridge.zip`. Движок рендера **idTech (museum)**, экспонат — в панели idTech, F12.
   Каталоги игр — в настройках аддона (пусто — `game_path.txt`).

Журналы: `runtime\<экспонат>\home\idb_addon.log` (аддон) и `qconsole.log` движка в `runtime\<экспонат>\home`
(`base\`, `baseq2\`, `baseq3\`…). Если кадр Doom 3 чёрный — в настройках аддона «Чтение кадра» = «Задний буфер».

## Тесты

`test.bat` — все тесты аддона в Blender (ищется в Program Files\Blender Foundation или в PATH;
`test.bat -Blender "D:\Blender 5.1\blender.exe"`). Без Blender `test.bat -Python python` — только модульные (нужен
numpy). Сейчас: 69 модульных + 21 в Blender (Blender 5.1). Кадр каждого экспоната на тестовой комнате — `tools\f12.py` (примеры в `_example`).

Лицензия: GPL-3.0-or-later (как исходники id Software). Данные игр не входят и не распространяются.
