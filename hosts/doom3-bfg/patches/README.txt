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
0005-vertex-cache-size.patch       renderer/VertexCache.h: buffer sizes for offline rendering, not a console frame.
                                  Static vertices 31 -> 256 MB, static indexes 31 -> 64 MB, per-frame vertices
                                  31 -> 64 MB, per-frame indexes 31 -> 192 MB; handle offset 25 -> 28 bits (frame
                                  counter 15 -> 12 bits) to address them. At release sizes a Blender scene (Bistro:
                                  3 M vertices) overflows them: idLib::Error in a front-end job, heap corruption
                                  (0xC0000374). Sizes only, as RBDOOM-3-BFG; drawing code unchanged. The bridge still
                                  reports the use (status) and refuses a frame that would overflow.
