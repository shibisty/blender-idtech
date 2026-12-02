// DxErr.h is part of the DirectX SDK (June 2010) and not of the Windows SDK. win_snd.cpp only uses DXTRACE_ERR,
// defined here as in the SDK header for release builds (no DEBUG/_DEBUG): it returns the HRESULT and traces nothing.
#pragma once
#ifndef DXTRACE_ERR
#define DXTRACE_MSG(str)              (0L)
#define DXTRACE_ERR(str,hr)           (hr)
#define DXTRACE_ERR_MSGBOX(str,hr)    (hr)
#endif
