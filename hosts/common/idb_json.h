// Minimal flat JSON reader/writer for IDB messages.
// Reads one object with values: number, string, true/false/null, array of numbers. Nested objects are skipped.
// C++98, header-only, no allocations beyond fixed buffers.
#pragma once

#include <string.h>
#include <stdlib.h>
#include <stdio.h>

class idb_json
{
public:
	enum { MAX_KEYS = 48, MAX_NUMS = 512, MAX_TEXT = 16384 };
	enum type_t { T_NONE, T_NUM, T_STR, T_BOOL, T_NULL, T_ARR };

private:
	struct entry { const char* key; type_t type; double num; const char* str; int arr_first, arr_count; };
	entry	m_e[MAX_KEYS];
	int		m_count;
	double	m_nums[MAX_NUMS];
	int		m_num_count;
	char	m_text[MAX_TEXT];
	int		m_text_len;

	const char* store(const char* s, int n)
	{
		if (m_text_len + n + 1 > MAX_TEXT) return "";
		char* d = m_text + m_text_len;
		memcpy(d, s, n); d[n] = 0;
		m_text_len += n + 1;
		return d;
	}
	static bool lit(const char* p, const char* w) { while (*w) { if (*p++ != *w++) return false; } return true; }
	static const char* ws(const char* p) { while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') ++p; return p; }

	// string at p (p points to '"'); writes unescaped text into m_text; returns pointer after closing quote
	const char* parse_str(const char* p, const char** out)
	{
		++p;
		char tmp[2048]; int n = 0;
		while (*p && *p != '"')
		{
			char c = *p++;
			if (c == '\\' && *p)
			{
				char e = *p++;
				switch (e)
				{
				case 'n': c = '\n'; break;
				case 't': c = '\t'; break;
				case 'r': c = '\r'; break;
				case 'u':	// \uXXXX: keep ASCII, replace others with '?'
					{
						unsigned v = 0; for (int i = 0; i < 4 && *p; ++i, ++p) { char h = *p; v = v * 16 + (unsigned)((h >= '0' && h <= '9') ? h - '0' : (h | 32) - 'a' + 10); }
						c = (v < 128) ? (char)v : '?';
					}
					break;
				default: c = e; break;
				}
			}
			if (n < (int)sizeof(tmp) - 1) tmp[n++] = c;
		}
		if (*p == '"') ++p;
		*out = store(tmp, n);
		return p;
	}
	const char* skip_value(const char* p)
	{
		p = ws(p);
		if (*p == '"') { const char* s; return parse_str(p, &s); }
		if (*p == '{' || *p == '[')
		{
			int depth = 0;
			do {
				if (*p == '"') { const char* s; p = parse_str(p, &s); continue; }
				if (*p == '{' || *p == '[') ++depth;
				else if (*p == '}' || *p == ']') --depth;
				++p;
			} while (*p && depth > 0);
			return p;
		}
		while (*p && *p != ',' && *p != '}' && *p != ']') ++p;
		return p;
	}

public:
	idb_json() { clear(); }
	void clear() { m_count = 0; m_num_count = 0; m_text_len = 0; }

	bool parse(const char* p)
	{
		clear();
		p = ws(p);
		if (*p != '{') return false;
		++p;
		for (;;)
		{
			p = ws(p);
			if (*p == '}') return true;
			if (*p != '"') return false;
			const char* key; p = parse_str(p, &key);
			p = ws(p); if (*p != ':') return false; ++p; p = ws(p);
			entry e; e.key = key; e.type = T_NONE; e.num = 0; e.str = ""; e.arr_first = 0; e.arr_count = 0;
			if (*p == '"') { p = parse_str(p, &e.str); e.type = T_STR; }
			else if (*p == '[')
			{
				++p; e.type = T_ARR; e.arr_first = m_num_count;
				for (;;)
				{
					p = ws(p);
					if (*p == ']') { ++p; break; }
					if (*p == ',') { ++p; continue; }
					if (*p == '-' || *p == '+' || *p == '.' || (*p >= '0' && *p <= '9'))
					{
						char* end; double v = strtod(p, &end); p = end;
						if (m_num_count < MAX_NUMS) { m_nums[m_num_count++] = v; e.arr_count++; }
					}
					else p = skip_value(p);
					if (!*p) return false;
				}
			}
			else if (*p == '{') { p = skip_value(p); }
			else if (lit(p, "true")) { e.type = T_BOOL; e.num = 1; p += 4; }
			else if (lit(p, "false")) { e.type = T_BOOL; e.num = 0; p += 5; }
			else if (lit(p, "null")) { e.type = T_NULL; p += 4; }
			else { char* end; e.num = strtod(p, &end); if (end == p) return false; p = end; e.type = T_NUM; }
			if (e.type != T_NONE && m_count < MAX_KEYS) m_e[m_count++] = e;
			p = ws(p);
			if (*p == ',') { ++p; continue; }
			if (*p == '}') return true;
			return false;
		}
	}

	const entry* find(const char* key) const
	{
		for (int i = 0; i < m_count; ++i) if (!strcmp(m_e[i].key, key)) return &m_e[i];
		return 0;
	}
	bool		has(const char* key) const						{ return find(key) != 0; }
	double		num(const char* key, double def = 0) const		{ const entry* e = find(key); return (e && (e->type == T_NUM || e->type == T_BOOL)) ? e->num : def; }
	const char*	str(const char* key, const char* def = "") const	{ const entry* e = find(key); return (e && e->type == T_STR) ? e->str : def; }
	int			arr(const char* key, float* out, int max) const
	{
		const entry* e = find(key); if (!e || e->type != T_ARR) return 0;
		int n = e->arr_count < max ? e->arr_count : max;
		for (int i = 0; i < n; ++i) out[i] = (float)m_nums[e->arr_first + i];
		return n;
	}
};

// Builds one JSON line: {"k":v,...}\n
class idb_json_writer
{
	char	m_buf[262144];
	int		m_len;
	bool	m_first;
	void raw(const char* s) { int n = (int)strlen(s); if (m_len + n < (int)sizeof(m_buf) - 2) { memcpy(m_buf + m_len, s, n); m_len += n; m_buf[m_len] = 0; } }
	void key(const char* k) { raw(m_first ? "\"" : ",\""); m_first = false; raw(k); raw("\":"); }
public:
	idb_json_writer() { m_len = 0; m_buf[0] = 0; m_first = true; m_arr_first = true; m_closed = false; raw("{"); }
	idb_json_writer& n(const char* k, double v)	{ char t[64]; sprintf(t, "%.9g", v); key(k); raw(t); return *this; }
	idb_json_writer& i(const char* k, int v)		{ char t[32]; sprintf(t, "%d", v); key(k); raw(t); return *this; }
	idb_json_writer& b(const char* k, bool v)		{ key(k); raw(v ? "true" : "false"); return *this; }
	idb_json_writer& s(const char* k, const char* v)
	{
		key(k); raw("\"");
		for (const char* p = v; p && *p; ++p)
		{
			char c[8];
			if (*p == '"' || *p == '\\') { c[0] = '\\'; c[1] = *p; c[2] = 0; }
			else if ((unsigned char)*p < 32) { sprintf(c, "\\u%04x", (unsigned)(unsigned char)*p); }
			else { c[0] = *p; c[1] = 0; }
			raw(c);
		}
		raw("\"");
		return *this;
	}
	idb_json_writer& nums(const char* k, const float* v, int n)
	{
		key(k); raw("[");
		for (int i = 0; i < n; ++i) { char t[64]; sprintf(t, i ? ",%.6g" : "%.6g", (double)v[i]); raw(t); }
		raw("]");
		return *this;
	}
	// array of strings: begin_arr / item / end_arr
	idb_json_writer& begin_arr(const char* k)	{ key(k); raw("["); m_arr_first = true; return *this; }
	idb_json_writer& item(const char* v)		{ if (!m_arr_first) raw(","); m_arr_first = false; bool f = m_first; m_first = true; raw("\""); for (const char* p = v; *p; ++p) { char c[3] = { *p, 0, 0 }; if (*p == '"' || *p == '\\') { c[0] = '\\'; c[1] = *p; } raw(c); } raw("\""); m_first = f; return *this; }
	idb_json_writer& end_arr()					{ raw("]"); return *this; }
	const char* line() { if (!m_closed) { raw("}\n"); m_closed = true; } return m_buf; }
private:
	bool m_arr_first;
	bool m_closed;
};
