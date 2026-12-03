# idTech Bridge: музей рендеров idTech в Blender

*[English version](README.md)*

Blender отдаёт сцену (камеру, меши, материалы, лампы) внешнему процессу с **оригинальным** движком idTech 4 и
показывает кадр, нарисованный настоящим рендером игры, во вьюпорте и по **Render → Render Image (F12)**. Каждый
экспонат — свой хост; код рендеров не меняется. Устроено так же, как [blender-xray](../blender-xray) (музей X-Ray):
тот же транспорт, та же схема сборки и аддона.

Протокол: [doc/protocol.md](doc/protocol.md). Этапы музея (и что дальше: dhewm3, RBDOOM-3-BFG, Quake III, Quake 2):
[doc/museum.md](doc/museum.md). Что умеет каждый экспонат, от Quake до BFG: [doc/support.md](doc/support.md).

| Экспонат | Рендеры | Хост | Состояние |
|---|---|---|---|
| Doom 3, GPL (`id-Software/DOOM-3` @ `a9c49da`, код 1.3.1), сборка VS2022+ | бэкенды `r_renderer`: ARB, ARB2, NV10, NV20, R200 — переключаются на лету | `hosts/doom3` (`gamex86.dll` вместо игры) | код написан, синтаксис проверен по заголовкам дерева; первая сборка — у пользователя |
| Doom 3 BFG Edition, GPL (`id-Software/DOOM-3-BFG` @ `1caba19`) | GLSL | `hosts/doom3-bfg` (файл в копии проекта exe) | то же |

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
hosts/common/          мост: протокол (TCP, JSON, кадр в общей памяти) и idb_bridge.cpp — общий для Doom 3 и BFG
hosts/doom3/           gamex86.dll (idbGame), compat\ (DxErr.h, пустая DxErr.lib, настройки сборки), patches\
hosts/doom3-bfg/       idb_bfg.cpp (добавляется в копию проекта Doom3BFG.exe), compat\, patches\
build.bat, build.ps1   проверка окружения, исходники, сборка, runtime одной командой
test.bat, test.ps1     тесты аддона (модульные и в Blender)
tests/                 тесты
tools/fake_host.py     хост без движка (небо и сетка пола по камере): проверка аддона и тесты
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
2. Игра: Doom 3 (патч 1.3.1, `base\pak000.pk4`…) и/или Doom 3 BFG Edition (`base\*.resources`) — данные не
   копируются, движок читает их из папки игры.
3. `git clone --recursive <этот репозиторий>`, затем
   `build.bat -Doom3Game "C:\Games\Doom 3" -BfgGame "C:\...\DOOM 3 BFG Edition"` (пути запоминаются в
   `runtime\<экспонат>\game_path.txt`). Если рядом есть клоны id-Software (`C:\OSPanel6\home\idtech\DOOM-3`,
   `\DOOM-3-BFG`), подмодули берутся из них (`-Sources`).
4. Установи `runtime\idtech_bridge.zip`. В настройках аддона «Хост Doom 3» = `runtime\doom3\bin\DOOM3.exe`
   (хост BFG найдётся рядом). Движок рендера **idTech (museum)**, F12.

Журналы: `runtime\<экспонат>\home\idb_addon.log` (аддон) и `runtime\<экспонат>\home\base\qconsole.log` (движок,
`logFile 2`). Если кадр Doom 3 чёрный — в настройках аддона «Чтение кадра» = «Задний буфер».

## Тесты

`test.bat` — все тесты аддона в Blender (ищется в Program Files\Blender Foundation или в PATH;
`test.bat -Blender "D:\Blender 5.1\blender.exe"`). Без Blender `test.bat -Python python` — только модульные (нужен
numpy). Сейчас: 42 модульных + 15 в Blender (проверено с модулем `bpy` 5.1.2).

C++ моста проверен `clang -fsyntax-only` по заголовкам обоих деревьев (MinGW-заголовки Windows); сборка MSVC и
запуск с игрой — первым запуском `build.bat`.

Лицензия: GPL-3.0-or-later (как исходники Doom 3 / BFG). Данные игр не входят и не распространяются.
