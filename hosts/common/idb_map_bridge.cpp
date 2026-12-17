// IDB bridge for the exhibits whose scene is a map (Quake 2, Quake III Arena, RTCW, Enemy Territory), server side:
// protocol (doc/protocol.md) over hosts/common, engine calls through idb_map.h. The add-on writes
// <gamedir>/maps/idb_scene.bsp (with its lightmaps, textures and shaders) and sends "stage"; the bridge loads it as
// the renderer's world (idbm_load_world: no server, no game code) and draws views of it with the game's renderer.
//
// Commands: hello, status, stage {map, clear}, camera {origin, axis, fov_x}, frame {w, h, settle, linear},
// env {time}, cvar {name, value}, console {line}, quit. Scene items of idTech 4 (object.*, light.*, material.*,
// ambient) are accepted and ignored: in these games they are baked into the map.

#include "idb_server.h"
#include "idb_json.h"
#include "idb_frame_shm.h"
#include "idb_map.h"

#include <math.h>

static unsigned int idb_ms()
{
	return GetTickCount();
}

static float idb_srgb_to_linear(float c)
{
	return c <= 0.04045f ? c / 12.92f : (float)pow((c + 0.055f) / 1.055f, 2.4f);
}

class idbMapBridge
{
public:
	idbMapBridge() : m_started(false), m_frames(0), m_timeMs(-1), m_t0(idb_ms()), m_rgba(0), m_rgbaSize(0), m_pending(-1)
	{
		m_origin[0] = m_origin[1] = 0; m_origin[2] = 64;
		for (int i = 0; i < 9; i++) m_axis[i] = (i % 4 == 0) ? 1.0f : 0.0f;
		m_fovX = 90;
		m_clear[0] = m_clear[1] = m_clear[2] = 0;
	}
	~idbMapBridge() { m_srv.stop(); free(m_rgba); }

	void Pump()
	{
		if (!m_started) Start();
		idbm_hide_window();
		if (m_pending >= 0)
		{
			// the last command did not return: an ERR_DROP of the engine jumped back to its frame loop
			char t[1100];
			const char* e = idbm_last_error();
			_snprintf(t, sizeof(t) - 1, "engine error: %s", e[0] ? e : "(no message)"); t[sizeof(t) - 1] = 0;
			int id = m_pending;
			m_pending = -1;
			ReplyError(id, t);
		}
		idb_server::message* m;
		while ((m = m_srv.pop()) != 0)
		{
			Dispatch(m);
			idb_server::free_message(m);
		}
	}
	void Fatal(const char* text)
	{
		idb_json_writer w;
		w.s("event", "fatal").s("error", text);
		Reply(w);
		Sleep(200);			// let the line leave before the process exits
		m_srv.stop();
	}
	void Stop() { m_srv.stop(); }
	int Port() const { int p = atoi(idbm_cvar_get("idb_port")); return (p > 0 && p < 65536) ? p : 47101; }

private:
	idb_server		m_srv;
	idb_frame_shm	m_shm;
	bool			m_started;
	unsigned int	m_frames;
	int				m_timeMs;
	unsigned int	m_t0;
	float			m_origin[3];
	float			m_axis[9];
	float			m_fovX;
	float			m_clear[3];
	unsigned char*	m_rgba;
	int				m_rgbaSize;
	int				m_pending;		// id of a command in the engine (load, render) until it returns

	void Start()
	{
		m_started = true;
		int port = Port();
		char t[160];
		sprintf(t, "idb_%s", idbm_engine_name());
		m_shm.set_prefix(t);
		if (m_srv.start((unsigned short)port)) sprintf(t, "[idb] bridge listening on 127.0.0.1:%d\n", port);
		else sprintf(t, "[idb] could not listen on port %d\n", port);
		idbm_print(t);
	}

	void Reply(idb_json_writer& w) { m_srv.send_line(w.line()); }
	void ReplyOk(int id)
	{
		if (id < 0) return;
		idb_json_writer w;
		w.i("id", id).b("ok", true);
		Reply(w);
	}
	void ReplyError(int id, const char* text)
	{
		char t[1200];
		_snprintf(t, sizeof(t) - 1, "[idb] %s\n", text); t[sizeof(t) - 1] = 0;
		idbm_print(t);
		if (id < 0) return;
		idb_json_writer w;
		w.i("id", id).b("ok", false).s("error", text);
		Reply(w);
	}

	void Dispatch(idb_server::message* m)
	{
		idb_json j;
		if (!j.parse(m->json)) { ReplyError(-1, "bad json"); return; }
		const char* cmd = j.str("cmd");
		int id = j.has("id") ? (int)j.num("id") : -1;

		if (!strcmp(cmd, "hello")) CmdHello(id);
		else if (!strcmp(cmd, "status")) CmdStatus(id);
		else if (!strcmp(cmd, "stage")) CmdStage(id, j);
		else if (!strcmp(cmd, "camera")) { CmdCamera(j); ReplyOk(id); }
		else if (!strcmp(cmd, "frame")) CmdFrame(id, j);
		else if (!strcmp(cmd, "env")) { if (j.has("time")) m_timeMs = (int)(j.num("time") * 1000.0); ReplyOk(id); }
		else if (!strcmp(cmd, "cvar")) CmdCvar(id, j);
		else if (!strcmp(cmd, "console")) { idbm_console(j.str("line")); ReplyOk(id); }
		else if (!strcmp(cmd, "quit")) { ReplyOk(id); Sleep(50); m_srv.stop(); idbm_quit(); }
		else if (!strncmp(cmd, "object.", 7) || !strncmp(cmd, "light.", 6) || !strncmp(cmd, "material.", 9) ||
				 !strcmp(cmd, "ambient") || !strcmp(cmd, "clear")) ReplyOk(id);
		else
		{
			char t[128];
			_snprintf(t, sizeof(t) - 1, "unknown command %s", cmd); t[sizeof(t) - 1] = 0;
			ReplyError(id, t);
		}
	}

	void CmdHello(int id)
	{
		int ww = 0, wh = 0;
		idbm_window_size(&ww, &wh);
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("engine", idbm_engine_name()).i("proto", IDB_PROTO_VERSION)
		 .s("renderer", idbm_renderer_name()).s("map", idbm_map_name()).s("gamedir", idbm_gamedir())
		 .s("gl_vendor", idbm_gl_string(0)).s("gl_renderer", idbm_gl_string(1)).s("gl_version", idbm_gl_string(2))
		 .i("max_w", ww).i("max_h", wh).i("bsp", idbm_bsp_version()).i("bits", (int)sizeof(void*) * 8);
		w.begin_arr("renderers").item(idbm_renderer_name()).end_arr();
		w.begin_arr("maps").end_arr();
		Reply(w);
	}

	void CmdStatus(int id)
	{
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("map", idbm_map_name()).b("map_ready", idbm_map_ready() != 0)
		 .i("frames", (int)m_frames).b("connected", m_srv.connected());
		Reply(w);
	}

	void CmdStage(int id, const idb_json& j)
	{
		const char* map = j.str("map");
		if (!map[0]) map = "idb_scene";
		for (const char* p = map; *p; ++p)
		{
			if (*p == ';' || *p == '"' || *p == '\n' || *p == ' ' || *p == '/' || *p == '\\' || *p == ':')
			{
				ReplyError(id, "stage: bad map name");
				return;
			}
		}
		float c[3];
		if (j.arr("clear", c, 3) == 3) { m_clear[0] = c[0]; m_clear[1] = c[1]; m_clear[2] = c[2]; }
		unsigned int t0 = idb_ms();
		m_pending = id < 0 ? 0x7fffffff : id;
		const char* err = idbm_load_world(map);
		m_pending = -1;
		if (err) { ReplyError(id, err); return; }
		char t[160];
		_snprintf(t, sizeof(t) - 1, "[idb] map %s loaded in %u ms\n", map, idb_ms() - t0); t[sizeof(t) - 1] = 0;
		idbm_print(t);
		ReplyOk(id);
	}

	// origin; axis: 9 numbers, rows forward, left, up (idTech 4 view axis — the same as refdef_t.viewaxis)
	void CmdCamera(const idb_json& j)
	{
		float f[9];
		if (j.arr("origin", f, 3) == 3) { m_origin[0] = f[0]; m_origin[1] = f[1]; m_origin[2] = f[2]; }
		if (j.arr("axis", f, 9) == 9) memcpy(m_axis, f, sizeof(m_axis));
		m_fovX = (float)j.num("fov_x", m_fovX);
	}

	void CmdCvar(int id, const idb_json& j)
	{
		const char* name = j.str("name");
		if (!name[0]) { ReplyError(id, "cvar: no name"); return; }
		if (j.has("value")) idbm_cvar_set(name, j.str("value"));
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("name", name).s("value", idbm_cvar_get(name)).s("renderer", idbm_renderer_name());
		Reply(w);
	}

	void CmdFrame(int id, const idb_json& j)
	{
		int w = (int)j.num("w", 640), h = (int)j.num("h", 360);
		if (w < 16) w = 16; if (w > 8192) w = 8192;
		if (h < 16) h = 16; if (h > 8192) h = 8192;
		int settle = (int)j.num("settle", 1);
		if (settle < 1) settle = 1; if (settle > 600) settle = 600;
		bool linear = j.num("linear", 0) != 0;
		if (!idbm_map_ready()) { ReplyError(id, "no map is loaded (stage first)"); return; }

		int ww = 0, wh = 0;
		idbm_window_size(&ww, &wh);
		if ((w > ww || h > wh) && idbm_set_window_size(w > ww ? w : ww, h > wh ? h : wh))
			idbm_window_size(&ww, &wh);
		// still larger than the window: the same aspect at the window's size (the add-on scales it up)
		if (w > ww) { h = h * ww / w; w = ww; }
		if (h > wh) { w = w * wh / h; h = wh; }
		if (w < 16) w = 16;
		if (h < 16) h = 16;

		int need = w * h * 4;
		if (m_rgbaSize < need)
		{
			free(m_rgba);
			m_rgba = (unsigned char*)malloc(need);
			m_rgbaSize = m_rgba ? need : 0;
			if (!m_rgba) { ReplyError(id, "out of memory"); return; }
		}
		int time = m_timeMs >= 0 ? m_timeMs : (int)(idb_ms() - m_t0);
		unsigned int t0 = idb_ms();
		m_pending = id < 0 ? 0x7fffffff : id;
		for (int i = 0; i < settle; i++)
		{
			if (!idbm_render(w, h, m_origin, m_axis, m_fovX, m_clear, time, m_rgba))
			{
				m_pending = -1;
				ReplyError(id, "render failed");
				return;
			}
		}
		m_pending = -1;
		float ms = (float)(idb_ms() - t0) / settle;
		m_frames++;

		float table[256];
		for (int i = 0; i < 256; i++) table[i] = linear ? idb_srgb_to_linear(i / 255.0f) : i / 255.0f;
		float* dst = m_shm.begin((unsigned int)w, (unsigned int)h);
		if (!dst) { ReplyError(id, "shared memory"); return; }
		const unsigned char* src = m_rgba;
		for (int i = 0, n = w * h; i < n; i++, src += 4, dst += 4)		// rows bottom-up, as glReadPixels returns them
		{
			dst[0] = table[src[0]];
			dst[1] = table[src[1]];
			dst[2] = table[src[2]];
			dst[3] = 1.0f;
		}
		unsigned int buf = m_shm.end(ms);
		idb_json_writer wr;
		wr.i("id", id).b("ok", true).s("shm", m_shm.name()).i("buf", (int)buf).i("w", w).i("h", h)
		  .i("seq", (int)m_shm.seq()).n("ms", ms).i("frame", (int)m_frames);
		Reply(wr);
	}
};

static idbMapBridge* g_idb = 0;

extern "C" void idbm_bridge_pump(void)
{
	if (!g_idb) g_idb = new idbMapBridge;
	g_idb->Pump();
}

extern "C" void idbm_bridge_fatal(const char* text)
{
	if (g_idb) g_idb->Fatal(text);
}

extern "C" void idbm_bridge_shutdown(void)
{
	if (g_idb) g_idb->Stop();
}

extern "C" int idbm_bridge_port(void)
{
	return g_idb ? g_idb->Port() : 47101;
}
