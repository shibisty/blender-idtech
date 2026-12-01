// IDB TCP server: one client at a time, background receive thread, messages queued for the engine thread.
// Win32 + winsock2, C++98. Used by all idTech hosts.
#pragma once

#include <winsock2.h>
#include <windows.h>
#include <string.h>
#include <stdlib.h>
#pragma comment(lib, "ws2_32.lib")

class idb_server
{
public:
	struct message
	{
		char*			json;		// zero-terminated line without '\n'
		unsigned char*	data;		// payload ("bytes":N), or 0
		unsigned int	data_size;
		message*		next;
	};

private:
	SOCKET				m_listen;
	SOCKET				m_client;
	HANDLE				m_thread;
	CRITICAL_SECTION	m_cs_in;
	CRITICAL_SECTION	m_cs_out;
	message*			m_head;
	message*			m_tail;
	volatile LONG		m_stop;
	volatile LONG		m_connected;
	unsigned short		m_port;

	static unsigned int parse_bytes(const char* json)
	{
		const char* p = strstr(json, "\"bytes\"");
		if (!p) return 0;
		p = strchr(p, ':'); if (!p) return 0;
		return (unsigned int)strtoul(p + 1, 0, 10);
	}
	bool recv_all(char* dst, unsigned int n)
	{
		while (n)
		{
			int r = recv(m_client, dst, (int)(n > 65536 ? 65536 : n), 0);
			if (r <= 0) return false;
			dst += r; n -= (unsigned int)r;
		}
		return true;
	}
	void push(message* m)
	{
		EnterCriticalSection(&m_cs_in);
		m->next = 0;
		if (m_tail) m_tail->next = m; else m_head = m;
		m_tail = m;
		LeaveCriticalSection(&m_cs_in);
	}
	void serve_client()
	{
		// line buffer grows as needed
		unsigned int cap = 4096, len = 0;
		char* line = (char*)malloc(cap);
		for (;;)
		{
			char c;
			int r = recv(m_client, &c, 1, 0);
			if (r <= 0) break;
			if (c == '\r') continue;
			if (c != '\n')
			{
				if (len + 2 > cap) { cap *= 2; line = (char*)realloc(line, cap); }
				line[len++] = c;
				continue;
			}
			line[len] = 0;
			if (!len) continue;
			message* m = (message*)malloc(sizeof(message));
			m->json = (char*)malloc(len + 1); memcpy(m->json, line, len + 1);
			m->data = 0; m->data_size = parse_bytes(m->json);
			len = 0;
			if (m->data_size)
			{
				m->data = (unsigned char*)malloc(m->data_size);
				if (!recv_all((char*)m->data, m->data_size)) { free_message(m); break; }
			}
			push(m);
		}
		free(line);
	}
	static DWORD WINAPI thread_proc(LPVOID self) { ((idb_server*)self)->run(); return 0; }
	void run()
	{
		while (!m_stop)
		{
			SOCKET s = accept(m_listen, 0, 0);
			if (s == INVALID_SOCKET) break;
			int one = 1; setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (const char*)&one, sizeof(one));
			EnterCriticalSection(&m_cs_out); m_client = s; LeaveCriticalSection(&m_cs_out);
			InterlockedExchange(&m_connected, 1);
			serve_client();
			InterlockedExchange(&m_connected, 0);
			EnterCriticalSection(&m_cs_out); closesocket(m_client); m_client = INVALID_SOCKET; LeaveCriticalSection(&m_cs_out);
		}
	}

public:
	idb_server() : m_listen(INVALID_SOCKET), m_client(INVALID_SOCKET), m_thread(0), m_head(0), m_tail(0), m_stop(0), m_connected(0), m_port(0)
	{
		InitializeCriticalSection(&m_cs_in);
		InitializeCriticalSection(&m_cs_out);
	}
	~idb_server()
	{
		stop();
		message* m; while ((m = pop()) != 0) free_message(m);
		DeleteCriticalSection(&m_cs_in);
		DeleteCriticalSection(&m_cs_out);
	}

	bool start(unsigned short port)
	{
		WSADATA wsa; if (WSAStartup(MAKEWORD(2, 2), &wsa)) return false;
		m_listen = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
		if (m_listen == INVALID_SOCKET) return false;
		sockaddr_in a; memset(&a, 0, sizeof(a));
		a.sin_family = AF_INET; a.sin_port = htons(port); a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
		if (bind(m_listen, (sockaddr*)&a, sizeof(a)) || listen(m_listen, 1)) { closesocket(m_listen); m_listen = INVALID_SOCKET; return false; }
		m_port = port;
		m_thread = CreateThread(0, 0, thread_proc, this, 0, 0);
		return m_thread != 0;
	}
	void stop()
	{
		InterlockedExchange(&m_stop, 1);
		if (m_listen != INVALID_SOCKET) { closesocket(m_listen); m_listen = INVALID_SOCKET; }
		EnterCriticalSection(&m_cs_out);
		if (m_client != INVALID_SOCKET) shutdown(m_client, SD_BOTH);
		LeaveCriticalSection(&m_cs_out);
		if (m_thread) { WaitForSingleObject(m_thread, 2000); CloseHandle(m_thread); m_thread = 0; }
		WSACleanup();
	}
	unsigned short	port() const		{ return m_port; }
	bool			connected() const	{ return m_connected != 0; }

	// engine thread: take next message (caller frees with free_message)
	message* pop()
	{
		EnterCriticalSection(&m_cs_in);
		message* m = m_head;
		if (m) { m_head = m->next; if (!m_head) m_tail = 0; }
		LeaveCriticalSection(&m_cs_in);
		return m;
	}
	static void free_message(message* m) { if (!m) return; free(m->json); if (m->data) free(m->data); free(m); }

	// any thread: send one line (must end with '\n')
	void send_line(const char* line)
	{
		EnterCriticalSection(&m_cs_out);
		if (m_client != INVALID_SOCKET)
		{
			int n = (int)strlen(line), off = 0;
			while (off < n) { int r = ::send(m_client, line + off, n - off, 0); if (r <= 0) break; off += r; }
		}
		LeaveCriticalSection(&m_cs_out);
	}
};
