# Музей idTech: этапы

Как у музея X-Ray (blender-xray): каждый этап — экспонат с исходниками в подмодуле, мостом в `hosts\<экспонат>`,
правками сборки только в `patches\*.patch` (рендер не трогаем), шагом в `build.ps1`, `runtime\<экспонат>` и
профилем в аддоне. Протокол IDB и аддон общие. Исходники — официальные релизы id Software под GPL
(локальные клоны: `C:\OSPanel6\home\idtech`).

| Этап | Экспонат | Исходники | Рендеры | Как встроен мост | Состояние |
|---|---|---|---|---|---|
| **I1** | `doom3` | `id-Software/DOOM-3` @ `a9c49da` (GPL, 22.11.2011; код 1.3.1) | бэкенды `r_renderer`: ARB, ARB2, NV10, NV20, R200 (переключение на лету) | `gamex86.dll` вместо игры | код написан, синтаксис проверен по заголовкам; ждёт первой сборки |
| **I2** | `doom3-bfg` | `id-Software/DOOM-3-BFG` @ `1caba19` (GPL, 2012) | GLSL (interaction-шейдеры BFG) | файл в копии проекта exe, игра d3xp остаётся | код написан, синтаксис проверен; ждёт первой сборки |
| I3 | `dhewm3` | dhewm/dhewm3 (SDL2, x64) | ARB, ARB2 | `base.dll` (своя ABI игры) | после I1 — «Doom 3 после сообщества» |
| I4 | `rbdoom3bfg` | RobertBeckebans/RBDOOM-3-BFG | PBR, shadow maps, HDR; OpenGL / Vulkan / DX12 (NVRHI) | как I2 | после I2 |
| I5 | `quake3` | `id-Software/Quake-III-Arena` (idTech 3) | `renderer` (OpenGL 1.x, лайтмапы, шейдеры .shader) | `cgame`/`ui` в QVM или DLL; сцена — `trap_R_AddRefEntityToScene` | позже |
| I6 | `rtcw`, `et` | `RTCW-SP`, `RTCW-MP`, `Enemy-Territory` (idTech 3 + туман, foliage) | renderer idTech 3 RTCW | как I5 | позже |
| I7 | `quake2` | `id-Software/Quake-2` (idTech 2) | `ref_gl`, `ref_soft` — отдельные DLL рендера | ref DLL грузится напрямую мостом (интерфейс `refexport_t`) | позже |
| I8 | `quake` | `id-Software/Quake` (WinQuake/GLQuake) | software, GL | модели — .mdl, нет внешнего API | по желанию |
| — | `doom`, `wolf3d` | `id-Software/DOOM`, `wolf3d` | 2.5D / raycaster | не рисуют произвольные меши: только карты-экспонаты | вне музея мешей |

## I1 — Doom 3 (GPL 2011)

Что отличает экспонат от магазинного DOOM3.exe 1.3.1: по README.txt дерева, в GPL-релизе нет «Carmack's reverse»
(отрисовки теневых объёмов методом depth fail, патент Creative); остальной рендер — код игры.

Бэкенды выбираются `r_renderer` (без перезапуска: `SetBackEndRenderer` в начале кадра) и проверяются расширениями
видеокарты, как в `R_*_Init` движка; что доступно — в `hello.renderers`. NV10/NV20 требуют
`GL_NV_register_combiners` (драйверы NVIDIA обычно ещё его выставляют), R200 — `GL_ATI_fragment_shader`
(старые Radeon); без них движок откатывается к ARB2.

Сборка: `neo\doom.sln` (VS2010) целиком на VS2022+, конфигурация Release|Win32. Нужны MFC (DOOM3.exe собирается
с редакторами), DirectX SDK не нужен (`DxErr.h` и пустая `DxErr.lib` — в `hosts\doom3\compat`).

Ворота: один объект в 5 бэкендах = снимки игры; карта `game/mars_city1` с камерой на старте игрока.

## I2 — Doom 3 BFG Edition (GPL 2012)

Рендер переписан: GLSL, `idRenderBackend` в другом потоке (`com_smp`), 16-битные индексы, другие форматы вершин и
кэш картинок (`generated/*.bimage`). Мост работает с `com_smp 0` и тем же порядком, что `R_ReadTiledPixels`
(сбросить список команд, отрисовать вид, выполнить, прочитать задний буфер).

Сборка: `neo\doomexe.vcxproj` → `doomexe_idb.vcxproj` (копия + `idb_bfg.cpp`), DirectX SDK June 2010 обязателен
(XAudio2 2.7). Правка 0001: в VS2017+ нет `CodeAnalysis\SourceAnnotations.h`.

Бюджет геометрии. Вся геометрия BFG живёт в постоянных кэшах `renderer/VertexCache.h`: 31 МБ статических буферов
(создаются при загрузке уровня) и 31 МБ на кадр; переполнение — `idLib::Error`/`FatalError` внутри задания
фронтенда, процесс падает с 0xC0000374 (02.12, Bistro: 2,8 млн треугольников). Движок не меняем — меняем, что ему
отдаём: мост кладёт меши Blender в статические буферы так же, как загрузка уровня (`R_CreateStaticBuffersForTri`),
пока они помещаются (вершина — 32 байта `idDrawVert` + 2 × 16 байт `idShadowVert`, т.е. ~500 тыс. вершин), остальное
идёт через кадровый кэш, а кадр, который туда не влезет, мост отклоняет с ошибкой. Аддон отправляет BFG не больше
«Бюджета геометрии (BFG)» вершин (400 тыс. по умолчанию): объекты упрощаются кластеризацией вершин (LOD), доля
каждого — по угловому размеру, вне кадра (только тени) — сильнее. Это ограничение экспоната, как у игр 2012 года.

Фон. BFG не очищает цветовой буфер (уровень игры закрывает весь экран; `r_clear` в BFG только объявлен): где у сцены
Blender нет геометрии, оставался прошлый кадр — главное меню. Мост очищает задний буфер перед выполнением команд.

## Общее

- Аддон: профиль → список бэкендов из `hello` (`renderers` — что умеет эта видеокарта), путь к игре на профиль
  (`runtime\<экспонат>\game_path.txt`), отдельный `runtime\<экспонат>\home` (fs_savepath).
- Материалы Blender → текст .mtr (diffusemap, bumpmap, specularmap, alphaTest, add) + TGA; свой материал игры —
  свойство `idtech_material` материала Blender.
- Сравнение экспонатов (шторка) — как B11 в blender-xray: Doom 3 ARB2 vs BFG GLSL vs RBDOOM PBR.
