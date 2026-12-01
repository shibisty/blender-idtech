# IDB — протокол Blender ↔ хост рендера idTech (версия 0)

Транспорт и кадр — как у XRB в blender-xray (тот же клиент, тот же разбор JSON на стороне хоста), своё магическое
число кадра. Один хост = один процесс одного экспоната (`doom3`, `doom3-bfg`). Аддон запускает хост, подключается
по TCP и запрашивает кадры; кадр хост кладёт в разделяемую память.

## Транспорт

- TCP `127.0.0.1:<port>`; порт выбирает аддон и передаёт `+set idb_port <port>`.
- Сообщение = одна строка JSON в UTF-8, конец — `\n`.
- Если в сообщении есть поле `"bytes": N`, сразу после `\n` идут N байт данных (меш IDBM, текст материала).
- На запрос с полем `id` хост отвечает `{"id": <id>, "ok": true|false, ...}`; при ошибке — `"error": "<текст>"`.
  Запросы без `id` — без ответа.
- Хост выполняет команды в главном потоке движка, между кадрами (консольная команда `idb_pump`, см. ниже),
  в порядке прихода.

## Где работает мост

`idb_pump` — консольная команда, которая обслуживает очередь и ставит себя обратно за `wait`, поэтому выполняется
каждый кадр там же, где консольные команды (`screenshot`, `vid_restart`): вне `BeginFrame/EndFrame` (Doom 3) и вне
сборки кадра игрой (BFG, `com_smp 0`). Запускается из командной строки: `+idb_pump`.

- **Doom 3:** мост — `gamex86.dll` (замена игрового модуля, движок грузит её из своей папки первой).
  Игры нет: `idGame` отвечает пустыми ответами, `idGameEdit` разбирает только spawn args ламп и моделей.
- **BFG:** игра d3xp статически в exe — мост добавлен в копию проекта exe одним файлом; игра и меню остаются.

## Система координат

Оси Doom и Blender совпадают (Z вверх, правая система); единица Doom — дюйм, аддон умножает метры на
«Единиц на метр» (по умолчанию 39.37). Матрицы не передаются: `origin[3]` и `axis[9]` — строки idMat3
(ось X, ось Y, ось Z объекта). Масштаб объекта аддон запекает в вершины (движок требует единичные оси).
Камера: `axis` = [вперёд, влево, вверх] — как `renderView_t::viewaxis`.

## Кадр в разделяемой памяти

Заголовок — 64 байта, как у XRB (`hosts/common/idb_proto.h`), `magic = 'IDBF' (0x46424449)`, формат 1 = RGBA32F,
строки снизу вверх. Имя отображения — в ответе `frame` (`Local\idb_<port>_<n>`).

Значения — пиксели заднего (или переднего) буфера игры 0..1; с `gamma: 1` к ним применяется гамма-рампа игры
(`r_gamma`, `r_brightness`: в игре это аппаратная рампа, `glReadPixels` её не видит), с `linear: 1` — sRGB → linear.

## Команды

| cmd | поля | ответ |
|---|---|---|
| `hello` | `client`, `proto` | `engine` (`doom3`/`doom3-bfg`), `renderer` (бэкенд, который выберет движок), `renderers` (доступные на этой видеокарте), `maps` (все `maps/**/*.proc`), `map`, `gl_vendor`, `gl_renderer`, `gl_version` |
| `stage` | `map` (`""` — пустой мир) | после загрузки: `.proc` карты + из `.map` лампы `light` и статичные модели (`model`, кроме md5) |
| `status` | — | `map`, `map_ready`, `frame`, `w`, `h`, `objects`, `lights`, `map_entities`, `map_lights`, `start` (info_player_start: x, y, z, yaw), `bounds` (по `_area*` карты) |
| `camera` | `origin[3]`, `axis[9]`, `fov_x`, `fov_y` (градусы), `znear` (единицы, ставит `r_znear`) | дальней плоскости нет (бесконечная проекция) |
| `env` | `time` — секунды для материалов; `-1` — часы движка | |
| `frame` | `w`, `h`, `settle` (сколько раз отрисовать), `gamma`, `linear` | `shm`, `buf`, `w`, `h`, `seq`, `ms`, `frame` |
| `material.put` | `name`, `bytes` + тело материала `{ ... }` (текст .mtr) | `ok`, если материал разобрался |
| `object.put` | `oid`, `origin`, `axis`, `shadow` (0/1), `bytes` + меш IDBM | `ok` |
| `object.xform` | `oid`, `origin`, `axis` | |
| `object.remove` | `oid` | |
| `light.put` | `lid`, `type` (`point`/`spot`/`sun`), `origin`, `color[3]`, `shadows`, `specular`; point/sun: `radius[3]`, `center[3]`; spot: `target`, `right`, `up`; `texture` — материал света игры (необязательно) | |
| `light.remove` | `lid` | |
| `ambient` | `color[3]` (нули — убрать), `origin`, `radius[3]` | один ambient-свет `lights/idb_ambient` |
| `cvar` | `name`, `value` (необязательно) | `value`, `renderer` — так меняется `r_renderer` без перезапуска |
| `console` | `line` | строка в буфер команд движка |
| `scene.clear` | — | убрать объекты и лампы Blender |
| `quit` | — | `ok`, затем `quit` |

`sun` — параллельный свет (`renderLight_t::parallel`) с материалом `lights/idb_sun` (проекция `_white`, без
затухания) на коробку сцены; `center` — направление на солнце. Материалы `lights/idb_sun` и `lights/idb_ambient`
мост создаёт при старте (`declManager->CreateNewDecl`).

## Меш IDBM

```
u32 'IDBM', u32 version = 1, u32 numSurfaces
по поверхностям:
    u16 nameLength, char name[]      материал (idb/m_<хэш> из material.put или материал игры)
    u32 numVerts, u32 numIndexes
    f32 verts[numVerts][8]           xyz (единицы Doom), st (t сверху вниз), normal
    u32 indexes[numIndexes]          обход Doom: по часовой стрелке с лицевой стороны
```

Не больше 65535 вершин на поверхность (BFG: `triIndex_t` 16 бит); аддон режет сам. Хост строит статическую
модель: `AllocModel` → `AllocSurfaceTriangles` → `AddSurface` → `FinishSurfaces` (та же очистка, касательные и рёбра
силуэта для теневых объёмов, что у моделей карт), нормали Blender сохраняются (`generateNormals = false`).

## Текстуры

Аддон пишет TGA (32 бит, начало снизу) в `<fs_savepath>/base/textures/idb/` — их видит файловая система движка
(путь сохранений входит в пути поиска). Имена — хэш пикселей, поэтому изменённая картинка — новый файл.
