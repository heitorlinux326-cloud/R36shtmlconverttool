#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTML2R36S para Windows: mesma lógica de conversão da versão Linux
(src/html2r36s.py), com interface Tkinter (GTK4 no Windows é pesado e
frágil). Empacotado como .exe único com PyInstaller; veja build_windows.bat.

Sem argumentos abre a janela; com argumentos roda a CLI igual à do Linux
(--help, --version, --lang en|pt, conversão, --analyze-only...).
"""

import os
import sys
import threading
from pathlib import Path

# Em dev, o núcleo fica em ../src; congelado, o PyInstaller o embute.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import html2r36s as core  # noqa: E402

tr = core.tr

# shutil.copy2 no Windows usa CopyFile2, que o Wine 9 não implementa
# (e some em Windows antigos). Cópia manual equivalente, sem depender dela.
import shutil as _shutil


def _copy2_manual(src, dst, *, follow_symlinks=True):
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    if os.path.abspath(src) == os.path.abspath(dst):
        raise _shutil.SameFileError(src, dst)
    with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
        _shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
    try:
        _shutil.copystat(src, dst, follow_symlinks=follow_symlinks)
    except OSError:
        pass
    return dst


_orig_copytree = _shutil.copytree


def _copytree_manual(src, dst, symlinks=False, ignore=None,
                     copy_function=None, ignore_dangling_symlinks=False,
                     dirs_exist_ok=False):
    return _orig_copytree(
        src, dst, symlinks=symlinks, ignore=ignore,
        copy_function=copy_function or _copy2_manual,
        ignore_dangling_symlinks=ignore_dangling_symlinks,
        dirs_exist_ok=dirs_exist_ok)


def _copyfile_manual(src, dst, *, follow_symlinks=True):
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    if os.path.abspath(src) == os.path.abspath(dst):
        raise _shutil.SameFileError(src, dst)
    with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
        _shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
    return dst


_shutil.copy2 = _copy2_manual
_shutil.copyfile = _copyfile_manual
_shutil.copytree = _copytree_manual
core.shutil.copy2 = _copy2_manual
core.shutil.copyfile = _copyfile_manual
core.shutil.copytree = _copytree_manual


def attach_console():
    """Exe --windowed não tem stdout: ao rodar como CLI, abre um console."""
    if sys.platform != "win32" or sys.stdout is not None:
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        if kernel32.AttachConsole(-1) or kernel32.AllocConsole():
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            try:
                sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
            except Exception:
                pass
    except Exception:
        pass


def run_tk_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    # estado fora dos widgets: a janela é reconstruída na troca de idioma,
    # então callbacks de worker NUNCA capturam widgets antigos — eles
    # passam por state["ui"] (widgets atuais) e por um contador de
    # geração que descarta resultado de análise obsoleta.
    state = {"info": None, "busy": False, "analyzing": False,
             "source": None, "gen": 0, "ui": None, "fields": {}}
    root = tk.Tk()
    root.minsize(760, 840)
    root.geometry("800x1000")

    style = ttk.Style(root)
    try:
        style.configure("Convert.TButton", font=("Segoe UI", 11, "bold"),
                        padding=(10, 10))
        style.configure("Title.TLabel", font=("Segoe UI", 17, "bold"))
        style.configure("Section.TLabelframe.Label",
                        font=("Segoe UI", 10, "bold"))
        style.configure("Status.TLabel", font=("Segoe UI", 10, "bold"))
    except tk.TclError:
        pass

    def current_ui():
        return state["ui"]

    # Tk não é thread-safe: chamar root.after/widgets de uma thread
    # worker pode travar ou perder o callback. Workers só enfileiram;
    # quem toca nos widgets é poll_queue, na thread da UI.
    ui_queue = queue.Queue()

    def log(msg):
        ui_queue.put(("log", str(msg)))

    def append_log(msg):
        ui = current_ui()
        if not ui:
            return
        try:
            ui["log_text"].insert("end", msg + "\n")
            ui["log_text"].see("end")
        except tk.TclError:
            pass  # janela reconstruída/fechada no meio

    def poll_queue():
        try:
            while True:
                kind, *args = ui_queue.get_nowait()
                if kind == "log":
                    append_log(args[0])
                elif kind == "analyze_ok":
                    apply_analysis(*args)
                elif kind == "analyze_fail":
                    fail_analysis(*args)
                elif kind == "convert_done":
                    finish_convert(*args)
        except queue.Empty:
            pass
        try:
            root.after(50, poll_queue)
        except (tk.TclError, RuntimeError):
            pass  # janela fechada

    def set_status(text, spinning=False):
        ui = current_ui()
        if not ui:
            return
        try:
            ui["status_var"].set(text)
            if spinning:
                ui["progress"].configure(mode="indeterminate")
                ui["progress"].start(12)
            else:
                ui["progress"].stop()
                ui["progress"].configure(mode="determinate", value=0,
                                         maximum=100)
        except tk.TclError:
            pass

    def refresh_sensitivity():
        ui = current_ui()
        if not ui:
            return
        idle = not state["busy"] and not state["analyzing"]
        for widget in ui["lockable"]:
            try:
                widget.configure(state="normal" if idle else "disabled")
            except tk.TclError:
                pass
        try:
            ui["convert_btn"].configure(
                state="normal" if idle else "disabled")
            ui["lang_combo"].configure(
                state="readonly" if idle else "disabled")
        except tk.TclError:
            pass

    def build():
        for child in root.winfo_children():
            child.destroy()
        root.title(tr("window_title", app=core.APP_NAME))
        ui = {"lockable": []}
        state["ui"] = ui
        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        # cabeçalho + idioma
        header = ttk.Frame(frame)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=core.APP_NAME,
                  style="Title.TLabel").grid(row=0, column=0, sticky="w")
        lang_var = tk.StringVar(
            value="English" if core.LANG == "en" else "Português")
        lang_box = ttk.Frame(header)
        lang_box.grid(row=0, column=1, sticky="e")
        ttk.Label(lang_box, text=tr("language_label")).pack(side="left")
        lang_combo = ttk.Combobox(lang_box, textvariable=lang_var,
                                  values=["English", "Português"],
                                  state="readonly", width=11)
        lang_combo.pack(side="left", padx=(6, 0))
        ui["lang_combo"] = lang_combo
        ttk.Label(frame, text=tr("subtitle")).grid(
            row=1, column=0, sticky="w", pady=(0, 10))

        def section(row, text):
            box = ttk.LabelFrame(frame, text=text, padding=12,
                                 style="Section.TLabelframe")
            box.grid(row=row, column=0, sticky="ew", pady=(0, 10))
            box.columnconfigure(1, weight=1)
            return box

        def field(box, row, label_text, value="", span=1):
            ttk.Label(box, text=label_text).grid(
                row=row, column=0, sticky="e", padx=(0, 8), pady=3)
            var = tk.StringVar(value=value)
            ttk.Entry(box, textvariable=var).grid(
                row=row, column=1, columnspan=span, sticky="ew", pady=3)
            return var

        # --- 1. origem ---
        box1 = section(2, tr("section1"))
        source_var = field(box1, 0, tr("folder_btn").rstrip("…")
                           + " / " + tr("file_btn"))
        src_btns = ttk.Frame(box1)
        src_btns.grid(row=0, column=2, sticky="w", padx=(8, 0))

        def pick_folder():
            path = filedialog.askdirectory(title=tr("folder_dialog"))
            if path:
                source_var.set(path)
                analyze(path)

        def pick_file():
            path = filedialog.askopenfilename(
                title=tr("file_dialog"),
                filetypes=[(tr("filter_games"), "*.zip *.html *.htm"),
                           (tr("filter_all"), "*.*")])
            if path:
                source_var.set(path)
                analyze(path)

        folder_btn = ttk.Button(src_btns, text=tr("folder_btn"),
                                command=pick_folder)
        folder_btn.pack(side="left")
        file_btn = ttk.Button(src_btns, text=tr("file_btn"),
                              command=pick_file)
        file_btn.pack(side="left", padx=(6, 0))
        ui["lockable"] += [folder_btn, file_btn]
        ttk.Label(box1, text=tr("hint_tk"), wraplength=520).grid(
            row=1, column=1, columnspan=2, sticky="w", pady=(4, 0))

        # relatório de compatibilidade (estado vazio amigável)
        box_report = section(3, tr("report_title"))
        box_report.columnconfigure(0, weight=1)
        report_text = tk.Text(box_report, height=4, wrap="word",
                              font=("Segoe UI", 10))
        report_text.grid(row=0, column=0, sticky="ew")
        report_text.insert("1.0", tr("empty_state"))
        report_text.configure(state="disabled")
        ui["report_text"] = report_text

        def set_report(text):
            report_text.configure(state="normal")
            report_text.delete("1.0", "end")
            report_text.insert("1.0", text)
            report_text.configure(state="disabled")

        ui["set_report"] = set_report

        # --- 2. dados do port ---
        box2 = section(4, tr("section2"))
        title_var = field(box2, 0, tr("title_label"), span=2)
        portname_var = field(box2, 1, tr("portname_label"), span=2)

        ttk.Label(box2, text=tr("width_label") + " / "
                  + tr("height_label")).grid(
                      row=2, column=0, sticky="e", padx=(0, 8), pady=3)
        size_box = ttk.Frame(box2)
        size_box.grid(row=2, column=1, sticky="w", pady=3)
        width_var = tk.StringVar(value="640")
        height_var = tk.StringVar(value="480")
        ttk.Entry(size_box, textvariable=width_var, width=7).pack(
            side="left")
        ttk.Label(size_box, text=" × ").pack(side="left")
        ttk.Entry(size_box, textvariable=height_var, width=7).pack(
            side="left")
        ttk.Label(size_box, text="   FPS:").pack(side="left")
        fps_var = tk.StringVar(value="60")
        ttk.Combobox(size_box, textvariable=fps_var, values=["60", "30"],
                     state="readonly", width=5).pack(side="left",
                                                     padx=(6, 0))

        ttk.Label(box2, text=tr("genre_label")).grid(
            row=3, column=0, sticky="e", padx=(0, 8), pady=3)
        genre_labels = [core.GENRE_LABELS[core.LANG][g]
                        for g in core.GENRES]
        genre_var = tk.StringVar(
            value=core.GENRE_LABELS[core.LANG]["other"])
        ttk.Combobox(box2, textvariable=genre_var, values=genre_labels,
                     state="readonly").grid(row=3, column=1, columnspan=2,
                                            sticky="ew", pady=3)
        desc_var = field(box2, 4, tr("desc_label"), span=2)
        dev_var = field(box2, 5, tr("dev_label"), span=2)

        ttk.Label(box2, text=tr("controls_label")).grid(
            row=6, column=0, sticky="e", padx=(0, 8), pady=3)
        controls_labels = [tr("controls_auto"), tr("controls_launcher"),
                           tr("controls_gamepad")]
        controls_var = tk.StringVar(value=controls_labels[0])
        controls_combo = ttk.Combobox(
            box2, textvariable=controls_var,
            values=controls_labels, state="readonly")
        controls_combo.grid(row=6, column=1, columnspan=2, sticky="ew", pady=3)

        ttk.Label(box2, text=tr("scaling_label")).grid(
            row=7, column=0, sticky="e", padx=(0, 8), pady=3)
        scaling_labels = [tr("scaling_sharp"), tr("scaling_smooth"),
                          tr("scaling_pixel")]
        scaling_var = tk.StringVar(value=scaling_labels[0])
        ttk.Combobox(box2, textvariable=scaling_var,
                     values=scaling_labels, state="readonly").grid(
                         row=7, column=1, columnspan=2, sticky="ew", pady=3)

        runtime_var = tk.BooleanVar(value=True)
        shrink_var = tk.BooleanVar(value=True)
        mouse_var = tk.BooleanVar(value=False)
        checks = ttk.Frame(box2)
        checks.grid(row=8, column=1, sticky="w", pady=3)
        ttk.Checkbutton(checks, text=tr("runtime_check"),
                        variable=runtime_var).pack(anchor="w")
        ttk.Checkbutton(checks, text=tr("shrink_check"),
                        variable=shrink_var).pack(anchor="w")
        mouse_check = ttk.Checkbutton(checks, text=tr("mouse_check"),
                                      variable=mouse_var)
        mouse_check.pack(anchor="w")

        def on_controls(_event=None):
            # launcher: mouse não se aplica (botões mapeados no menu)
            mouse_check.configure(
                state="disabled"
                if controls_var.get() == controls_labels[1] else "normal")
        controls_combo.bind("<<ComboboxSelected>>", on_controls)

        cover_var = field(box2, 9, tr("cover_label"))

        def pick_cover():
            path = filedialog.askopenfilename(
                title=tr("cover_dialog"),
                filetypes=[(tr("filter_images"), "*.png *.jpg *.jpeg"),
                           (tr("filter_all"), "*.*")])
            if path:
                cover_var.set(path)
        cover_btn = ttk.Button(box2, text=tr("image_btn"),
                               command=pick_cover)
        cover_btn.grid(row=9, column=2, sticky="w", padx=(8, 0))
        ui["lockable"].append(cover_btn)

        # --- 3. saída ---
        box3 = section(5, tr("section3"))
        out_var = field(box3, 0, tr("save_btn"))

        def pick_out():
            path = filedialog.asksaveasfilename(
                title=tr("save_dialog"), defaultextension=".zip",
                filetypes=[("ZIP", "*.zip"), (tr("filter_all"), "*.*")])
            if path:
                out_var.set(path)
        save_btn = ttk.Button(box3, text=tr("save_btn"), command=pick_out)
        save_btn.grid(row=0, column=2, sticky="w", padx=(8, 0))
        ui["lockable"].append(save_btn)

        status_row = ttk.Frame(box3)
        status_row.grid(row=1, column=0, columnspan=3, sticky="ew",
                        pady=(8, 0))
        status_row.columnconfigure(1, weight=1)
        status_var = tk.StringVar(value=tr("status_ready"))
        ttk.Label(status_row, textvariable=status_var,
                  style="Status.TLabel").grid(row=0, column=0, sticky="w")
        progress = ttk.Progressbar(status_row, mode="determinate", maximum=100)
        progress.grid(row=0, column=1, sticky="ew", padx=(12, 0))
        ui["status_var"] = status_var
        ui["progress"] = progress

        convert_btn = ttk.Button(box3, text=tr("convert_btn"),
                                 style="Convert.TButton")
        convert_btn.grid(row=2, column=0, columnspan=3, sticky="ew",
                         pady=(10, 0))
        ui["convert_btn"] = convert_btn

        # log
        box_log = section(6, tr("log_title"))
        box_log.columnconfigure(0, weight=1)
        frame.rowconfigure(6, weight=1)
        log_text = tk.Text(box_log, height=4, wrap="word",
                           font=("Consolas", 9))
        log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(box_log, command=log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        log_text.configure(yscrollcommand=scroll.set)
        ui["log_text"] = log_text

        ui["vars"] = {
            "source": source_var, "title": title_var,
            "portname": portname_var, "width": width_var,
            "height": height_var, "desc": desc_var, "dev": dev_var,
            "cover": cover_var, "out": out_var, "fps": fps_var,
            "controls": controls_var, "scaling": scaling_var,
            "genre": genre_var, "runtime": runtime_var,
            "shrink": shrink_var, "mouse": mouse_var,
        }
        ui["labels"] = {"controls": controls_labels,
                        "scaling": scaling_labels,
                        "genre": genre_labels}

        def on_language(_event=None):
            if state["busy"] or state["analyzing"]:
                # converter/analisar rodando: não reconstruir a janela
                # (o worker falaria com widgets destruídos)
                lang_var.set("English" if core.LANG == "en"
                             else "Português")
                return
            try:
                state["fields"] = {
                    "source": source_var.get(), "title": title_var.get(),
                    "portname": portname_var.get(),
                    "width": width_var.get(), "height": height_var.get(),
                    "desc": desc_var.get(), "dev": dev_var.get(),
                    "cover": cover_var.get(), "out": out_var.get(),
                    "fps": fps_var.get(),
                    "controls": controls_labels.index(controls_var.get())
                    if controls_var.get() in controls_labels else 0,
                    "scaling": scaling_labels.index(scaling_var.get())
                    if scaling_var.get() in scaling_labels else 0,
                    "genre": core.GENRES[genre_labels.index(genre_var.get())]
                    if genre_var.get() in genre_labels else "other",
                    "runtime": runtime_var.get(),
                    "shrink": shrink_var.get(), "mouse": mouse_var.get(),
                    "log": log_text.get("1.0", "end-1c"),
                    "report": report_text.get("1.0", "end-1c"),
                }
            except Exception:
                state["fields"] = {}
            core.set_lang("pt" if lang_var.get() == "Português" else "en")
            build()
        lang_combo.bind("<<ComboboxSelected>>", on_language)

        # Enter no campo de origem analisa (como no GTK)
        source_entry = box1.grid_slaves(row=0, column=1)[0]
        source_entry.bind(
            "<Return>", lambda _e: analyze(source_var.get().strip()))

        convert_btn.configure(command=do_convert)

        saved = state.get("fields") or {}
        if saved:
            source_var.set(saved.get("source", ""))
            title_var.set(saved.get("title", ""))
            portname_var.set(saved.get("portname", ""))
            width_var.set(saved.get("width", "640"))
            height_var.set(saved.get("height", "480"))
            desc_var.set(saved.get("desc", ""))
            dev_var.set(saved.get("dev", ""))
            cover_var.set(saved.get("cover", ""))
            out_var.set(saved.get("out", ""))
            fps_var.set(saved.get("fps", "60"))
            controls_var.set(
                controls_labels[min(saved.get("controls", 0), 2)])
            scaling_var.set(scaling_labels[min(saved.get("scaling", 0), 2)])
            genre_var.set(core.GENRE_LABELS[core.LANG].get(
                saved.get("genre", "other"), genre_labels[-1]))
            runtime_var.set(saved.get("runtime", True))
            shrink_var.set(saved.get("shrink", True))
            mouse_var.set(saved.get("mouse", False))
            on_controls()
            if saved.get("report"):
                set_report(saved["report"])
            if saved.get("log"):
                log_text.insert("1.0", saved["log"] + "\n")
                log_text.see("end")
            state["fields"] = {}
        else:
            log(tr("welcome_log", app=core.APP_NAME,
                   version=core.APP_VERSION, quixjs=core.QUIXJS_VERSION))
            log(tr("select_to_start"))
        refresh_sensitivity()

    # --- análise fora da thread da UI (zip grande não trava a janela) ---
    def analyze(path):
        if not path or state["busy"] or state["analyzing"]:
            return
        state["gen"] += 1
        gen = state["gen"]
        state["analyzing"] = True
        set_status(tr("status_analyzing"), spinning=True)
        refresh_sensitivity()

        def worker():
            try:
                info = core.analyze_game(path)
            except Exception as exc:  # noqa: BLE001
                ui_queue.put(("analyze_fail", gen, str(exc)))
                return
            ui_queue.put(("analyze_ok", gen, info))

        threading.Thread(target=worker, daemon=True).start()

    def apply_analysis(gen, info):
        if gen != state["gen"]:
            info.cleanup()  # resultado obsoleto
            return
        state["analyzing"] = False
        old = state["info"]
        if old is not None and old is not info:
            old.cleanup()
        state["info"] = info
        state["source"] = str(info.source)
        ui = current_ui()
        if ui:
            v = ui["vars"]
            v["source"].set(str(info.source))
            v["title"].set(info.title)
            v["portname"].set(core.slugify(info.title))
            v["width"].set(str(info.width))
            v["height"].set(str(info.height))
            # campos do jogo anterior não vazam para o novo
            v["desc"].set("")
            v["dev"].set("")
            v["cover"].set("")
            v["out"].set(str(Path.home()
                             / f"{core.slugify(info.title)}.zip"))
            ui["set_report"](core.describe(info))
        log(core.describe(info).splitlines()[0])
        set_status(tr("status_ready"))
        refresh_sensitivity()

    def fail_analysis(gen, message):
        if gen != state["gen"]:
            return
        state["analyzing"] = False
        if state["info"] is not None:
            state["info"].cleanup()
        state["info"] = None
        state["source"] = None
        ui = current_ui()
        if ui:
            ui["set_report"](tr("empty_state"))
        set_status(tr("status_ready"))
        refresh_sensitivity()
        log(tr("error_prefix", message=message))
        messagebox.showerror(core.APP_NAME, message)

    def do_convert():
        if state["busy"] or state["analyzing"]:
            return
        ui = current_ui()
        if not ui:
            return
        v = ui["vars"]
        if state["info"] is None or (
                v["source"].get().strip()
                and v["source"].get().strip() != state["source"]):
            if v["source"].get().strip():
                analyze(v["source"].get().strip())
                log(tr("analyzing_log"))
            else:
                messagebox.showwarning(core.APP_NAME, tr("select_first"))
            return
        if not v["out"].get().strip():
            # sem caminho de saída: pede pelo diálogo (como antes)
            path = filedialog.asksaveasfilename(
                title=tr("save_dialog"), defaultextension=".zip",
                filetypes=[("ZIP", "*.zip"), (tr("filter_all"), "*.*")])
            if not path:
                return
            v["out"].set(path)
        labels = ui["labels"]
        genre = core.GENRES[labels["genre"].index(v["genre"].get())] \
            if v["genre"].get() in labels["genre"] else "other"
        controls = ("auto", "launcher", "gamepad")[
            labels["controls"].index(v["controls"].get())
            if v["controls"].get() in labels["controls"] else 0]
        scaling = ("sharp", "smooth", "pixel_perfect")[
            labels["scaling"].index(v["scaling"].get())
            if v["scaling"].get() in labels["scaling"] else 0]

        def _dim(var):
            try:
                return int(var.get() or 0)
            except ValueError:
                return 0

        try:
            fps = int(v["fps"].get())
        except ValueError:
            fps = 60
        opts = core.ConvertOptions(
            title=v["title"].get().strip(),
            portname=v["portname"].get().strip(),
            width=_dim(v["width"]), height=_dim(v["height"]), fps=fps,
            genre=genre, description=v["desc"].get().strip(),
            developer=v["dev"].get().strip(), controls=controls,
            mouse=v["mouse"].get(), scaling=scaling,
            include_runtime=v["runtime"].get(),
            shrink_images=v["shrink"].get(),
            cover_image=v["cover"].get().strip())
        info, out = state["info"], v["out"].get().strip()
        state["busy"] = True
        set_status(tr("status_converting"), spinning=True)
        refresh_sensitivity()

        def worker():
            try:
                result = core.convert(info, opts, out, log=log)
            except Exception as exc:  # noqa: BLE001
                ui_queue.put(("convert_done", False, str(exc)))
            else:
                ui_queue.put(("convert_done", True, str(result)))

        threading.Thread(target=worker, daemon=True).start()

    def finish_convert(ok, message):
        state["busy"] = False
        set_status(tr("status_done") if ok else tr("status_ready"))
        refresh_sensitivity()
        if ok:
            log(tr("install_instructions_log"))
            messagebox.showinfo(
                core.APP_NAME, tr("port_created", path=message))
        else:
            log(tr("error_prefix", message=message))
            messagebox.showerror(core.APP_NAME, message)

    build()
    root.after(50, poll_queue)
    root.mainloop()
    return 0

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # --lang antes de tudo (inglês é o padrão); GUI só sem args ou só --lang
    rest, i, lang_only = [], 0, True
    while i < len(argv):
        if argv[i] == "--lang" and i + 1 < len(argv) and argv[i + 1] in ("en", "pt"):
            core.set_lang(argv[i + 1])
            rest += argv[i:i + 2]
            i += 2
        elif argv[i].startswith("--lang=") and argv[i][7:] in ("en", "pt"):
            core.set_lang(argv[i][7:])
            rest.append(argv[i])
            i += 1
        else:
            lang_only = False
            rest.append(argv[i])
            i += 1
    if lang_only:
        return run_tk_gui()
    attach_console()

    def wait_enter():
        # só espera em console interativo (script/CI não pode travar)
        if sys.platform == "win32" and sys.stdin is not None \
                and getattr(sys.stdin, "isatty", lambda: False)():
            try:
                input("\nPress Enter to close…")
            except Exception:
                pass

    try:
        return core.run_cli(rest, allow_gui=False)
    except SystemExit as exc:  # --help/--version do argparse
        wait_enter()
        return int(exc.code or 0)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(tr("error_prefix", message=exc), file=sys.stderr)
        wait_enter()
        return 1


if __name__ == "__main__":
    sys.exit(main())
