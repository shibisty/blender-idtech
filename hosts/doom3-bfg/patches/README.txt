Build fixes for museum/doom3-bfg (id-Software/DOOM-3-BFG @ 1caba19) on VS2022+, applied by build.ps1 with git apply.

Rule: only what the tree needs to compile and link with a modern MSVC; renderer code keeps its meaning.

0001-no-sourceannotations.patch   idlib/sys/sys_defines.h: <CodeAnalysis\SourceAnnotations.h> and the
                                  [SA_FormatString] attribute (VS2010 /analyze) do not exist in VS2017+;
                                  VERIFY_FORMAT_STRING becomes empty. Found by a syntax check of the headers.
0002-typeinfo-header.patch         neo/d3xp/gamesys/TypeInfo.h is missing from the GPL release (included by Class.cpp,
                                  SaveGame.cpp, SysCmds.cpp); declarations as in Doom 3 GPL. The functions are used
                                  only under ID_DEBUG_MEMORY / ID_DEBUG_UNINITIALIZED_MEMORY (not in Release).
0003-cxx11-literal-suffix.patch   "text"MACRO (S_COLOR_WHITE in d3xp/gamesys/SysCmds.cpp, SAVEGAMENAME, PRESSKEY,
                                  PRESSYN, __FILE__ in doomclassic) is a user-defined literal suffix since C++11
                                  (C3688): a space between the literal and the macro, the same strings. All 14 places
                                  found by a scan of the tree, not one build error at a time.
0004-modern-atl.patch              sys/win32/win_shared.cpp includes <atlbase.h> (WMI video memory query). The ATL of
                                  VS2022+ calls LCMapStringEx (WINVER >= 0x600, the tree has 0x501 -> 0x601, Windows 7)
                                  and compares with the nullptr keyword, which idlib redefines as idNullPtr()
                                  (sys_types.h): #undef around the ATL/COM headers of that one file.
0005-vertex-cache-budget.patch     renderer/VertexCache.h: per-frame vertex/index cache 31 MB -> 192/128 MB, static 31 -> 64 MB,
                                  handle offset 25 -> 28 bits (frame counter 15 -> 12 bits). A release-size cache cannot
                                  hold a Blender scene (Bistro: 2.8 M triangles); AllocVertex then calls idLib::Error
                                  inside a front-end job and the process dies with heap corruption (0xC0000374, 02.12).
                                  Memory budgets only, as RBDOOM-3-BFG did; drawing code unchanged.
