Build fixes for museum/doom3 (id-Software/DOOM-3 @ a9c49da) on VS2022+, applied by build.ps1 with git apply.

Rule: only what the tree needs to compile and link with a modern MSVC; renderer code keeps its meaning.
Settings that need no source change go to compat/idb.override.props instead (DxErr.h, DxErr.lib,
legacy_stdio_definitions.lib, /SAFESEH:NO, warnings not as errors).

0001-cxx11-literal-suffix.patch   "text"MACRO (S_COLOR_RED in idlib/math/Simd.cpp, S_COLOR_WHITE in game and d3xp
                                  SysCmds.cpp, TYPE_INFO_GEN_VERSION / SOURCE_CODE_BASE_FOLDER in TypeInfo) is a
                                  user-defined literal suffix since C++11 (C3688): a space between the literal and
                                  the macro, the same strings. All 10 places found by a scan of the tree.
0002-ucrt-fileno.patch            framework/FileSystem.cpp reads FILE::_file directly; FILE is opaque in the UCRT
                                  (VS2015+): _fileno( fp ), the same descriptor.
