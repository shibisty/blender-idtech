Build fixes for museum/doom3-bfg (id-Software/DOOM-3-BFG @ 1caba19) on VS2022+, applied by build.ps1 with git apply.

Rule: only what the tree needs to compile and link with a modern MSVC; renderer code keeps its meaning.

0001-no-sourceannotations.patch   idlib/sys/sys_defines.h: <CodeAnalysis\SourceAnnotations.h> and the
                                  [SA_FormatString] attribute (VS2010 /analyze) do not exist in VS2017+;
                                  VERIFY_FORMAT_STRING becomes empty. Found by a syntax check of the headers.
