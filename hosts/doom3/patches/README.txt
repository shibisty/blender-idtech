Build fixes for museum/doom3 (id-Software/DOOM-3 @ a9c49da) on VS2022+, applied by build.ps1 with git apply.

Rule: only what the tree needs to compile and link with a modern MSVC; renderer code keeps its meaning.
Settings that need no source change go to compat/idb.override.props instead (DxErr.h, DxErr.lib,
legacy_stdio_definitions.lib, /SAFESEH:NO, warnings not as errors).

None yet: the first build on the user's machine decides (send build\Win32\Release\build_engine.log).
