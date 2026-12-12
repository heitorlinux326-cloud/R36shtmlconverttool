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
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    state = {"info": None, "busy": False, "source": None, "fields": {}}
    root = tk.Tk()
    root.minsize(720, 640)

    def build():
        for child in root.winfo_children():
            child.destroy()
        root.title(tr("window_title", app=core.APP_NAME))
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        row = 0

        def add_label(text):
            nonlocal row
            ttk.Label(frame, text=text).grid(
                row=row, column=0, sticky="e", padx=(0, 8), pady=3)

        def add_entry(value=""):
            var = tk.StringVar(value=value)
            ttk.Entry(frame, textvariable=var).grid(
                row=row, column=1, sticky="ew", pady=3)
            return var

        # cabeçalho + idioma
        ttk.Label(frame, text=core.APP_NAME,
                  font=("Segoe UI", 16, "bold")).grid(
                      row=row, column=0, columnspan=2, sticky="w")
        lang_var = tk.StringVar(
            value="English" if core.LANG == "en" else "Português")
        lang_box = ttk.Frame(frame)
        lang_box.grid(row=row, column=2, sticky="e")
        ttk.Label(lang_box, text=tr("language_label")).pack(side="left")
        lang_combo = ttk.Combobox(lang_box, textvariable=lang_var,
                                  values=["English", "Português"],
                                  state="readonly", width=11)
        lang_combo.pack(side="left", padx=(6, 0))

        def on_language(_event=None):
            # preserva os campos ao reconstruir a janela no outro idioma
            try:
                state["fields"] = {
                    "source": source_var.get(), "title": title_var.get(),
                    "portname": portname_var.get(), "width": width_var.get(),
                    "height": height_var.get(), "desc": desc_var.get(),
                    "dev": dev_var.get(), "cover": cover_var.get(),
                    "out": out_var.get(), "fps": fps_var.get(),
                    "controls": controls_labels.index(controls_var.get()),
                    "scaling": scaling_labels.index(scaling_var.get()),
                    "genre": core.GENRES[genre_labels.index(genre_var.get())]
                    if genre_var.get() in genre_labels else "other",
                    "runtime": runtime_var.get(), "shrink": shrink_var.get(),
                    "mouse": mouse_var.get(),
                }
            except Exception:
                state["fields"] = {}
            core.set_lang("pt" if lang_var.get() == "Português" else "en")
            build()
        lang_combo.bind("<<ComboboxSelected>>", on_language)
        row += 1
        ttk.Label(frame, text=tr("subtitle")).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(0, 10))
        row += 1

        # origem
        add_label(tr("folder_btn").rstrip("…") + " / " + tr("file_btn"))
        source_var = add_entry()
        src_btns = ttk.Frame(frame)
        src_btns.grid(row=row, column=2, sticky="w", padx=(8, 0))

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

        ttk.Button(src_btns, text=tr("folder_btn"),
                   command=pick_folder).pack(side="left")
        ttk.Button(src_btns, text=tr("file_btn"),
                   command=pick_file).pack(side="left", padx=(6, 0))
        row += 1

        add_label(tr("title_label"))
        title_var = add_entry()
        row += 1
        add_label(tr("portname_label"))
        portname_var = add_entry()
        row += 1

        add_label(tr("width_label") + " / " + tr("height_label"))
        size_box = ttk.Frame(frame)
        size_box.grid(row=row, column=1, sticky="w", pady=3)
        width_var = tk.StringVar(value="640")
        height_var = tk.StringVar(value="480")
        ttk.Entry(size_box, textvariable=width_var, width=7).pack(side="left")
        ttk.Label(size_box, text=" × ").pack(side="left")
        ttk.Entry(size_box, textvariable=height_var, width=7).pack(side="left")
        ttk.Label(size_box, text="   FPS:").pack(side="left")
        fps_var = tk.StringVar(value="60")
        ttk.Combobox(size_box, textvariable=fps_var, values=["60", "30"],
                     state="readonly", width=5).pack(side="left", padx=(6, 0))
        row += 1

        add_label(tr("genre_label"))
        genre_labels = [core.GENRE_LABELS[core.LANG][g] for g in core.GENRES]
        genre_var = tk.StringVar(
            value=core.GENRE_LABELS[core.LANG]["other"])
        ttk.Combobox(frame, textvariable=genre_var, values=genre_labels,
                     state="readonly").grid(row=row, column=1, sticky="ew",
                                            pady=3)
        row += 1

        add_label(tr("desc_label"))
        desc_var = add_entry()
        row += 1
        add_label(tr("dev_label"))
        dev_var = add_entry()
        row += 1

        add_label(tr("controls_label"))
        controls_labels = [tr("controls_auto"), tr("controls_launcher"),
                           tr("controls_gamepad")]
        controls_var = tk.StringVar(value=controls_labels[0])
        controls_combo = ttk.Combobox(
            frame, textvariable=controls_var,
            values=controls_labels, state="readonly")
        controls_combo.grid(row=row, column=1, sticky="ew", pady=3)
        row += 1

        add_label(tr("scaling_label"))
        scaling_labels = [tr("scaling_sharp"), tr("scaling_smooth"),
                          tr("scaling_pixel")]
        scaling_var = tk.StringVar(value=scaling_labels[0])
        ttk.Combobox(frame, textvariable=scaling_var, values=scaling_labels,
                     state="readonly").grid(row=row, column=1, sticky="ew",
                                            pady=3)
        row += 1

        runtime_var = tk.BooleanVar(value=True)
        shrink_var = tk.BooleanVar(value=True)
        checks = ttk.Frame(frame)
        checks.grid(row=row, column=1, sticky="w", pady=3)
        ttk.Checkbutton(checks, text=tr("runtime_check"),
                        variable=runtime_var).pack(anchor="w")
        ttk.Checkbutton(checks, text=tr("shrink_check"),
                        variable=shrink_var).pack(anchor="w")
        mouse_var = tk.BooleanVar(value=False)
        mouse_check = ttk.Checkbutton(checks, text=tr("mouse_check"),
                                      variable=mouse_var)
        mouse_check.pack(anchor="w")

        def on_controls(_event=None):
            # launcher: mouse não se aplica (botões mapeados no menu)
            mouse_check.configure(
                state="disabled"
                if controls_var.get() == controls_labels[1] else "normal")
        controls_combo.bind("<<ComboboxSelected>>", on_controls)
        row += 1

        add_label(tr("cover_label"))
        cover_var = add_entry()

        def pick_cover():
            path = filedialog.askopenfilename(
                title=tr("cover_dialog"),
                filetypes=[(tr("filter_images"), "*.png *.jpg *.jpeg"),
                           (tr("filter_all"), "*.*")])
            if path:
                cover_var.set(path)
        ttk.Button(frame, text=tr("image_btn"), command=pick_cover).grid(
            row=row, column=2, sticky="w", padx=(8, 0))
        row += 1

        add_label(tr("save_btn"))
        out_var = add_entry()

        def pick_out():
            path = filedialog.asksaveasfilename(
                title=tr("save_dialog"), defaultextension=".zip",
                filetypes=[("ZIP", "*.zip"), (tr("filter_all"), "*.*")])
            if path:
                out_var.set(path)
        ttk.Button(frame, text=tr("save_btn"), command=pick_out).grid(
            row=row, column=2, sticky="w", padx=(8, 0))
        row += 1

        convert_btn = ttk.Button(frame, text=tr("convert_btn"))
        convert_btn.grid(row=row, column=0, columnspan=3, sticky="ew",
                         pady=(10, 8))
        row += 1

        log_text = tk.Text(frame, height=12, wrap="word",
                           font=("Consolas", 9))
        log_text.grid(row=row, column=0, columnspan=3, sticky="nsew")
        frame.rowconfigure(row, weight=1)
        scroll = ttk.Scrollbar(frame, command=log_text.yview)
        scroll.grid(row=row, column=3, sticky="ns")
        log_text.configure(yscrollcommand=scroll.set)

        def log(msg):
            root.after(0, lambda: (log_text.insert("end", str(msg) + "\n"),
                                   log_text.see("end")))

        log(tr("welcome_log", app=core.APP_NAME, version=core.APP_VERSION, quixjs=core.QUIXJS_VERSION))

        def analyze(path):
            try:
                info = core.analyze_game(path)
            except Exception as exc:
                state["info"] = None
                state["source"] = None
                log(tr("error_prefix", message=exc))
                messagebox.showerror(core.APP_NAME, str(exc))
                return
            state["info"] = info
            state["source"] = str(info.source)
            title_var.set(info.title)
            portname_var.set(core.slugify(info.title))
            width_var.set(str(info.width))
            height_var.set(str(info.height))
            # campos do jogo anterior não vazam para o novo
            desc_var.set("")
            dev_var.set("")
            cover_var.set("")
            out_var.set(str(Path.home() /
                            f"{core.slugify(info.title)}.zip"))
            log(core.describe(info))

        def do_convert():
            if state["busy"]:
                return
            if state["info"] is None or (
                    source_var.get().strip()
                    and source_var.get().strip() != state["source"]):
                if source_var.get().strip():
                    analyze(source_var.get().strip())
                if state["info"] is None:
                    messagebox.showwarning(core.APP_NAME, tr("select_first"))
                    return
            if not out_var.get().strip():
                pick_out()
                if not out_var.get().strip():
                    return
            genre = core.GENRES[genre_labels.index(genre_var.get())] \
                if genre_var.get() in genre_labels else "other"
            controls = ("auto", "launcher", "gamepad")[
                controls_labels.index(controls_var.get())]
            scaling = ("sharp", "smooth", "pixel_perfect")[
                scaling_labels.index(scaling_var.get())]
            def _dim(var):
                try:
                    return int(var.get() or 0)
                except ValueError:
                    return 0
            width, height = _dim(width_var), _dim(height_var)
            opts = core.ConvertOptions(
                title=title_var.get().strip(),
                portname=portname_var.get().strip(),
                width=width, height=height, fps=int(fps_var.get()),
                genre=genre, description=desc_var.get().strip(),
                developer=dev_var.get().strip(), controls=controls,
                mouse=mouse_var.get(),
                scaling=scaling, include_runtime=runtime_var.get(),
                shrink_images=shrink_var.get(),
                cover_image=cover_var.get().strip())
            info, out = state["info"], out_var.get().strip()
            state["busy"] = True
            convert_btn.configure(state="disabled")

            def worker():
                try:
                    result = core.convert(info, opts, out, log=log)
                    log(tr("install_instructions_log"))
                    root.after(0, lambda: messagebox.showinfo(
                        core.APP_NAME, tr("port_created", path=result)))
                except Exception as exc:
                    log(tr("error_prefix", message=exc))
                    root.after(0, lambda: messagebox.showerror(
                        core.APP_NAME, str(exc)))
                finally:
                    state["busy"] = False
                    root.after(0, lambda: convert_btn.configure(
                        state="normal"))

            threading.Thread(target=worker, daemon=True).start()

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
            controls_var.set(controls_labels[saved.get("controls", 0)])
            scaling_var.set(scaling_labels[saved.get("scaling", 0)])
            genre_var.set(core.GENRE_LABELS[core.LANG].get(
                saved.get("genre", "other"), genre_labels[-1]))
            runtime_var.set(saved.get("runtime", True))
            shrink_var.set(saved.get("shrink", True))
            mouse_var.set(saved.get("mouse", False))
            on_controls()
            state["fields"] = {}
        convert_btn.configure(command=do_convert)
        source_var.trace_add(
            "write", lambda *_: None)  # análise ao escolher pelos botões

    build()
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
