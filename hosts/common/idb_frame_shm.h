// IDB frame shared memory (writer side). Double buffer, see doc/protocol.md.
#pragma once

#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "idb_proto.h"

class idb_frame_shm
{
	HANDLE				m_map;
	idb_frame_header*	m_hdr;
	unsigned int		m_capacity;
	unsigned int		m_gen;
	unsigned int		m_seq;
	char				m_name[96];
	char				m_prefix[64];

	void close()
	{
		if (m_hdr) { UnmapViewOfFile(m_hdr); m_hdr = 0; }
		if (m_map) { CloseHandle(m_map); m_map = 0; }
		m_capacity = 0;
	}
	bool open(unsigned int capacity)
	{
		close();
		sprintf(m_name, "Local\\%s_%u", m_prefix, m_gen++);
		unsigned long long total = sizeof(idb_frame_header) + 2ull * capacity;
		m_map = CreateFileMappingA(INVALID_HANDLE_VALUE, 0, PAGE_READWRITE, (DWORD)(total >> 32), (DWORD)(total & 0xffffffffu), m_name);
		if (!m_map) return false;
		m_hdr = (idb_frame_header*)MapViewOfFile(m_map, FILE_MAP_ALL_ACCESS, 0, 0, 0);
		if (!m_hdr) { close(); return false; }
		memset(m_hdr, 0, sizeof(*m_hdr));
		m_hdr->magic = IDB_FRAME_MAGIC;
		m_hdr->version = IDB_PROTO_VERSION;
		m_hdr->header_size = sizeof(idb_frame_header);
		m_hdr->capacity = capacity;
		m_hdr->format = IDB_FRAME_FORMAT_RGBA32F;
		m_capacity = capacity;
		return true;
	}

public:
	idb_frame_shm() : m_map(0), m_hdr(0), m_capacity(0), m_gen(0), m_seq(0) { m_name[0] = 0; strcpy(m_prefix, "idb"); }
	~idb_frame_shm() { close(); }

	void set_prefix(const char* p) { strncpy(m_prefix, p, sizeof(m_prefix) - 1); m_prefix[sizeof(m_prefix) - 1] = 0; }

	// returns pointer to back buffer of w*h*4 floats, or 0
	float* begin(unsigned int w, unsigned int h)
	{
		unsigned int need = w * h * 16;
		if (need > m_capacity)
		{
			unsigned int cap = need + need / 4;	// headroom for small resizes
			if (!open(cap)) return 0;
		}
		unsigned int back = 1 - m_hdr->front;
		m_hdr->w[back] = w; m_hdr->h[back] = h;
		return (float*)((char*)m_hdr + m_hdr->header_size + back * m_capacity);
	}
	// publish back buffer; returns its index
	unsigned int end(float ms)
	{
		unsigned int back = 1 - m_hdr->front;
		m_hdr->seq[back] = ++m_seq;
		m_hdr->ms[back] = ms;
		InterlockedExchange((volatile LONG*)&m_hdr->front, (LONG)back);
		return back;
	}
	const char*		name() const	{ return m_name; }
	unsigned int	seq() const		{ return m_seq; }
};
