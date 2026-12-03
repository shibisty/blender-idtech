// IDB bridge for the Quake exhibit, server side: protocol (doc/protocol.md) over hosts/common, engine calls through
// idb_quake.h. The scene comes as a map: the add-on writes <gamedir>/maps/idb_scene.bsp (BSP29 with its lightmaps)
// and sends "stage"; the bridge loads it with the engine's own "map" command and draws views of it with the software
// renderer (idbq_render).
//
// Commands: hello, status, stage {map}, camera {origin, axis, fov_x}, frame {w, h, settle, gamma, linear},
// cvar {name, value}, console {line}, quit. Scene items of idTech 4 (object.*, light.*, material.*, env, ambient) are
// accepted and ignored: in Quake they are baked into the map.

#include "../common/idb_server.h"
#include "../common/idb_json.h"
#include "../common/idb_frame_shm.h"
#include "idb_quake.h"

#include <math.h>

static unsigned int idb_ms()
{
	return GetTickCount();
}

static float idb_srgb_to_linear(float c)
{
	return c <= 0.04045f ? c / 12.92f : (float)pow((c + 0.055f) / 1.055f, 2.4f);
}

class idbQuakeBridge
{
public:
	idbQuakeBridge() : m_started(false), m_frames(0), m_stageId(-1), m_stageT0(0), m_rgb(0), m_rgbSize(0)
	{
		m_origin[0] = m_origin[1] = 0; m_origin[2] = 64;
		m_angles[0] = m_angles[1] = m_angles[2] = 0;
		m_fovX = 90;
		m_map[0] = 0;
	}
	~idbQuakeBridge() { m_srv.stop(); free(m_rgb); }

	void Pump()
	{
		if (!m_started) Start();
		PollStage();
		idb_server::message* m;
		while ((m = m_srv.pop()) != 0)
		{
			Dispatch(m);
			idb_server::free_message(m);
		}
	}
	void Fatal(const char* text)
	{
		if (m_stageId >= 0) { ReplyError(m_stageId, text); m_stageId = -1; }
		idb_json_writer w;
		w.s("event", "fatal").s("error", text);
		Reply(w);
		Sleep(200);			// let the line leave before the process exits
		m_srv.stop();
	}
	void Stop() { m_srv.stop(); }

private:
	idb_server		m_srv;
	idb_frame_shm	m_shm;
	bool			m_started;
	unsigned int	m_frames;
	char			m_map[64];
	int				m_stageId;
	unsigned int	m_stageT0;
	float			m_origin[3];
	float			m_angles[3];
	float			m_fovX;
	unsigned char*	m_rgb;
	int				m_rgbSize;

	void Start()
	{
		m_started = true;
		int port = atoi(idbq_cvar_get("idb_port"));
		if (port <= 0 || port > 65535) port = 47101;
		m_shm.set_prefix("idb_quake");
		char t[160];
		if (m_srv.start((unsigned short)port)) sprintf(t, "[idb] bridge listening on 127.0.0.1:%d\n", port);
		else sprintf(t, "[idb] could not listen on port %d\n", port);
		idbq_print(t);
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
		idbq_print(t);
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
		else if (!strcmp(cmd, "cvar")) CmdCvar(id, j);
		else if (!strcmp(cmd, "console")) { idbq_console(j.str("line")); ReplyOk(id); }
		else if (!strcmp(cmd, "quit")) { ReplyOk(id); Sleep(50); m_srv.stop(); idbq_quit(); }
		else if (!strncmp(cmd, "object.", 7) || !strncmp(cmd, "light.", 6) || !strncmp(cmd, "material.", 9) ||
				 !strcmp(cmd, "env") || !strcmp(cmd, "ambient") || !strcmp(cmd, "clear")) ReplyOk(id);
		else
		{
			char t[128];
			_snprintf(t, sizeof(t) - 1, "unknown command %s", cmd); t[sizeof(t) - 1] = 0;
			ReplyError(id, t);
		}
	}

	void CmdHello(int id)
	{
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("engine", idbq_engine_name()).i("proto", IDB_PROTO_VERSION)
		 .s("renderer", "software").s("map", idbq_map_name()).s("gamedir", idbq_gamedir())
		 .s("gl_vendor", "").s("gl_renderer", "WinQuake software renderer").s("gl_version", "")
		 .i("max_w", idbq_max_width()).i("max_h", idbq_max_height())
		 .i("max_leafs", idbq_max_leafs());
		w.begin_arr("renderers").item("software").end_arr();
		w.begin_arr("maps").end_arr();
		Reply(w);
	}

	void CmdStatus(int id)
	{
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("map", idbq_map_name()).b("map_ready", idbq_map_ready() != 0)
		 .i("frames", (int)m_frames).b("connected", m_srv.connected());
		Reply(w);
	}

	// "map" runs on the engine's command buffer right after this pump; the reply goes when the client has entered
	// the level (signon) or the load has failed (Host_Error leaves no server: the reason is in qconsole.log)
	void CmdStage(int id, const idb_json& j)
	{
		const char* map = j.str("map");
		if (!map[0]) map = "idb_scene";
		for (const char* p = map; *p; ++p)
		{
			if (*p == ';' || *p == '"' || *p == '\n' || *p == ' ')
			{
				ReplyError(id, "stage: bad map name");
				return;
			}
		}
		if (m_stageId >= 0) ReplyError(m_stageId, "stage: superseded by another stage");
		strncpy(m_map, map, sizeof(m_map) - 1); m_map[sizeof(m_map) - 1] = 0;
		char line[128];
		sprintf(line, "map %s", m_map);
		idbq_console(line);
		m_stageId = id < 0 ? -2 : id;		// -2: no reply wanted, still tracked
		m_stageT0 = idb_ms();
	}

	void PollStage()
	{
		if (m_stageId == -1) return;
		// the map command was queued by the previous pump and has run since
		if (!idbq_map_name()[0])
		{
			char t[200];
			_snprintf(t, sizeof(t) - 1, "map %s did not load (see qconsole.log in the game folder)", m_map); t[sizeof(t) - 1] = 0;
			ReplyError(m_stageId, t);
			m_stageId = -1;
			return;
		}
		if (idbq_map_ready())
		{
			ReplyOk(m_stageId);
			m_stageId = -1;
			return;
		}
		if (idb_ms() - m_stageT0 > 120000)
		{
			ReplyError(m_stageId, "stage: the client did not enter the map in 120 s");
			m_stageId = -1;
		}
	}

	// origin; axis: 9 numbers, rows forward, left, up (idTech 4 view axis, Z up, the same as Quake's world)
	void CmdCamera(const idb_json& j)
	{
		float f[9];
		if (j.arr("origin", f, 3) == 3) { m_origin[0] = f[0]; m_origin[1] = f[1]; m_origin[2] = f[2]; }
		if (j.arr("axis", f, 9) == 9)
		{
			const float* fw = f; const float* left = f + 3;
			const float r2d = 180.0f / 3.14159265358979f;
			float yaw = atan2f(fw[1], fw[0]);
			float fz = fw[2] < -1 ? -1 : (fw[2] > 1 ? 1 : fw[2]);
			float pitch = -asinf(fz);		// AngleVectors: forward.z = -sin(pitch), pitch > 0 looks down
			float sp = sinf(pitch), cp = cosf(pitch), sy = sinf(yaw), cy = cosf(yaw);
			// roll 0: right0 = (sy, -cy, 0), up0 = (sp*cy, sp*sy, cp); right(roll) = cr*right0 - sr*up0
			float right[3] = { -left[0], -left[1], -left[2] };
			float cr = right[0] * sy - right[1] * cy;
			float sr = -(right[0] * sp * cy + right[1] * sp * sy + right[2] * cp);
			m_angles[0] = pitch * r2d;
			m_angles[1] = yaw * r2d;
			m_angles[2] = atan2f(sr, cr) * r2d;
		}
		m_fovX = (float)j.num("fov_x", m_fovX);
	}

	void CmdCvar(int id, const idb_json& j)
	{
		const char* name = j.str("name");
		if (!name[0]) { ReplyError(id, "cvar: no name"); return; }
		if (j.has("value")) idbq_cvar_set(name, j.str("value"));
		idb_json_writer w;
		w.i("id", id).b("ok", true).s("name", name).s("value", idbq_cvar_get(name)).s("renderer", "software");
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

		if (!idbq_map_ready()) { ReplyError(id, "no map is loaded (stage first)"); return; }
		int need = idbq_max_width() * idbq_max_height() * 3;
		if (m_rgbSize < need)
		{
			free(m_rgb);
			m_rgb = (unsigned char*)malloc(need);
			m_rgbSize = m_rgb ? need : 0;
			if (!m_rgb) { ReplyError(id, "out of memory"); return; }
		}
		unsigned int t0 = idb_ms();
		int fw = w, fh = h;
		for (int i = 0; i < settle; i++)
		{
			fw = w; fh = h;
			if (!idbq_render(&fw, &fh, m_origin, m_angles, m_fovX, m_rgb, m_rgbSize)) { ReplyError(id, "render failed"); return; }
		}
		float ms = (float)(idb_ms() - t0) / settle;
		m_frames++;

		float table[256];
		for (int i = 0; i < 256; i++) table[i] = linear ? idb_srgb_to_linear(i / 255.0f) : i / 255.0f;
		float* dst = m_shm.begin((unsigned int)fw, (unsigned int)fh);
		if (!dst) { ReplyError(id, "shared memory"); return; }
		for (int y = 0; y < fh; y++)			// rows bottom-up, as the GL hosts publish them
		{
			const unsigned char* src = m_rgb + (fh - 1 - y) * fw * 3;
			for (int x = 0; x < fw; x++, src += 3, dst += 4)
			{
				dst[0] = table[src[0]];
				dst[1] = table[src[1]];
				dst[2] = table[src[2]];
				dst[3] = 1.0f;
			}
		}
		unsigned int buf = m_shm.end(ms);
		idb_json_writer wr;
		wr.i("id", id).b("ok", true).s("shm", m_shm.name()).i("buf", (int)buf).i("w", fw).i("h", fh)
		  .i("seq", (int)m_shm.seq()).n("ms", ms).i("frame", (int)m_frames);
		Reply(wr);
	}
};

static idbQuakeBridge* g_idb = 0;

extern "C" void idbq_bridge_pump(void)
{
	if (!g_idb) g_idb = new idbQuakeBridge;
	g_idb->Pump();
}

extern "C" void idbq_bridge_fatal(const char* text)
{
	if (g_idb) g_idb->Fatal(text);
}

extern "C" void idbq_bridge_shutdown(void)
{
	if (g_idb) g_idb->Stop();
}
