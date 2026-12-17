"""Перевод интерфейса аддона на языки Blender (Edit > Preferences > Interface > Translation).

Исходные строки (msgid) — английские, прямо в коде. Здесь — переводы; язык выбирает Blender, без перевода
остаётся английский. Добавить язык: код локали Blender в LANGS и столбец в каждой строке T (порядок — как в LANGS).
Строки с подстановками (%s, %d, %.0f) переводятся до подстановки: tr("loading map %s…", name).
"""
import bpy

LANGS = ("ru_RU", "uk_UA")

# msgid: (ru_RU, uk_UA)
T = {
    # движок рендера и состояния хоста
    "idTech (museum)": ("idTech (музей)", "idTech (музей)"),
    "stopped": ("остановлен", "зупинено"),
    "starting": ("запуск", "запуск"),
    "loading": ("загрузка", "завантаження"),
    "ready": ("готов", "готово"),
    "error": ("ошибка", "помилка"),

    # настройки сцены
    "Engine": ("Движок", "Рушій"),
    "Doom 3 (idTech 4)": ("Doom 3 (idTech 4)", "Doom 3 (idTech 4)"),
    "Doom 3 BFG Edition": ("Doom 3 BFG Edition", "Doom 3 BFG Edition"),
    "Doom 3 GPL source release (2011), OpenGL back ends ARB, ARB2, NV10, NV20, R200": (
        "Исходники Doom 3 под GPL (2011), бэкенды OpenGL ARB, ARB2, NV10, NV20, R200",
        "Сирці Doom 3 під GPL (2011), бекенди OpenGL ARB, ARB2, NV10, NV20, R200"),
    "Doom 3 BFG Edition GPL source release (2012), GLSL renderer": (
        "Исходники Doom 3 BFG Edition под GPL (2012), рендер на GLSL",
        "Сирці Doom 3 BFG Edition під GPL (2012), рендер на GLSL"),
    "Renderer": ("Рендер", "Рендер"),
    "What the engine picks itself: ARB2, then R200, NV20, NV10, ARB": (
        "Что выберет сам движок: ARB2, затем R200, NV20, NV10, ARB",
        "Що обере сам рушій: ARB2, потім R200, NV20, NV10, ARB"),
    "Fixed function with ARB extensions (GeForce 2 / Radeon 7500 class)": (
        "Фиксированный конвейер с расширениями ARB (класс GeForce 2 / Radeon 7500)",
        "Фіксований конвеєр із розширеннями ARB (клас GeForce 2 / Radeon 7500)"),
    "ARB vertex and fragment programs (GeForce FX / Radeon 9500 and newer)": (
        "Вершинные и фрагментные программы ARB (GeForce FX / Radeon 9500 и новее)",
        "Вершинні та фрагментні програми ARB (GeForce FX / Radeon 9500 і новіші)"),
    "NVIDIA register combiners, GeForce 2/4 MX": (
        "Register combiners NVIDIA, GeForce 2/4 MX", "Register combiners NVIDIA, GeForce 2/4 MX"),
    "NVIDIA register combiners + vertex programs, GeForce 3/4 Ti": (
        "Register combiners NVIDIA + вершинные программы, GeForce 3/4 Ti",
        "Register combiners NVIDIA + вершинні програми, GeForce 3/4 Ti"),
    "ATI_fragment_shader, Radeon 8500/9000": ("ATI_fragment_shader, Radeon 8500/9000", "ATI_fragment_shader, Radeon 8500/9000"),
    "Doom 3 BFG: GLSL interaction shaders": ("Doom 3 BFG: шейдеры взаимодействий на GLSL", "Doom 3 BFG: шейдери взаємодій на GLSL"),
    "Scene": ("Сцена", "Сцена"),
    "Blender scene": ("Сцена Blender", "Сцена Blender"),
    "Empty world; the frame shows the objects and lights of the Blender scene": (
        "Пустой мир, в кадре — объекты и лампы сцены Blender",
        "Порожній світ, у кадрі — об'єкти та лампи сцени Blender"),
    "Game map": ("Карта игры", "Мапа гри"),
    "A map of the game (its .proc geometry, lights and static models) plus the scene objects": (
        "Карта игры (геометрия .proc, лампы и статичные модели) + объекты сцены",
        "Мапа гри (геометрія .proc, лампи та статичні моделі) + об'єкти сцени"),
    "Map": ("Карта", "Мапа"),
    "Map in maps/, without extension, e.g. game/mars_city1": (
        "Карта в maps/ без расширения, например game/mars_city1",
        "Мапа в maps/ без розширення, наприклад game/mars_city1"),
    "Units per meter": ("Единиц на метр", "Одиниць на метр"),
    "Doom 3 units in one Blender meter (a unit is an inch: 39.37)": (
        "Единиц Doom 3 в метре Blender (единица — дюйм: 39.37)",
        "Одиниць Doom 3 у метрі Blender (одиниця — дюйм: 39.37)"),
    "Material time": ("Время материалов", "Час матеріалів"),
    "Timeline": ("Таймлайн", "Таймлайн"),
    "Animated materials follow the current frame of the Blender timeline": (
        "Анимированные материалы идут по текущему кадру таймлайна Blender",
        "Анімовані матеріали йдуть за поточним кадром таймлайна Blender"),
    "Engine clock": ("Часы движка", "Годинник рушія"),
    "Animated materials run on the engine clock": (
        "Анимированные материалы идут по часам движка", "Анімовані матеріали йдуть за годинником рушія"),
    "World as ambient light": ("Мир как рассеянный свет", "Світ як розсіяне світло"),
    "Doom 3 has no sky light: the World colour becomes one ambient light over the scene": (
        "В Doom 3 нет света неба: цвет мира становится одним ambient-светом на всю сцену",
        "У Doom 3 немає світла неба: колір світу стає одним ambient-світлом на всю сцену"),
    "Ambient strength": ("Сила рассеянного", "Сила розсіяного"),
    "Flip normal map Y": ("Перевернуть Y карт нормалей", "Перевернути Y карт нормалей"),
    "Blender normal maps are OpenGL style (Y up); Doom 3 reads Y down": (
        "Карты нормалей Blender — в стиле OpenGL (Y вверх), Doom 3 читает Y вниз",
        "Карти нормалей Blender — у стилі OpenGL (Y угору), Doom 3 читає Y донизу"),
    "Game gamma": ("Гамма игры", "Гама гри"),
    "Apply r_gamma / r_brightness of the engine (a hardware ramp in the game)": (
        "Применить r_gamma / r_brightness движка (в игре — аппаратная гамма-рампа)",
        "Застосувати r_gamma / r_brightness рушія (у грі — апаратна гама-рампа)"),
    "Viewport scale": ("Масштаб вьюпорта", "Масштаб в'юпорта"),
    "Engine frame resolution relative to the viewport": (
        "Разрешение кадра движка относительно вьюпорта", "Роздільність кадру рушія відносно в'юпорта"),
    "Frames (F12)": ("Кадров (F12)", "Кадрів (F12)"),
    "Frames rendered before the capture": ("Сколько кадров отрисовать до снимка", "Скільки кадрів відмалювати до знімка"),

    # свет и графика
    "Sun": ("Солнце", "Сонце"),
    "Lamps": ("Лампы", "Лампи"),
    "Bounce": ("Отражённый", "Відбите"),
    "Graphics": ("Графика", "Графіка"),
    ("Engine light colour per unit of Blender Sun strength (W/m², with the light's exposure): "
     "strength 3 x 0.333 = 1.0, as SUN_UNIT 3 of blender-xray"): (
        "Цвет света движка на единицу силы Sun в Blender (Вт/м², с учётом экспозиции лампы): сила 3 x 0.333 = 1.0, "
        "как SUN_UNIT 3 в blender-xray",
        "Колір світла рушія на одиницю сили Sun у Blender (Вт/м², з урахуванням експозиції лампи): сила 3 x 0.333 = "
        "1.0, як SUN_UNIT 3 у blender-xray"),
    "Engine light colour per watt of Blender point/spot/area lights: 1000 W x 0.001 = 1.0": (
        "Цвет света движка на ватт точечных, прожекторов и площадных ламп: 1000 Вт x 0.001 = 1.0",
        "Колір світла рушія на ват точкових, прожекторів і площинних ламп: 1000 Вт x 0.001 = 1.0"),
    "Doom 3 has no global illumination: designers placed fill lights. This adds one shadowless, specular-free parallel light from below, opposite the sun, at this share of the sun colour": (
        "Глобального освещения в Doom 3 нет: дизайнеры ставили заполняющие лампы. Здесь — один параллельный свет "
        "снизу, напротив солнца, без теней и бликов, такой доли цвета солнца",
        "Глобального освітлення в Doom 3 немає: дизайнери ставили заповнювальні лампи. Тут — одне паралельне світло "
        "знизу, навпроти сонця, без тіней і відблисків, такої частки кольору сонця"),
    "Light scale (r_lightScale)": ("Масштаб света (r_lightScale)", "Масштаб світла (r_lightScale)"),
    "Geometry budget (BFG)": ("Бюджет геометрии (BFG)", "Бюджет геометрії (BFG)"),
    "Outdoor lighting": ("Свет на открытом месте", "Світло на відкритому місці"),
    "As in Doom 3 maps": ("Как на картах Doom 3", "Як на картах Doom 3"),
    ("As the game's open areas (commoutside): the sun is one huge point light over the area with its light "
     "centre raised towards the sun and a cloud projection, the sky is a lights/ambientLight box"): (
        "Как открытые участки игры (commoutside): солнце — одна огромная точечная лампа на весь участок, центр света "
        "поднят к солнцу, проекция облаков; небо — коробка lights/ambientLight",
        "Як відкриті ділянки гри (commoutside): сонце — одна величезна точкова лампа на всю ділянку, центр світла "
        "піднято до сонця, проекція хмар; небо — коробка lights/ambientLight"),
    "Parallel lights": ("Параллельные лампы", "Паралельні лампи"),
    "Parallel lights (the engine's parallel key) and an ambient light without falloff": (
        "Параллельные лампы (ключ parallel движка) и ambient без спада",
        "Паралельні лампи (ключ parallel рушія) і ambient без спаду"),
    "Cloud pattern": ("Облака", "Хмари"),
    "Find the object that darkens the frame": ("Найти объект, который затемняет кадр", "Знайти об'єкт, що затемнює кадр"),
    ("Debug: renders small frames with different sets of scene objects and finds by halving the one whose presence "
     "makes the frame dark (see idb_addon.log)"): (
        "Отладка: рендерит маленькие кадры с разными наборами объектов и делением пополам находит тот, из-за которого "
        "кадр темнеет (см. idb_addon.log)",
        "Налагодження: рендерить маленькі кадри з різними наборами об'єктів і поділом навпіл знаходить той, через який "
        "кадр темніє (див. idb_addon.log)"),
    "Good budget": ("Хороший бюджет", "Добрий бюджет"),
    "Bad budget": ("Плохой бюджет", "Поганий бюджет"),
    "Simplify to fit": ("Упрощать под бюджет", "Спрощувати під бюджет"),
    ("Simplify objects (vertex clustering) so more of the scene fits the BFG budget. Off: objects stay whole, the "
     "ones in view, large and near first; the rest is left out"): (
        "Упрощать объекты (кластеризация вершин), чтобы в бюджет BFG вошло больше сцены. Выключено: объекты целиком, "
        "сначала крупные и близкие в кадре; остальное не попадает",
        "Спрощувати об'єкти (кластеризація вершин), щоб у бюджет BFG увійшло більше сцени. Вимкнено: об'єкти цілком, "
        "спершу великі й близькі в кадрі; решта не потрапляє"),
    "Textures": ("Текстуры", "Текстури"),
    "Maximum": ("Максимум", "Максимум"),
    "Engine defaults": ("Как в движке", "Як у рушії"),
    "What the engine sets by default": ("Значения движка по умолчанию", "Значення рушія за замовчуванням"),
    ("Highest settings of the engine: Doom 3 uncompressed (as Ultra), BFG high quality compression; anisotropy 16, "
     "no LOD bias"): (
        "Высшие настройки движка: Doom 3 без сжатия (как Ultra), BFG — качественное сжатие; анизотропия 16, без "
        "смещения LOD",
        "Найвищі налаштування рушія: Doom 3 без стиснення (як Ultra), BFG — якісне стиснення; анізотропія 16, без "
        "зсуву LOD"),
    "Sun projection lights/asstemp2a, the image of the game's lights/xray02": (
        "Проекция солнца lights/asstemp2a — картинка lights/xray02 из игры",
        "Проекція сонця lights/asstemp2a — картинка lights/xray02 з гри"),
    ("BFG keeps geometry in fixed 31 MB vertex caches and the engine is not changed: the scene is simplified to this "
     "many vertices, large and near objects in view least"): (
        "BFG хранит геометрию в постоянных буферах по 31 МБ, движок не меняем: сцена упрощается до стольких вершин — "
        "крупные и близкие объекты в кадре меньше, остальные сильнее",
        "BFG тримає геометрію в постійних буферах по 31 МБ, рушій не змінюємо: сцена спрощується до стількох вершин — "
        "великі й близькі об'єкти в кадрі менше, решта сильніше"),
    "Engine multiplier of all lights; 0 = engine default (Doom 3: 2, BFG: 3)": (
        "Множитель всех ламп в движке; 0 — значение движка (Doom 3: 2, BFG: 3)",
        "Множник усіх ламп у рушії; 0 — значення рушія (Doom 3: 2, BFG: 3)"),
    "Shadows (r_shadows)": ("Тени (r_shadows)", "Тіні (r_shadows)"),
    "Stencil shadow volumes (r_skipShadows in BFG)": ("Теневые объёмы в стенсиле (Doom 3)", "Тіньові об'єми в стенсилі (Doom 3)"),
    "No specular (r_skipSpecular)": ("Без бликов (r_skipSpecular)", "Без відблисків (r_skipSpecular)"),
    "No bump maps (r_skipBump)": ("Без карт нормалей (r_skipBump)", "Без карт нормалей (r_skipBump)"),
    "No ambient lights (r_skipAmbient)": ("Без ambient-света (r_skipAmbient)", "Без ambient-світла (r_skipAmbient)"),
    "Antialiasing (r_multiSamples)": ("Сглаживание (r_multiSamples)", "Згладжування (r_multiSamples)"),
    "MSAA of the engine window; a change restarts the video (vid_restart)": (
        "MSAA окна движка; смена перезапускает видео (vid_restart)", "MSAA вікна рушія; зміна перезапускає відео (vid_restart)"),
    "Off": ("Выкл", "Вимк"),
    "2x": ("2x", "2x"), "4x": ("4x", "4x"), "8x": ("8x", "8x"),
    "Motion blur (r_motionBlur)": ("Размытие движения (r_motionBlur)", "Розмиття руху (r_motionBlur)"),
    "BFG: motion blur quality, 0 = off": ("BFG: качество размытия движения, 0 — выкл", "BFG: якість розмиття руху, 0 — вимк"),

    # экспонат Quake
    "Quake": ("Quake", "Quake"),
    "WinQuake GPL source release (1999), software renderer; the scene becomes a BSP map with baked lightmaps": (
        "Исходники WinQuake под GPL (1999), программный рендер; сцена становится картой BSP с запечённым светом",
        "Вихідні коди WinQuake під GPL (1999), програмний рендер; сцена стає картою BSP із запеченим світлом"),
    "Software": ("Программный", "Програмний"),
    "Quake: the 8-bit software renderer of WinQuake": (
        "Quake: 8-битный программный рендер WinQuake", "Quake: 8-бітний програмний рендер WinQuake"),
    "Triangles (Quake)": ("Треугольники (Quake)", "Трикутники (Quake)"),
    "At most this many triangles of the scene go to the Quake map. The engine allows 8192 BSP leafs (about 2300 planes): whole objects go in, those with the most area per plane first (walls, streets, roofs); small and smooth objects are left out": (
        "Не больше стольких треугольников сцены попадает в карту Quake. Движок допускает 8192 листа BSP (около 2300 "
        "плоскостей): объекты берутся целиком, первыми — с наибольшей площадью на плоскость (стены, улицы, крыши); "
        "мелкие и гладкие объекты выпадают",
        "Не більше стількох трикутників сцени потрапляє в карту Quake. Рушій допускає 8192 листки BSP (близько 2300 "
        "площин): об'єкти беруться цілком, першими — з найбільшою площею на площину (стіни, вулиці, дахи); дрібні "
        "та гладкі об'єкти випадають"),
    "Texels per unit (Quake)": ("Текселей на единицу (Quake)", "Текселів на одиницю (Quake)"),
    "Texture resolution on the map: Quake textures have about 1 texel per unit (an inch). Faces are cut every 224 texels and lit every 16: less resolution leaves room for more of the scene": (
        "Разрешение текстур на карте: у текстур Quake около 1 текселя на единицу (дюйм). Грани режутся через 224 "
        "текселя, свет — через 16: меньше разрешение — больше сцены влезает",
        "Роздільність текстур на карті: у текстур Quake близько 1 текселя на одиницю (дюйм). Грані ріжуться через 224 "
        "текселі, світло — через 16: менша роздільність — більше сцени вміщується"),
    "Sky light (Quake)": ("Свет неба (Quake)", "Світло неба (Quake)"),
    "Light of the sky dome as a share of the sun, with shadows: each lightmap sample sees part of the sky (as later Quake light tools; id's light.exe had none). 0: no sky light": (
        "Свет небосвода в долях солнца, с тенями: каждая точка карты освещения видит часть неба (как поздние "
        "утилиты света Quake; у light.exe id его не было). 0 — без света неба",
        "Світло небосхилу в частках сонця, з тінями: кожна точка карти освітлення бачить частину неба (як пізні "
        "утиліти світла Quake; у light.exe id його не було). 0 — без світла неба"),
    "Sky samples (Quake)": ("Лучей к небу (Quake)", "Променів до неба (Quake)"),
    "Rays to the sky per lightmap sample: more is smoother and slower": (
        "Лучей к небу на точку карты освещения: больше — ровнее и медленнее",
        "Променів до неба на точку карти освітлення: більше — рівніше й повільніше"),
    "Exposure (Quake)": ("Экспозиция (Quake)", "Експозиція (Quake)"),
    "Multiplier of the sun, sky and ambient light of the map (128 in the lightmap is the texture as is)": (
        "Множитель солнца, неба и фонового света карты (128 в карте освещения — текстура как есть)",
        "Множник сонця, неба та фонового світла карти (128 у карті освітлення — текстура як є)"),
    "Light radius (Quake)": ("Радиус света (Quake)", "Радіус світла (Quake)"),
    "Multiplier of the light value of point/spot lights (light.exe: radius and brightness at once); 1 = the radius of the Doom 3 exhibit (4 m per 100 W)": (
        "Множитель значения light точечных ламп и прожекторов (light.exe: радиус и яркость сразу); 1 — радиус "
        "экспоната Doom 3 (4 м на 100 Вт)",
        "Множник значення light точкових ламп і прожекторів (light.exe: радіус і яскравість одразу); 1 — радіус "
        "експоната Doom 3 (4 м на 100 Вт)"),
    "%d of %d triangles, %d faces, %d leafs, %d textures": (
        "%d из %d треугольников, %d граней, %d листьев, %d текстур",
        "%d з %d трикутників, %d граней, %d листків, %d текстур"),
    "Quake (WinQuake, software)": ("Quake (WinQuake, программный)", "Quake (WinQuake, програмний)"),
    "%d of %d triangles, %d surfaces, %d lightmaps": ("%d из %d треугольников, %d поверхностей, %d лайтмап",
                                                      "%d з %d трикутників, %d поверхонь, %d лайтмап"),
    "Quake III Arena (idTech 3)": ("Quake III Arena (idTech 3)", "Quake III Arena (idTech 3)"),
    "Quake III Arena GPL source release (2005), OpenGL renderer; the scene becomes a BSP46 map with lightmaps, as q3map built them": (
        "Исходники Quake III Arena под GPL (2005), рендер OpenGL; сцена становится картой BSP46 с лайтмапами, как "
        "их строил q3map",
        "Сирці Quake III Arena під GPL (2005), рендер OpenGL; сцена стає картою BSP46 з лайтмапами, як їх будував q3map"),
    "Return to Castle Wolfenstein": ("Return to Castle Wolfenstein", "Return to Castle Wolfenstein"),
    "RTCW single player GPL source release (2010), idTech 3 OpenGL renderer; the scene becomes a BSP47 map": (
        "Исходники одиночной RTCW под GPL (2010), рендер OpenGL idTech 3; сцена становится картой BSP47",
        "Сирці одиночної RTCW під GPL (2010), рендер OpenGL idTech 3; сцена стає картою BSP47"),
    "Wolfenstein: Enemy Territory": ("Wolfenstein: Enemy Territory", "Wolfenstein: Enemy Territory"),
    "Enemy Territory GPL source release (2010), idTech 3 OpenGL renderer; the scene becomes a BSP47 map": (
        "Исходники Enemy Territory под GPL (2010), рендер OpenGL idTech 3; сцена становится картой BSP47",
        "Сирці Enemy Territory під GPL (2010), рендер OpenGL idTech 3; сцена стає картою BSP47"),
    "OpenGL": ("OpenGL", "OpenGL"),
    "idTech 3: the OpenGL renderer of the game": ("idTech 3: рендер OpenGL игры", "idTech 3: рендер OpenGL гри"),
    "Triangles (idTech 3)": ("Треугольники (idTech 3)", "Трикутники (idTech 3)"),
    "At most this many triangles of the scene go to the map (q3map held 512K vertices and indexes, the renderer draws at most 65536 surfaces a frame): whole objects, the largest first": (
        "Не больше стольких треугольников сцены попадает в карту (q3map держал 512K вершин и индексов, рендер рисует "
        "не больше 65536 поверхностей за кадр): целые объекты, крупные первыми",
        "Не більше стількох трикутників сцени потрапляє в карту (q3map тримав 512K вершин та індексів, рендер малює "
        "не більше 65536 поверхонь за кадр): цілі об'єкти, великі першими"),
    "Lightmap sample (idTech 3)": ("Шаг лайтмапы (idTech 3)", "Крок лайтмапи (idTech 3)"),
    "Units per lightmap texel (q3map samplesize, 16 by default): less is sharper and slower": (
        "Единиц на тексель лайтмапы (samplesize q3map, по умолчанию 16): меньше — чётче и медленнее",
        "Одиниць на тексель лайтмапи (samplesize q3map, типово 16): менше — чіткіше й повільніше"),
    "Quake III Arena game": ("Игра Quake III Arena", "Гра Quake III Arena"),
    "Quake III Arena folder with baseq3/pak0.pk3. Empty: runtime/quake3/game_path.txt": (
        "Каталог Quake III Arena с baseq3/pak0.pk3. Пусто: runtime/quake3/game_path.txt",
        "Тека Quake III Arena з baseq3/pak0.pk3. Порожньо: runtime/quake3/game_path.txt"),
    "RTCW game": ("Игра RTCW", "Гра RTCW"),
    "Return to Castle Wolfenstein folder with Main/pak0.pk3 and uix86.dll. Empty: runtime/rtcw/game_path.txt": (
        "Каталог Return to Castle Wolfenstein с Main/pak0.pk3 и uix86.dll. Пусто: runtime/rtcw/game_path.txt",
        "Тека Return to Castle Wolfenstein з Main/pak0.pk3 та uix86.dll. Порожньо: runtime/rtcw/game_path.txt"),
    "Enemy Territory game": ("Игра Enemy Territory", "Гра Enemy Territory"),
    "Wolfenstein: Enemy Territory folder with etmain/pak0.pk3. Empty: runtime/et/game_path.txt": (
        "Каталог Wolfenstein: Enemy Territory с etmain/pak0.pk3. Пусто: runtime/et/game_path.txt",
        "Тека Wolfenstein: Enemy Territory з etmain/pak0.pk3. Порожньо: runtime/et/game_path.txt"),
    "no %s/%s in the game folder: %s": ("нет %s/%s в каталоге игры: %s", "немає %s/%s у теці гри: %s"),
    "Quake host": ("Хост Quake", "Хост Quake"),
    "quake_idb.exe in runtime/quake/bin made by build.bat. Empty: next to the Doom 3 host": (
        "quake_idb.exe в runtime/quake/bin из build.bat. Пусто: рядом с хостом Doom 3",
        "quake_idb.exe у runtime/quake/bin з build.bat. Порожньо: поруч із хостом Doom 3"),
    "Quake game": ("Игра Quake", "Гра Quake"),
    "Quake folder with id1/pak0.pak (the shareware version is enough: palette and graphics). Empty: runtime/quake/game_path.txt": (
        "Папка Quake с id1/pak0.pak (хватит shareware-версии: палитра и графика). Пусто: runtime/quake/game_path.txt",
        "Тека Quake з id1/pak0.pak (вистачить shareware-версії: палітра і графіка). Порожньо: runtime/quake/game_path.txt"),
    "no id1/pak0.pak in the game folder: %s": ("в папке игры нет id1/pak0.pak: %s", "у теці гри немає id1/pak0.pak: %s"),

    # настройки аддона
    "Doom 3 host": ("Хост Doom 3", "Хост Doom 3"),
    "DOOM3.exe in runtime/doom3/bin made by build.bat (next to it: the bridge gamex86.dll)": (
        "DOOM3.exe в runtime/doom3/bin из build.bat (рядом — мост gamex86.dll)",
        "DOOM3.exe у runtime/doom3/bin з build.bat (поруч — міст gamex86.dll)"),
    "Doom 3 game": ("Игра Doom 3", "Гра Doom 3"),
    "Doom 3 game folder with base/pak000.pk4 (patched to 1.3.1). Empty: runtime/doom3/game_path.txt": (
        "Папка игры Doom 3 с base/pak000.pk4 (патч 1.3.1). Пусто: runtime/doom3/game_path.txt",
        "Тека гри Doom 3 з base/pak000.pk4 (патч 1.3.1). Порожньо: runtime/doom3/game_path.txt"),
    "BFG host": ("Хост BFG", "Хост BFG"),
    "Doom3BFG.exe in runtime/doom3-bfg/bin made by build.bat. Empty: next to the Doom 3 host": (
        "Doom3BFG.exe в runtime/doom3-bfg/bin из build.bat. Пусто: рядом с хостом Doom 3",
        "Doom3BFG.exe у runtime/doom3-bfg/bin з build.bat. Порожньо: поруч із хостом Doom 3"),
    "BFG game": ("Игра BFG", "Гра BFG"),
    "Doom 3 BFG Edition folder with base/*.resources. Empty: runtime/doom3-bfg/game_path.txt": (
        "Папка Doom 3 BFG Edition с base/*.resources. Пусто: runtime/doom3-bfg/game_path.txt",
        "Тека Doom 3 BFG Edition з base/*.resources. Порожньо: runtime/doom3-bfg/game_path.txt"),
    "Host": ("Хост", "Хост"),
    "Launch": ("Запускать", "Запускати"),
    "The add-on starts and closes the host itself": ("Аддон сам запускает и закрывает хост", "Аддон сам запускає й закриває хост"),
    "Attach": ("Подключаться", "Підключатися"),
    "The host is already running (debugging, tools/fake_host.py)": (
        "Хост уже запущен (отладка, tools/fake_host.py)", "Хост уже запущено (налагодження, tools/fake_host.py)"),
    "Port": ("Порт", "Порт"),
    "Show engine window": ("Показывать окно движка", "Показувати вікно рушія"),
    "idb_show 1: keep the engine window on the desktop": (
        "idb_show 1: окно движка остаётся на рабочем столе", "idb_show 1: вікно рушія лишається на робочому столі"),
    "Readback (Doom 3)": ("Чтение кадра (Doom 3)", "Читання кадру (Doom 3)"),
    "Front buffer": ("Передний буфер", "Передній буфер"),
    "After the swap, like the engine's screenshot command": (
        "После обмена буферов, как команда screenshot движка", "Після обміну буферів, як команда screenshot рушія"),
    "Back buffer": ("Задний буфер", "Задній буфер"),
    "Before the swap through CaptureRenderToFile (if the front buffer comes back black)": (
        "До обмена, через CaptureRenderToFile (если передний буфер приходит чёрным)",
        "До обміну, через CaptureRenderToFile (якщо передній буфер приходить чорним)"),
    "Extra arguments": ("Доп. аргументы", "Дод. аргументи"),
    "Additional engine command line, e.g. +set r_multiSamples 4": (
        "Дополнительная командная строка движка, например +set r_multiSamples 4",
        "Додатковий командний рядок рушія, наприклад +set r_multiSamples 4"),
    "Doom 3 (ARB, ARB2, NV10, NV20, R200)": ("Doom 3 (ARB, ARB2, NV10, NV20, R200)", "Doom 3 (ARB, ARB2, NV10, NV20, R200)"),
    "Doom 3 BFG Edition (GLSL)": ("Doom 3 BFG Edition (GLSL)", "Doom 3 BFG Edition (GLSL)"),
    "idTech 3 (OpenGL)": ("idTech 3 (OpenGL)", "idTech 3 (OpenGL)"),
    "Quake 2 (ref_gl)": ("Quake 2 (ref_gl)", "Quake 2 (ref_gl)"),
    "Quake 2": ("Quake 2", "Quake 2"),
    "Quake 2 GPL source release (2001), OpenGL refresh ref_gl; the scene becomes a BSP38 map with coloured lightmaps": (
        "Исходники Quake 2 под GPL (2001), рендер OpenGL ref_gl; сцена становится картой BSP38 с цветными лайтмапами",
        "Сирці Quake 2 під GPL (2001), рендер OpenGL ref_gl; сцена стає картою BSP38 з кольоровими лайтмапами"),
    "Quake 2 game": ("Игра Quake 2", "Гра Quake 2"),
    "Quake 2 folder with baseq2/pak0.pak (the full game: textures of the palette). Empty: runtime/quake2/game_path.txt": (
        "Каталог Quake 2 с baseq2/pak0.pak (полная игра: палитра текстур). Пусто: runtime/quake2/game_path.txt",
        "Тека Quake 2 з baseq2/pak0.pak (повна гра: палітра текстур). Порожньо: runtime/quake2/game_path.txt"),
    "Current: %s": ("Сейчас: %s", "Зараз: %s"),

    # панель и операторы
    "Start host": ("Запустить хост", "Запустити хост"),
    "Start the engine of the selected exhibit and load the map": (
        "Запустить движок выбранного экспоната и загрузить карту",
        "Запустити рушій вибраного експоната й завантажити мапу"),
    "Stop": ("Остановить", "Зупинити"),
    "Close the engine host": ("Закрыть хост движка", "Закрити хост рушія"),
    "Restart": ("Перезапустить", "Перезапустити"),
    "Restart the engine host": ("Перезапустить хост движка", "Перезапустити хост рушія"),
    "Game colors": ("Цвета игры", "Кольори гри"),
    "View Transform Standard, Look None, exposure 0, gamma 1: the screen shows exactly the engine's pixels": (
        "Преобразование Standard, Look None, экспозиция 0, гамма 1: на экране ровно пиксели движка",
        "Перетворення Standard, Look None, експозиція 0, гама 1: на екрані рівно пікселі рушія"),
    "Camera at player start": ("Камера на старт игрока", "Камера на старт гравця"),
    "Place the scene camera at info_player_start of the loaded map, at eye height. Blender coordinates are map coordinates divided by Units per meter": (
        "Поставить камеру сцены в info_player_start загруженной карты на высоте глаз. Координаты Blender — "
        "координаты карты, делённые на «Единиц на метр»",
        "Поставити камеру сцени в info_player_start завантаженої мапи на висоті очей. Координати Blender — "
        "координати мапи, поділені на «Одиниць на метр»"),
    "Host not ready: press Start host and wait for the map to load": (
        "Хост не готов: нажми «Запустить хост» и дождись загрузки карты",
        "Хост не готовий: натисни «Запустити хост» і дочекайся завантаження мапи"),
    "Player start: %.0f %.0f %.0f, yaw %.0f": ("Старт игрока: %.0f %.0f %.0f, поворот %.0f", "Старт гравця: %.0f %.0f %.0f, поворот %.0f"),
    "Pick a map from the list sent by the host": ("Выбрать карту из списка хоста", "Вибрати мапу зі списку хоста"),
    "Pick map": ("Выбрать карту", "Вибрати мапу"),
    "(start the host to list the maps)": ("(запусти хост, чтобы получить список карт)", "(запусти хост, щоб отримати список мап)"),
    "This renderer is not available in the selected engine": (
        "Этого рендера нет в выбранном движке", "Цього рендера немає у вибраному рушії"),
    "The GPU has no extensions for this back end: the engine falls back": (
        "У видеокарты нет расширений для этого бэкенда: движок выберет другой",
        "У відеокарти немає розширень для цього бекенда: рушій обере інший"),
    "Lighting": ("Освещение", "Освітлення"),
    "Frame": ("Кадр", "Кадр"),
    "Colors differ from the game: the view transform is not Standard": (
        "Цвета отличаются от игры: преобразование вида не Standard",
        "Кольори відрізняються від гри: перетворення вигляду не Standard"),
    "Host not running": ("Хост не запущен", "Хост не запущено"),
    "add-on %s": ("аддон %s", "аддон %s"),
    "engine %s, back end %s, map %s": ("движок %s, бэкенд %s, карта %s", "рушій %s, бекенд %s, мапа %s"),

    # рендер
    "The scene has no camera": ("В сцене нет камеры", "У сцені немає камери"),
    "idTech: no map selected (Render > idTech > Map)": (
        "idTech: не выбрана карта (Рендер > idTech > Карта)", "idTech: не вибрано мапу (Рендер > idTech > Мапа)"),
    "idTech: add-on preferences not found": ("idTech: не найдены настройки аддона", "idTech: не знайдено налаштувань аддона"),
    "idTech: %s": ("idTech: %s", "idTech: %s"),
    "the host failed to start": ("хост не запустился", "хост не запустився"),
    "Orthographic camera: idTech renders perspective only": (
        "Ортографическая камера: idTech рисует только перспективу", "Ортографічна камера: idTech малює лише перспективу"),
    "idTech: scene…": ("idTech: сцена…", "idTech: сцена…"),
    "idTech: sending the scene: %s": ("idTech: отправка сцены: %s", "idTech: надсилання сцени: %s"),
    "idTech: rendering %dx%d…": ("idTech: рендер %dx%d…", "idTech: рендер %dx%d…"),
    "idTech: geometry budget of %s: %d objects simplified, %d left out": (
        "idTech: бюджет геометрии %s: упрощено объектов %d, не вошло %d",
        "idTech: бюджет геометрії %s: спрощено об'єктів %d, не ввійшло %d"),
    "idTech: the engine returned a %dx%d frame instead of %dx%d": (
        "idTech: движок вернул кадр %dx%d вместо %dx%d", "idTech: рушій повернув кадр %dx%d замість %dx%d"),
    "idTech: orthographic view is not supported": ("idTech: ортографический вид не поддерживается",
                                                    "idTech: ортографічний вигляд не підтримується"),

    # сессия и протокол
    "starting host…": ("запуск хоста…", "запуск хоста…"),
    "connecting…": ("подключение…", "підключення…"),
    "loading map %s…": ("загрузка карты %s…", "завантаження мапи %s…"),
    "map %s did not load: %s": ("карта %s не загрузилась: %s", "мапа %s не завантажилася: %s"),
    "host not ready: %s": ("хост не готов: %s", "хост не готовий: %s"),
    "no connection to the host": ("нет связи с хостом", "немає зв'язку з хостом"),
    "the host exited (code %s)": ("хост завершился (код %s)", "хост завершився (код %s)"),
    "profile %s is not supported yet": ("экспонат %s пока не поддерживается", "експонат %s поки не підтримується"),
    "renderer %s is not available in %s": ("рендера %s нет в %s", "рендера %s немає в %s"),
    "host executable not found: %s (run build.bat)": ("не найден хост: %s (запусти build.bat)", "не знайдено хост: %s (запусти build.bat)"),
    "no base folder in the game folder: %s": ("в папке игры нет base: %s", "у теці гри немає base: %s"),
    "no free port from %d": ("нет свободного порта от %d", "немає вільного порту від %d"),
    "host closed connection": ("хост закрыл соединение", "хост закрив з'єднання"),
    "timeout waiting for '%s'": ("таймаут ожидания '%s'", "тайм-аут очікування '%s'"),
    "timeout: the host did not answer %d of %d requests": (
        "таймаут: хост не ответил на %d из %d запросов", "тайм-аут: хост не відповів на %d з %d запитів"),
    "host exited with code %s": ("хост завершился с кодом %s", "хост завершився з кодом %s"),
    "can't connect to host on port %d: %s": (
        "не удалось подключиться к хосту на порту %d: %s", "не вдалося підключитися до хоста на порту %d: %s"),
}

_CONTEXTS = ("*", "Operator")


def _table():
    out = {}
    for i, lang in enumerate(LANGS):
        d = {}
        for msgid, tr_ in T.items():
            if i < len(tr_) and tr_[i]:
                for ctx in _CONTEXTS:
                    d[(ctx, msgid)] = tr_[i]
        out[lang] = d
    return out


def iface(msgid):
    return bpy.app.translations.pgettext_iface(msgid)


def tr(fmt, *args):
    """Перевести строку-шаблон и подставить значения (подстановка — после перевода)."""
    s = bpy.app.translations.pgettext_iface(fmt) if fmt else ""
    if not args:
        return s
    for f in (s, fmt):                       # перевод с ошибкой в подстановках — английский шаблон
        try:
            return f % args
        except (TypeError, ValueError):
            pass
    return " ".join([str(fmt)] + [str(a) for a in args])       # интерфейс не должен падать из-за сообщения


def err(e):
    """Текст исключения на языке интерфейса (IdbError хранит msgid и подстановки)."""
    fmt = getattr(e, "fmt", None)
    if fmt is not None:
        return tr(fmt, *getattr(e, "fargs", ()))
    return str(e)


def session_text(sess):
    """«состояние: сообщение» сессии хоста на языке интерфейса."""
    fmt, args = getattr(sess, "msg", ("", ()))
    return tr(fmt, *args) if fmt else iface(sess.state)


def register():
    try:
        bpy.app.translations.register(__package__, _table())
    except ValueError:                       # уже зарегистрировано (перезагрузка аддона)
        bpy.app.translations.unregister(__package__)
        bpy.app.translations.register(__package__, _table())


def unregister():
    try:
        bpy.app.translations.unregister(__package__)
    except (ValueError, RuntimeError):
        pass
