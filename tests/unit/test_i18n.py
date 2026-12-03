"""i18n: таблица переводов полная и согласованная; все строки интерфейса в коде — английские msgid из таблицы."""
import ast
import os
import re
import sys
import types
import unittest

from helpers import ADDON, have_bpy

if not have_bpy() and "bpy" not in sys.modules:        # i18n.py импортирует bpy только ради translations
    _bpy = types.ModuleType("bpy")
    _bpy.IDB_STUB = True
    _bpy.app = types.SimpleNamespace(translations=types.SimpleNamespace(
        pgettext_iface=lambda s: s, register=lambda *a: None, unregister=lambda *a: None))
    sys.modules["bpy"] = _bpy

from helpers import addon_module  # noqa: E402

i18n = addon_module("i18n")

PLACEHOLDER = re.compile(r"%[-+ #0]*\d*(?:\.\d+)?[sdfi]")
UI_FILES = ("ui.py", "props.py", "prefs.py", "engine.py", "session.py", "client.py", "scene_sync.py", "debug.py")
UI_KEYWORDS = {"name", "description", "text", "heading"}
UI_ASSIGN = {"bl_label", "bl_description"}
UI_CALLS = {"tr", "IdbError", "_set"}
NOT_UI = {"idTech", "%s", "shared memory: bad magic", "shared memory: unsupported format %d", "Best", "ARB", "ARB2", "NV10", "NV20", "R200", "GLSL", "r_renderer"}


def _str(node):
    """Строка из литерала или из склейки литералов ("a" "b" и "a" + "b")."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _str(node.left), _str(node.right)
        return a + b if a is not None and b is not None else None
    return None


def ui_strings(path):
    """Строки интерфейса из исходника: аргументы name=/description=/text=, bl_label, tr()/XrbError()/_set(),
    элементы перечислений (id, имя, описание)."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fname = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if fname == "Thread":
                continue                                  # имена потоков — не интерфейс
            for kw in node.keywords:
                if kw.arg in UI_KEYWORDS and _str(kw.value) is not None:
                    out.add(_str(kw.value))
                if kw.arg == "items" and isinstance(kw.value, ast.List):
                    for el in kw.value.elts:
                        if isinstance(el, ast.Tuple) and len(el.elts) >= 3:
                            out.update(s for s in (_str(el.elts[1]), _str(el.elts[2])) if s)
            if fname in UI_CALLS:
                args = node.args[1:] if fname == "_set" else node.args
                if args and _str(args[0]) is not None:
                    out.add(_str(args[0]))
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in UI_ASSIGN and _str(node.value) is not None:
                    out.add(_str(node.value))
        elif (isinstance(node, ast.Tuple) and len(node.elts) == 3 and all(_str(e) is not None for e in node.elts)
              and (_str(node.elts[2]) == "" or " " in _str(node.elts[2]))):      # (id, имя, описание), не список имён
            out.update(s for s in (_str(node.elts[1]), _str(node.elts[2])) if s)    # (id, имя, описание)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("IDB_OT_"):
            doc = ast.get_docstring(node)
            if doc:
                out.add(doc)
    return {s for s in out if s and s not in NOT_UI and not s.startswith("idb.")}


class TableTest(unittest.TestCase):
    def test_every_language_present(self):
        for msgid, tr in i18n.T.items():
            self.assertEqual(len(tr), len(i18n.LANGS), msgid)
            for t in tr:
                self.assertTrue(t.strip(), msgid)

    def test_placeholders_match(self):
        for msgid, tr in i18n.T.items():
            want = PLACEHOLDER.findall(msgid)
            for lang, t in zip(i18n.LANGS, tr):
                self.assertEqual(PLACEHOLDER.findall(t), want, "%s / %s: %s" % (lang, msgid, t))

    def test_contexts(self):
        table = i18n._table()
        self.assertEqual(set(table), set(i18n.LANGS))
        self.assertEqual(table["ru_RU"][("Operator", "Start host")], "Запустить хост")
        self.assertEqual(table["uk_UA"][("*", "Renderer")], "Рендер")

    def test_tr_formats_after_translation(self):
        self.assertEqual(i18n.tr("loading map %s…", "game/mars_city1"), "loading map game/mars_city1…")
        self.assertEqual(i18n.tr("bad %d", "x"), "bad %d x")          # неверная подстановка не роняет UI
        self.assertEqual(i18n.tr("plain"), "plain")

    def test_err_uses_msgid(self):
        client = addon_module("client")
        self.assertEqual(i18n.err(client.IdbError("host not ready: %s", "x")), "host not ready: x")
        self.assertEqual(i18n.err(ValueError("plain")), "plain")


class SourceTest(unittest.TestCase):
    def test_ui_strings_have_translations(self):
        missing = {}
        for f in UI_FILES:
            for s in ui_strings(os.path.join(ADDON, f)):
                if s not in i18n.T:
                    missing.setdefault(f, []).append(s)
        self.assertEqual(missing, {}, "строки интерфейса без перевода в i18n.T")

    def test_ui_strings_are_english(self):
        cyr = re.compile("[А-Яа-яЁёІіЇїЄєҐґ]")
        bad = {f: sorted(s for s in ui_strings(os.path.join(ADDON, f)) if cyr.search(s)) for f in UI_FILES}
        self.assertEqual({k: v for k, v in bad.items() if v}, {})

    def test_no_unused_translations(self):
        used = set()
        for f in UI_FILES:
            used |= ui_strings(os.path.join(ADDON, f))
        state_names = {"stopped", "starting", "loading", "ready", "error"}     # i18n.session_text
        unused = sorted(set(i18n.T) - used - state_names)
        self.assertEqual(unused, [], "переводы, которых нет в коде")


if __name__ == "__main__":
    unittest.main()
