"""Segunda varredura da 1.3.0: as GUIs novas funcionam de ponta a ponta
(estado vazio, análise, relatório, conversão, controles, troca de idioma
preservando campos e bloqueada durante a conversão).

Só roda com display (Xvfb):  xvfb-run -a python3 -m unittest tests.test_gui_130
Sem DISPLAY os testes são pulados."""
import importlib.util
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("XDG_CACHE_HOME", str(ROOT / "build" / "test-cache"))
os.environ.setdefault("HOME", str(ROOT / "build" / "testhome"))
import html2r36s as h  # noqa: E402

EXAMPLE = ROOT / "example-game"
HAS_DISPLAY = bool(os.environ.get("DISPLAY")
                   or os.environ.get("WAYLAND_DISPLAY"))


@unittest.skipUnless(HAS_DISPLAY, "needs a display (Xvfb)")
class GtkGui(unittest.TestCase):
    def test_analyze_convert_language(self):
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib, Gtk

        h.set_lang("en")
        tmp = Path(tempfile.mkdtemp(dir=ROOT / "build"))
        out_zip = tmp / "gtk-gui.zip"
        errors = []
        orig_convert = h.convert

        def slow_convert(*args, **kwargs):
            time.sleep(1.2)  # janela p/ testar idioma durante conversão
            return orig_convert(*args, **kwargs)

        def walk(widget):
            yield widget
            child = widget.get_first_child()
            while child is not None:
                yield from walk(child)
                child = child.get_next_sibling()

        def widgets(window):
            all_w = list(walk(window))
            # ordem: origem, título, port, descrição, dev, capa, saída
            entries = [w for w in all_w if isinstance(w, Gtk.Entry)]
            # identificados pelo modelo (a ordem de travessia põe a
            # titlebar por último)
            def drop_with(text):
                for w in all_w:
                    if isinstance(w, Gtk.DropDown):
                        model = w.get_model()
                        items = [model.get_string(i)
                                 for i in range(model.get_n_items())]
                        if text in items:
                            return w
                return None
            drops = {"lang": drop_with("English"),
                     "controls": drop_with(
                         "Automatic: buttons become keys (recommended)")
                     or drop_with(
                         "Automático: botões viram teclas (recomendado)")}
            checks = [w for w in all_w if isinstance(w, Gtk.CheckButton)]
            views = [w for w in all_w if isinstance(w, Gtk.TextView)]
            buttons = {}
            for w in all_w:
                if isinstance(w, Gtk.Button):
                    labels = [c.get_label() for c in walk(w)
                              if isinstance(c, Gtk.Label)]
                    if labels:
                        buttons[labels[0]] = w
            return entries, drops, checks, views, buttons

        def view_text(view):
            buf = view.get_buffer()
            return buf.get_text(buf.get_start_iter(),
                                buf.get_end_iter(), False)

        steps = []

        def check(cond, msg):
            if not cond:
                errors.append(msg)

        orig_run = Gtk.Application.run

        def fake_run(app, argv):
            loop = GLib.MainLoop()
            state = {"phase": 0, "deadline": time.time() + 40}

            def tick():
                try:
                    return step(app, state)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"exception: {exc!r}")
                    loop.quit()
                    return False

            def step(app, state):
                if time.time() > state["deadline"]:
                    errors.append("timeout")
                    loop.quit()
                    return False
                window = app.get_active_window()
                if window is None:
                    return True
                entries, drops, checks, views, buttons = widgets(window)
                phase = state["phase"]
                if os.environ.get("GUI_DEBUG"):
                    print("GTK phase", phase, "errors", errors,
                          "entries", [e.get_text() for e in entries],
                          flush=True)
                if phase == 0:
                    # estado vazio amigável
                    check("No game selected yet" in view_text(views[0]),
                          "empty report")
                    # arrastar-e-soltar a pasta do jogo na janela
                    from gi.repository import Gio
                    controllers = window.observe_controllers()
                    drop = None
                    for i in range(controllers.get_n_items()):
                        c = controllers.get_item(i)
                        if isinstance(c, Gtk.DropTarget):
                            drop = c
                    check(drop is not None, "drop target present")
                    drop.emit("drop",
                              Gio.File.new_for_path(str(EXAMPLE)), 0, 0)
                    state["phase"] = 1
                elif phase == 1:
                    title = entries[1].get_text()
                    if title:
                        check(title == "Corrida de Teste",
                              f"title from analysis: {title!r}")
                        check("Detected title" in view_text(views[0]),
                              "report filled")
                        check(entries[6].get_text().endswith(".zip"),
                              "out filled")
                        # launcher desabilita o mouse; auto reabilita
                        controls = drops["controls"]
                        controls.set_selected(1)
                        check(not checks[2].get_sensitive(),
                              "mouse disabled with launcher")
                        controls.set_selected(0)
                        check(checks[2].get_sensitive(),
                              "mouse re-enabled with auto")
                        entries[3].set_text("GUI test desc")
                        entries[6].set_text(str(out_zip))
                        checks[0].set_active(False)  # sem runtime: rápido
                        buttons["Convert for the R36S"].emit("clicked")
                        state["phase"] = 2
                elif phase == 2:
                    # conversão rodando (slow_convert): idioma bloqueado
                    check(not drops["lang"].get_sensitive(),
                          "language locked while converting")
                    drops["lang"].set_selected(1)  # tentativa programática
                    check(drops["lang"].get_selected() == 0,
                          "language selection reverted while busy")
                    check(h.LANG == "en", "language unchanged while busy")
                    state["phase"] = 3
                elif phase == 3:
                    if out_zip.exists():
                        with zipfile.ZipFile(out_zip) as z:
                            names = z.namelist()
                        check(any(n.endswith("port.toml") for n in names),
                              "port.toml in zip")
                        toml = [n for n in names
                                if n.endswith("port.toml")][0]
                        with zipfile.ZipFile(out_zip) as z:
                            check(b"GUI test desc" in z.read(toml),
                                  "description saved into port")
                        state["phase"] = 4
                        state["wait_until"] = time.time() + 2.0
                elif phase == 4:
                    # espera o finish() reabilitar e troca o idioma
                    if time.time() >= state["wait_until"] \
                            and drops["lang"].get_sensitive():
                        drops["lang"].set_selected(1)
                        state["phase"] = 5
                elif phase == 5:
                    if h.LANG == "pt":
                        entries2, _, _, views2, buttons2 = widgets(window)
                        check(entries2[1].get_text()
                              == "Corrida de Teste",
                              "title preserved after language switch")
                        check(entries2[3].get_text()
                              == "GUI test desc",
                              "description preserved after language switch")
                        check("Converter para o R36S" in buttons2,
                              "convert button in PT")
                        check("Detected title" in view_text(views2[0]),
                              "report preserved after language switch")
                        loop.quit()
                        return False
                return True

            app.register(None)
            app.activate()
            GLib.timeout_add(150, tick)
            loop.run()
            for window in list(app.get_windows()):
                window.destroy()
            return 0

        with mock.patch.object(Gtk.Application, "run", fake_run), \
                mock.patch.object(h, "convert", slow_convert):
            self.assertEqual(h.run_gui(), 0)
        h.set_lang("en")
        self.assertEqual(errors, [])


@unittest.skipUnless(HAS_DISPLAY, "needs a display (Xvfb)")
class TkGui(unittest.TestCase):
    def test_analyze_convert_language(self):
        import tkinter as tk
        from tkinter import messagebox

        spec = importlib.util.spec_from_file_location(
            "html2r36s_win", ROOT / "windows" / "html2r36s_win.py")
        win = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(win)
        h.set_lang("en")
        tmp = Path(tempfile.mkdtemp(dir=ROOT / "build"))
        out_zip = tmp / "tk-gui.zip"
        errors = []
        dialogs = []
        orig_convert = h.convert

        def slow_convert(*args, **kwargs):
            time.sleep(1.2)
            return orig_convert(*args, **kwargs)

        def walk(widget):
            yield widget
            for child in widget.winfo_children():
                yield from walk(child)

        def widgets(root):
            all_w = list(walk(root))
            by_class = {}
            for w in all_w:
                by_class.setdefault(w.winfo_class(), []).append(w)
            return by_class

        def check(cond, msg):
            if not cond:
                errors.append(msg)

        orig_mainloop = tk.Tk.mainloop

        def fake_mainloop(root):
            state = {"phase": 0, "deadline": time.time() + 40}

            def tick():
                try:
                    if step(root, state):
                        root.after(150, tick)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"exception: {exc!r}")
                    root.destroy()

            def step(root, state):
                if time.time() > state["deadline"]:
                    errors.append("timeout")
                    root.destroy()
                    return False
                by = widgets(root)
                entries = by.get("TEntry", [])
                combos = by.get("TCombobox", [])
                checks = by.get("TCheckbutton", [])
                buttons = {b.cget("text"): b
                           for b in by.get("TButton", [])}
                texts = by.get("Text", [])
                phase = state["phase"]
                if os.environ.get("GUI_DEBUG"):
                    print("TK phase", phase, "errors", errors,
                          "entries", [e.get() for e in entries],
                          "dialogs", dialogs, "combos", [c.get() for c in combos], "LANG", h.LANG, flush=True)
                if phase == 0:
                    check("No game selected yet"
                          in texts[0].get("1.0", "end"), "empty report")
                    entries[0].insert(0, str(EXAMPLE))
                    entries[0].focus_force()
                    entries[0].event_generate("<Return>")
                    state["phase"] = 1
                elif phase == 1:
                    if entries[1].get():
                        check(entries[1].get() == "Corrida de Teste",
                              f"title: {entries[1].get()!r}")
                        check("Detected title"
                              in texts[0].get("1.0", "end"),
                              "report filled")
                        # launcher desabilita mouse
                        combos[3].set(
                            "Bind buttons in the game's menu")
                        combos[3].event_generate("<<ComboboxSelected>>")
                        check(str(checks[2].cget("state")) == "disabled",
                              "mouse disabled with launcher")
                        combos[3].set(
                            "Automatic: buttons become keys (recommended)")
                        combos[3].event_generate("<<ComboboxSelected>>")
                        entries[5].insert(0, "GUI test desc")  # descrição
                        entries[8].delete(0, "end")
                        entries[8].insert(0, str(out_zip))
                        checks[0].invoke()  # sem runtime
                        buttons["Convert for the R36S"].invoke()
                        state["phase"] = 2
                elif phase == 2:
                    # durante a conversão: idioma não reconstrói a janela
                    combos[0].set("Português")
                    combos[0].event_generate("<<ComboboxSelected>>")
                    check(h.LANG == "en",
                          "language unchanged while converting")
                    check("Convert for the R36S" in buttons,
                          "window not rebuilt while converting")
                    state["phase"] = 3
                elif phase == 3:
                    if out_zip.exists() and dialogs:
                        with zipfile.ZipFile(out_zip) as z:
                            names = z.namelist()
                            toml = [n for n in names
                                    if n.endswith("port.toml")][0]
                            check(b"GUI test desc" in z.read(toml),
                                  "description saved into port")
                        state["phase"] = 4
                elif phase == 4:
                    combos[0].set("Português")
                    combos[0].event_generate("<<ComboboxSelected>>")
                    state["phase"] = 5
                elif phase == 5:
                    if h.LANG == "pt":
                        check(entries[1].get() == "Corrida de Teste",
                              "title preserved after language switch")
                        check(entries[5].get() == "GUI test desc",
                              "description preserved after switch")
                        check("Converter para o R36S" in buttons,
                              "convert button in PT")
                        root.destroy()
                        return False
                return True

            root.after(200, tick)
            return orig_mainloop(root)

        with mock.patch.object(tk.Tk, "mainloop", fake_mainloop), \
                mock.patch.object(h, "convert", slow_convert), \
                mock.patch.object(
                    messagebox, "showinfo",
                    lambda *a, **k: dialogs.append(("info", a))), \
                mock.patch.object(
                    messagebox, "showerror",
                    lambda *a, **k: dialogs.append(("error", a))), \
                mock.patch.object(
                    messagebox, "showwarning",
                    lambda *a, **k: dialogs.append(("warn", a))):
            self.assertEqual(win.run_tk_gui(), 0)
        h.set_lang("en")
        self.assertEqual(errors, [])
        self.assertTrue(dialogs and dialogs[0][0] == "info",
                        f"dialogs: {dialogs}")


if __name__ == "__main__":
    unittest.main()
