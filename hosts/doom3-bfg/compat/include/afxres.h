// afxres.h without MFC: sys\win32\rc\doom.rc includes it but needs only the Win32 definitions of winres.h.
// Added to the resource compiler include path by compat\idb.override.props (MFC is not needed for BFG).
#pragma once
#include <winres.h>
#ifndef IDC_STATIC
#define IDC_STATIC (-1)
#endif
