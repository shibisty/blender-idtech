// IDB protocol: shared constants and shared-memory frame layout (see doc/protocol.md).
// C++98, no dependencies: compiles in every idTech host (Doom 3 GPL, Doom 3 BFG) with VS2022+.
#pragma once

#define IDB_PROTO_VERSION		0
#define IDB_FRAME_MAGIC			0x46424449u		// 'IDBF'
#define IDB_FRAME_FORMAT_RGBA32F	1u

#pragma pack(push, 4)
struct idb_frame_header
{
	unsigned int	magic;
	unsigned int	version;
	unsigned int	header_size;
	unsigned int	capacity;		// bytes per buffer
	unsigned int	front;			// 0|1
	unsigned int	seq[2];
	unsigned int	w[2];
	unsigned int	h[2];
	unsigned int	format;
	float			ms[2];
	unsigned int	reserved[2];
};
#pragma pack(pop)

typedef char idb_static_assert_header_size[(sizeof(idb_frame_header) == 64) ? 1 : -1];
