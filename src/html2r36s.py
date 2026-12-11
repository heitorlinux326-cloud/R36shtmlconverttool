#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTML2R36S — conversor de jogos HTML5 para o formato PortMaster do R36S.

O jogo convertido roda no R36S (RK3326, aarch64, tela 640x480) através do
runtime quixjs (JavaScriptCore + SDL2 + OpenGL ES 2, sem navegador e sem X11),
embutido em cada port gerado. O resultado é um .zip no formato que o
PortMaster instala pela pasta autoinstall:

    MeuJogo.zip
    ├── Meu Jogo.sh            <- script que aparece no menu Ports
    └── meujogo/
        ├── port.json          <- metadados que o PortMaster lê
        ├── gameinfo.xml       <- metadados do EmulationStation
        ├── port.toml          <- descrição do jogo para o quixjs
        ├── quixjs.aarch64     <- runtime (binário ARM64)
        ├── libs.aarch64/      <- SDL2_ttf, libvpx, libopus
        ├── fonts/ licenses/   <- fonte do menu e licenças
        ├── screenshot.png cover.png README.md
        └── gamedata/          <- os arquivos do jogo HTML

Uso: sem argumentos abre a interface gráfica; com argumentos, roda no terminal
(veja --help).
"""

import argparse
import html.parser
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import unicodedata
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

APP_NAME = "HTML2R36S"
APP_VERSION = "1.1.3"
QUIXJS_VERSION = "0.7.0"
QUIXJS_URL = (
    "https://github.com/lowlevel-1989/quixjs/releases/download/"
    f"{QUIXJS_VERSION}/quixjs-{QUIXJS_VERSION}-linux-aarch64.tar.gz"
)
QUIXJS_SOURCE = "https://github.com/lowlevel-1989/quixjs"

GENRES = [
    "action", "adventure", "arcade", "casino/card", "fps", "platformer",
    "puzzle", "racing", "rhythm", "rpg", "simulation", "sports",
    "strategy", "visual novel", "other",
]

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def slugify(text, fallback="meujogo"):
    """Nome de port válido no PortMaster: [a-z0-9] + [a-z0-9._], minúsculo."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "", text)
    if not text or not (text[0].isalpha() or text[0].isdigit()):
        text = fallback
    return text[:40]


def safe_title(text, fallback="Meu Jogo"):
    text = re.sub(r'[\\/:*?"<>|]', "", (text or "")).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:60] or fallback


def toml_str(value):
    return json.dumps(str(value), ensure_ascii=False)


def toml_list(values):
    return "[" + ", ".join(toml_str(v) for v in values) + "]"


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def write_png_placeholder(path, title):
    """Gera um screenshot.png 640x480 simples (gradiente + moldura), sem PIL."""
    w, h = 640, 480
    seed = sum(title.encode("utf-8")) if title else 7
    top = (18 + seed % 40, 20, 52 + seed % 60)
    bottom = (8, 10 + seed % 30, 24)
    rows = []
    for y in range(h):
        t = y / (h - 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        row = bytearray()
        for x in range(w):
            # moldura e um "sol" simples para não ficar chapado
            if x < 10 or x >= w - 10 or y < 10 or y >= h - 10:
                row += bytes((240, 180, 60))
            elif (x - 320) ** 2 + (y - 200) ** 2 < 90 ** 2:
                row += bytes((245, 200, 80))
            elif 330 < y < 345 and 120 < x < 520:
                row += bytes((220, 220, 230))
            elif 360 < y < 370 and 180 < x < 460:
                row += bytes((150, 160, 190))
            else:
                row += bytes((r, g, b))
        rows.append(b"\x00" + bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )
    Path(path).write_bytes(png)


# ---------------------------------------------------------------------------
# Análise do jogo HTML
# ---------------------------------------------------------------------------

@dataclass
class GameInfo:
    source: Path                 # o que o usuário selecionou
    root: Path                   # pasta raiz do jogo (extraída, se zip)
    index_rel: str               # index.html relativo à raiz (posix)
    game_dir: str                # pasta do index relativa à raiz ("" ou "www")
    title: str = "Meu Jogo"
    canvas_id: str = "canvas"
    width: int = 640
    height: int = 480
    scripts: list = field(default_factory=list)        # caminhos rel. ao game_dir
    inline_scripts: dict = field(default_factory=dict)  # nome -> código
    fonts: dict = field(default_factory=dict)           # família -> caminho
    elements: list = field(default_factory=list)        # [{tag,id,type?}]
    engine: str = "html5"
    nwjs: bool = False
    file_count: int = 0
    total_size: int = 0
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    single_file: bool = False    # entrada foi um .html único
    _tmpdir: object = None       # mantém a extração do zip viva

    @property
    def portname(self):
        return slugify(self.title)


class _IndexParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.scripts = []        # ("src", caminho) ou ("inline", código)
        self._script_src = None
        self._script_buf = None
        self.stylesheets = []
        self.inline_css = []
        self._in_style = False
        self._style_buf = None
        self.canvas = None
        self.elements = []
        self._in_body = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "body":
            self._in_body = True
        elif tag == "script":
            self._script_src = a.get("src")
            self._script_buf = []
            if (a.get("type") or "").lower() == "module":
                self.scripts.append(("module", a.get("src") or ""))
        elif tag == "link" and (a.get("rel") or "").lower() == "stylesheet":
            if a.get("href"):
                self.stylesheets.append(a["href"])
        elif tag == "style":
            self._in_style = True
            self._style_buf = []
        elif tag == "canvas" and self.canvas is None:
            self.canvas = a
        if self._in_body and a.get("id") and tag != "canvas":
            el = {"tag": tag, "id": a["id"]}
            if tag == "input" and a.get("type"):
                el["type"] = a["type"]
            if el not in self.elements:
                self.elements.append(el)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._script_buf is not None:
            code = "".join(self._script_buf).strip()
            if self._script_src:
                self.scripts.append(("src", self._script_src))
            elif code:
                self.scripts.append(("inline", code))
            self._script_src = None
            self._script_buf = None
        elif tag == "style" and self._in_style:
            self.inline_css.append("".join(self._style_buf or []))
            self._in_style = False
            self._style_buf = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif self._script_buf is not None:
            self._script_buf.append(data)
        elif self._in_style and self._style_buf is not None:
            self._style_buf.append(data)


def _find_index(root):
    """Procura o index.html: raiz, www/ (RPG Maker) ou subpasta única."""
    candidates = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        if len(rel.parts) > 3:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not d.startswith(".")
                       and d not in ("node_modules", "__MACOSX")]
        for name in filenames:
            if name.lower() == "index.html":
                candidates.append(rel / name)
    if not candidates:
        return None
    def score(p):
        parts = p.parts
        if len(parts) == 1:
            return 0
        if parts[-2].lower() == "www":
            return 1
        return 2 + len(parts)
    candidates.sort(key=score)
    return candidates[0]


def _extract_zip(path):
    tmp = tempfile.mkdtemp(prefix="html2r36s-")
    root = Path(tmp)
    with zipfile.ZipFile(path) as z:
        for member in z.infolist():
            dest = (root / member.filename).resolve()
            if not str(dest).startswith(str(root.resolve())):
                continue  # zip slip
            z.extract(member, root)
    # zip com uma única pasta dentro: usa ela como raiz
    entries = [p for p in root.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir() and not (root / "index.html").exists():
        if (entries[0] / "index.html").exists() or (entries[0] / "www").is_dir():
            return entries[0], tmp
    return root, tmp


_FONT_FACE_RE = re.compile(
    r"@font-face\s*\{([^}]*)\}", re.IGNORECASE | re.DOTALL)
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*['\"]?([^;'\"]+)", re.IGNORECASE)
_FONT_SRC_RE = re.compile(r"url\(\s*['\"]?([^'\")]+)", re.IGNORECASE)


def _parse_fonts(css_texts, css_base, game_root):
    fonts = {}
    for css, base in css_texts:
        for block in _FONT_FACE_RE.findall(css):
            fam = _FONT_FAMILY_RE.search(block)
            srcs = _FONT_SRC_RE.findall(block)
            if not fam or not srcs:
                continue
            for src in srcs:
                src = src.split("?")[0].split("#")[0]
                if src.startswith(("http://", "https://", "data:")):
                    continue
                if Path(src).suffix.lower() not in (".ttf", ".otf"):
                    continue
                candidate = (base / src)
                try:
                    rel = candidate.resolve().relative_to(game_root.resolve())
                except ValueError:
                    continue
                fonts[fam.group(1).strip()] = rel.as_posix()
                break
    return fonts


_ENGINE_HINTS = [
    ("rpgmaker-mv", ("rpg_core.js",)),
    ("rpgmaker-mz", ("rmmz_core.js",)),
    ("construct2", ("c2runtime.js",)),
    ("construct3", ("c3runtime.js", "scripts/c3runtime.js")),
    ("gdevelop", ("gdjs", "gdevelop")),
    ("phaser", ("phaser",)),
    ("pixi", ("pixi",)),
    ("three", ("three",)),
]


def analyze_game(source):
    """Analisa uma pasta, um .zip ou um .html e devolve um GameInfo."""
    source = Path(source).expanduser()
    if not source.exists():
        raise FileNotFoundError(f"Não encontrei: {source}")

    tmpdir = None
    single_html = None
    if source.is_file() and source.suffix.lower() == ".zip":
        root, tmpdir = _extract_zip(source)
    elif source.is_file() and source.suffix.lower() in (".html", ".htm"):
        root = source.parent
        single_html = source.name
    elif source.is_dir():
        root = source
    else:
        raise ValueError("Selecione uma pasta do jogo, um arquivo .zip ou um .html.")

    if single_html:
        index_rel = Path(single_html)
    else:
        index_rel = _find_index(root)
        if index_rel is None:
            raise ValueError(
                "Não achei nenhum index.html nessa pasta/zip. "
                "Selecione a pasta raiz do jogo HTML (a que contém o index.html).")

    game_dir = index_rel.parent.as_posix()
    if game_dir == ".":
        game_dir = ""
    index_path = root / index_rel
    html_text = index_path.read_text(encoding="utf-8", errors="replace")

    parser = _IndexParser()
    parser.feed(html_text)

    info = GameInfo(source=source, root=root, index_rel=index_rel.as_posix(),
                    game_dir=game_dir, single_file=bool(single_html),
                    _tmpdir=tmpdir)

    # package.json (nw.js / Electron / RPG Maker)
    pkg = {}
    for cand in (root / "package.json", index_path.parent / "package.json"):
        if cand.is_file():
            try:
                pkg = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
            except (ValueError, OSError):
                pkg = {}
            break
    if pkg.get("main") or pkg.get("window"):
        info.nwjs = True
        info.notes.append("package.json detectado: modo nw.js ligado "
                          "(require('fs'), process etc.).")

    title = parser.title.strip()
    if not title and isinstance(pkg.get("window"), dict):
        title = pkg["window"].get("title", "")
    if not title:
        title = pkg.get("name") or (source.stem if source.is_file() else source.name)
    info.title = safe_title(title)

    if parser.canvas:
        info.canvas_id = parser.canvas.get("id") or "canvas"
        for attr, field_name in (("width", "width"), ("height", "height")):
            try:
                value = int(float(parser.canvas.get(attr) or 0))
                if value > 0:
                    setattr(info, field_name, value)
            except ValueError:
                pass
    if isinstance(pkg.get("window"), dict):
        for attr in ("width", "height"):
            try:
                value = int(pkg["window"].get(attr) or 0)
                if value > 0:
                    setattr(info, attr, value)
            except (TypeError, ValueError):
                pass

    # scripts, na ordem do index.html
    inline_n = 0
    for kind, value in parser.scripts:
        if kind == "module":
            info.warnings.append(
                "Há <script type=\"module\">: o runtime pode não carregar "
                "módulos ES; se o jogo não abrir, gere uma build sem módulos.")
            continue
        if kind == "inline":
            name = f"__html2r36s_inline_{inline_n}.js"
            inline_n += 1
            info.inline_scripts[name] = value
            info.scripts.append(name)
            continue
        src = value.split("?")[0].split("#")[0]
        if src.startswith(("http://", "https://", "//")):
            info.warnings.append(f"Script externo ignorado (sem internet no R36S): {src}")
            continue
        rel = os.path.normpath(os.path.join(game_dir, src)).replace(os.sep, "/")
        # caminho relativo ao game_dir, como o quixjs espera
        rel_from_game = os.path.relpath(rel, game_dir or ".").replace(os.sep, "/")
        if not (root / rel).is_file():
            info.warnings.append(f"Script citado no index.html mas não encontrado: {src}")
            continue
        info.scripts.append(rel_from_game)

    if not info.scripts:
        info.warnings.append("Nenhum script encontrado no index.html — "
                             "o jogo pode estar incompleto.")
    if info.single_file and any(not s.startswith("__html2r36s_inline_")
                                for s in info.scripts):
        info.warnings.append(
            "Este .html referencia scripts externos que NÃO serão copiados "
            "no modo arquivo único — selecione a pasta do jogo.")

    # fontes @font-face
    css_texts = [(css, index_path.parent) for css in parser.inline_css]
    for href in parser.stylesheets:
        href = href.split("?")[0]
        if href.startswith(("http://", "https://", "//")):
            continue
        css_path = index_path.parent / href
        if css_path.is_file():
            css_texts.append((css_path.read_text(encoding="utf-8", errors="replace"),
                              css_path.parent))
    fonts = _parse_fonts(css_texts, index_path.parent, root / game_dir if game_dir else root)
    info.fonts = fonts

    info.elements = parser.elements

    # engine
    script_blob = " ".join(info.scripts).lower()
    for engine, hints in _ENGINE_HINTS:
        if any(h in script_blob for h in hints):
            info.engine = engine
            break
    if info.engine in ("rpgmaker-mv", "rpgmaker-mz"):
        info.nwjs = True
        if info.width == 640 and info.height == 480:
            info.width, info.height = (816, 624) if info.engine == "rpgmaker-mv" else (1280, 720)
        info.notes.append(f"{info.engine.upper()} detectado: resolução lógica "
                          f"{info.width}x{info.height} (a tela do R36S escala).")

    # inventário + varredura de compatibilidade
    total = 0
    count = 0
    scan_hits = {"fetch(": 0, "webgl2": 0, "wasm": 0}
    mouse_only_hint = False
    keyboard_hint = False
    gamepad_hint = False
    if info.single_file:
        info.notes.append(
            "Arquivo .html único: só ele será copiado para o port. Se o jogo "
            "tiver outros arquivos (scripts, imagens, sons), selecione a "
            "pasta do jogo em vez do .html.")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("__MACOSX", ".git")]
        for name in filenames:
            if info.single_file and Path(dirpath, name) != index_path:
                continue
            p = Path(dirpath) / name
            try:
                size = p.stat().st_size
            except OSError:
                continue
            count += 1
            total += size
            low = name.lower()
            if low.endswith(".wasm"):
                scan_hits["wasm"] += 1
            if low.endswith((".js", ".html", ".htm")) and size <= 4_000_000:
                try:
                    text = p.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if "fetch(" in text:
                    scan_hits["fetch("] += 1
                if "webgl2" in text.lower():
                    scan_hits["webgl2"] += 1
                if re.search(r"addEventListener\(['\"](mouse|touch|click|pointer)", text):
                    mouse_only_hint = True
                if re.search(r"addEventListener\(['\"]key(down|up|press)", text) or "keydown" in text:
                    keyboard_hint = True
                if "getGamepads" in text:
                    gamepad_hint = True
    info.file_count = count
    info.total_size = total

    if scan_hits["fetch("]:
        info.warnings.append(
            "O jogo usa fetch(): o runtime não implementa fetch (só arquivos "
            "locais via XMLHttpRequest). Assets carregados com fetch podem falhar.")
    if scan_hits["webgl2"]:
        info.warnings.append(
            "Há referência a WebGL2: o R36S/runtime só tem WebGL1 (OpenGL ES 2). "
            "Se o jogo exigir WebGL2, ele não vai abrir.")
    if scan_hits["wasm"]:
        info.warnings.append(
            "Há arquivos .wasm: WebAssembly pode não rodar no runtime; "
            "prefira a build JavaScript do jogo, se existir.")
    if mouse_only_hint and not keyboard_hint and not gamepad_hint:
        info.warnings.append(
            "O jogo parece usar só mouse/toque: o R36S não tem mouse nem tela "
            "de toque, então ele pode ficar injogável.")
    if gamepad_hint:
        info.notes.append("O jogo usa a Gamepad API: os botões do R36S devem "
                          "funcionar direto.")
    elif keyboard_hint:
        info.notes.append("O jogo usa teclado: o perfil de controles automático "
                          "traduz os botões do R36S para teclas.")
    if total > 250 * 1024 * 1024:
        info.warnings.append(
            f"Jogo grande ({human_size(total)}): o R36S tem 1 GB de RAM; "
            "jogos muito pesados podem fechar por falta de memória.")
    if info.width > 1280 or info.height > 720:
        info.notes.append(
            f"Resolução lógica alta ({info.width}x{info.height}) para a tela "
            "640x480: considere baixar para 640x480 ou 640x360.")

    return info


# ---------------------------------------------------------------------------
# Shim de controles: botões do R36S -> teclas (para jogos de teclado)
# ---------------------------------------------------------------------------

CONTROLS_JS = r"""// r36s-controls.js — gerado pelo HTML2R36S. Pode editar o mapeamento abaixo.
// Traduz o gamepad (mapeamento padrão) para eventos de teclado, para jogos
// HTML que só escutam o teclado. Jogos que usam a Gamepad API continuam
// recebendo o gamepad normalmente (este script não bloqueia nada).
(function () {
  "use strict";
  if (window.__r36sControls) return;
  window.__r36sControls = true;

  // índice do botão (standard mapping) -> tecla
  var BUTTON_KEYS = {
    0:  { key: " ",         code: "Space",      keyCode: 32 },  // A  -> Espaço
    1:  { key: "x",         code: "KeyX",       keyCode: 88 },  // B  -> X
    2:  { key: "z",         code: "KeyZ",       keyCode: 90 },  // X  -> Z
    3:  { key: "c",         code: "KeyC",       keyCode: 67 },  // Y  -> C
    4:  { key: "q",         code: "KeyQ",       keyCode: 81 },  // L1 -> Q
    5:  { key: "e",         code: "KeyE",       keyCode: 69 },  // R1 -> E
    6:  { key: "Shift",     code: "ShiftLeft",  keyCode: 16 },  // L2 -> Shift
    7:  { key: "Tab",       code: "Tab",        keyCode: 9 },   // R2 -> Tab
    8:  { key: "Escape",    code: "Escape",     keyCode: 27 },  // Select -> Esc
    9:  { key: "Enter",     code: "Enter",      keyCode: 13 },  // Start -> Enter
    12: { key: "ArrowUp",   code: "ArrowUp",    keyCode: 38 },  // D-pad cima
    13: { key: "ArrowDown", code: "ArrowDown",  keyCode: 40 },  // D-pad baixo
    14: { key: "ArrowLeft", code: "ArrowLeft",  keyCode: 37 },  // D-pad esquerda
    15: { key: "ArrowRight",code: "ArrowRight", keyCode: 39 }   // D-pad direita
  };
  // analógico esquerdo -> setas
  var AXIS_KEYS = {
    up:    BUTTON_KEYS[12], down: BUTTON_KEYS[13],
    left:  BUTTON_KEYS[14], right: BUTTON_KEYS[15]
  };
  var DEADZONE = 0.45;
  var state = {};   // code -> true enquanto pressionado

  function send(type, k) {
    var ev;
    try {
      ev = new KeyboardEvent(type, {
        key: k.key, code: k.code, keyCode: k.keyCode, which: k.keyCode,
        bubbles: true, cancelable: true
      });
    } catch (e) {
      ev = document.createEvent("Event");
      ev.initEvent(type, true, true);
      ev.key = k.key; ev.code = k.code; ev.keyCode = k.keyCode; ev.which = k.keyCode;
    }
    document.dispatchEvent(ev);
  }

  function setKey(k, down) {
    if (!!state[k.code] === down) return;
    state[k.code] = down;
    send(down ? "keydown" : "keyup", k);
    if (down && k.key.length === 1) send("keypress", k);
  }

  function poll() {
    var pads = (navigator.getGamepads && navigator.getGamepads()) || [];
    var pad = null;
    for (var i = 0; i < pads.length; i++) {
      if (pads[i] && pads[i].connected) { pad = pads[i]; break; }
    }
    if (pad) {
      for (var idx in BUTTON_KEYS) {
        var b = pad.buttons[idx];
        setKey(BUTTON_KEYS[idx], !!(b && (b.pressed || b.value > 0.5)));
      }
      var ax = pad.axes[0] || 0, ay = pad.axes[1] || 0;
      // só usa o analógico se o D-pad daquela direção não estiver ativo,
      // para não gerar keyup espúrio ao soltar um dos dois
      var dpad = function (i) { var b = pad.buttons[i]; return !!(b && b.pressed); };
      if (!dpad(14)) setKey(AXIS_KEYS.left, ax < -DEADZONE);
      if (!dpad(15)) setKey(AXIS_KEYS.right, ax > DEADZONE);
      if (!dpad(12)) setKey(AXIS_KEYS.up, ay < -DEADZONE);
      if (!dpad(13)) setKey(AXIS_KEYS.down, ay > DEADZONE);
    }
    requestAnimationFrame(poll);
  }
  requestAnimationFrame(poll);
})();
"""

# ---------------------------------------------------------------------------
# Runtime quixjs aarch64 (embutido no AppImage ou baixado na 1ª vez)
# ---------------------------------------------------------------------------

def assets_dir():
    env = os.environ.get("HTML2R36S_ASSETS")
    candidates = []
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve().parent
    candidates += [
        here / "assets",
        here.parent / "share" / "html2r36s" / "assets",
        here.parent.parent / "share" / "html2r36s" / "assets",
    ]
    for cand in candidates:
        if (cand / "runtime-aarch64" / "quixjs.aarch64").is_file():
            return cand
    return None


def _runtime_from_tarball(tar_path, dest):
    import tarfile
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path) as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 2:
                continue
            rel = Path(*parts[1:])  # tira a pasta quixjs-VERSION-linux-aarch64/
            target = dest / rel
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    # normaliza para o layout do port
    binary = dest / "quixjs"
    if binary.is_file():
        binary.rename(dest / "quixjs.aarch64")
    libs = dest / "libs"
    if libs.is_dir():
        libs.rename(dest / "libs.aarch64")
    (dest / "VERSION").write_text(QUIXJS_VERSION + "\n")
    return dest


def ensure_runtime(log=lambda msg: None):
    """Devolve a pasta com quixjs.aarch64, libs.aarch64/, fonts/, licenses/.

    O runtime embutido é copiado para o cache na primeira vez: dentro do
    AppImage ele fica num mount FUSE temporário (/tmp/.mount_*) que pode
    cair no meio da conversão (Erro 107, "ponto final de transporte não
    está conectado"). Com a cópia em ~/.cache isso não acontece; se a
    cópia falhar, baixa o runtime da release oficial.
    """
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "html2r36s"
    runtime = cache / f"runtime-aarch64-{QUIXJS_VERSION}"
    if (runtime / "quixjs.aarch64").is_file() and (runtime / "libs.aarch64").is_dir():
        return runtime
    assets = assets_dir()
    if assets:
        try:
            cache.mkdir(parents=True, exist_ok=True)
            tmp = cache / f".runtime-tmp-{os.getpid()}"
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.copytree(assets / "runtime-aarch64", tmp)
            shutil.rmtree(runtime, ignore_errors=True)
            tmp.rename(runtime)
            return runtime
        except OSError as exc:
            log(f"Não consegui copiar o runtime embutido ({exc}); "
                "tentando baixar…")
    log(f"Runtime quixjs não embutido; baixando a versão {QUIXJS_VERSION} (aarch64)…")
    cache.mkdir(parents=True, exist_ok=True)
    tar_path = cache / f"quixjs-{QUIXJS_VERSION}-linux-aarch64.tar.gz"
    req = urllib.request.Request(QUIXJS_URL, headers={"User-Agent": APP_NAME})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tar_path, "wb") as out:
        shutil.copyfileobj(resp, out)
    return _runtime_from_tarball(tar_path, runtime)


# ---------------------------------------------------------------------------
# Conversão: gera o .zip no formato PortMaster
# ---------------------------------------------------------------------------

@dataclass
class ConvertOptions:
    title: str = ""
    portname: str = ""
    width: int = 0
    height: int = 0
    fps: int = 60
    genre: str = "other"
    description: str = ""
    developer: str = ""
    porter: str = ""
    controls: str = "auto"       # auto | launcher | gamepad
    scaling: str = "sharp"       # sharp | smooth | pixel_perfect
    include_runtime: bool = True
    shrink_images: bool = True
    cover_image: str = ""


def _launcher_script(title, portname, index_rel):
    # Mesmo esqueleto dos ports quixjs oficiais do PortMaster.
    return f"""#!/bin/bash

XDG_DATA_HOME=${{XDG_DATA_HOME:-$HOME/.local/share}}

if [ -d "/opt/system/Tools/PortMaster/" ]; then
  controlfolder="/opt/system/Tools/PortMaster"
elif [ -d "/opt/tools/PortMaster/" ]; then
  controlfolder="/opt/tools/PortMaster"
elif [ -d "$XDG_DATA_HOME/PortMaster/" ]; then
  controlfolder="$XDG_DATA_HOME/PortMaster"
else
  controlfolder="/roms/ports/PortMaster"
fi

source $controlfolder/control.txt
[ -f "${{controlfolder}}/mod_${{CFW_NAME}}.txt" ] && source "${{controlfolder}}/mod_${{CFW_NAME}}.txt"
get_controls

# {title} — jogo HTML convertido pelo HTML2R36S (runtime quixjs)

GAMEDIR=/$directory/ports/{portname}
cd $GAMEDIR

> "$GAMEDIR/log.txt" && exec > >(tee "$GAMEDIR/log.txt") 2>&1

echo "{title}: quixjs $(cat VERSION 2>/dev/null) em quixjs.${{DEVICE_ARCH}} ($CFW_NAME)"
$controlfolder/device_info.txt 2> /dev/null
$ESUDO chmod +x "$GAMEDIR/quixjs.${{DEVICE_ARCH}}"

export QUIXJS_FONT="$GAMEDIR/fonts/DejaVuSans-Bold.ttf"
export LD_LIBRARY_PATH="$GAMEDIR/libs.${{DEVICE_ARCH}}:$LD_LIBRARY_PATH"

if [ ! -f "$GAMEDIR/gamedata/{index_rel}" ]; then
  pm_message "Arquivos do jogo nao encontrados em ports/{portname}/gamedata (veja README.md)"
  sleep 8
  pm_finish
  exit 1
fi

# O quixjs le o controle via SDL; o gptokeyb so fornece o atalho de saida
# (Select + Start).
export SDL_GAMECONTROLLERCONFIG="$sdl_controllerconfig"
export HOTKEY="${{HOTKEY:-guide}}"
if [ -n "$GPTOKEYB2" ]; then
  $GPTOKEYB2 "quixjs.${{DEVICE_ARCH}}" &
else
  $GPTOKEYB "quixjs.${{DEVICE_ARCH}}" &
fi

pm_platform_helper "$GAMEDIR/quixjs.${{DEVICE_ARCH}}"
./quixjs.${{DEVICE_ARCH}} --launcher -c port.toml

pm_finish
"""


def _port_toml(info, opts, title, portname):
    scripts = list(info.scripts)
    libs, includes, entry = [], [], ""
    if scripts:
        entry = scripts[-1]
        rest = scripts[:-1]
        # só os scripts iniciais de lib//libs/ viram "libs" (como no
        # --gen-config do quixjs); o resto mantém a ordem do index.html
        still_libs = True
        for s in rest:
            base = s.replace("\\", "/")
            is_lib = ("/lib/" in f"/{base}" or "/libs/" in f"/{base}"
                      or base.startswith(("lib/", "libs/")))
            if still_libs and is_lib:
                libs.append(s)
            else:
                still_libs = False
                includes.append(s)
    if opts.controls == "auto":
        # shim antes de todos os scripts do jogo
        shim = "../r36s-controls.js" if not info.game_dir else \
            "../" * (info.game_dir.count("/") + 1) + "r36s-controls.js"
        includes = [shim] + includes
        if not entry:
            entry = shim
            includes = includes[1:]

    lines = [
        f"# port.toml de {title} — gerado pelo HTML2R36S {APP_VERSION}",
        "# Descreve o jogo para o runtime quixjs. Pode editar à mão.",
        "",
        "[engine]",
        f"name = {toml_str(info.engine)}",
        f"nwjs = {'true' if info.nwjs else 'false'}",
        f"fps = {opts.fps}",
        f"scaling = {toml_str(opts.scaling)}",
        "js_memory = 128        # o R36S tem 1 GB de RAM",
        "low_memory_mb = 96",
        "texture_budget = 64",
    ]
    if info.canvas_id and info.canvas_id != "canvas":
        lines.append(f"canvas_id = {toml_str(info.canvas_id)}")
    lines += [
        "",
        "[game]",
        f"title = {toml_str(title)}",
        'version = "1.0.0"',
        f"id = {toml_str(portname)}",
        'rom = "gamedata"',
        f"game_dir = {toml_str(info.game_dir)}",
        'language = "pt-BR"',
        f"width = {opts.width}",
        f"height = {opts.height}",
    ]
    if opts.shrink_images:
        lines += [
            'image_scale = "auto"   # imagens grandes reduzidas p/ caber na tela/RAM',
            'image_scale_dirs = [""]',
            "image_scale_min = 512",
        ]
    if opts.developer:
        lines.append(f"developer = {toml_str(opts.developer)}")
        lines.append(f"publisher = {toml_str(opts.developer)}")
    lines.append(f"genres = {toml_list([opts.genre])}")
    if opts.description:
        lines.append(f"desc = {toml_str(opts.description)}")

    lines += ["", "[scripts]",
              f"libs = {toml_list(libs)}",
              f"includes = {toml_list(includes)}",
              f"entry = {toml_str(entry)}"]

    if info.fonts:
        lines += ["", "[fonts]"]
        for family, path in sorted(info.fonts.items()):
            lines.append(f"{toml_str(family)} = {toml_str(path)}")

    lines += [
        "",
        "[saves]",
        'dir = "save"                       # gamedata/save/',
        'files = ["localstorage.json", "*.rpgsave", "*.rmmzsave"]',
        'local_storage = "localstorage.json"  # localStorage salvo em disco',
        "",
        "[controls]",
        "gamepad = true",
        "vibration = true",
    ]
    if opts.controls == "launcher":
        lines += [
            "",
            "# Ações que apertam teclas; associe os botões em Controls no menu",
            "# inicial do jogo (primeira vez). Máximo de 8 ações.",
            "[controls.keys]",
            '"Cima" = "ArrowUp"',
            '"Baixo" = "ArrowDown"',
            '"Esquerda" = "ArrowLeft"',
            '"Direita" = "ArrowRight"',
            '"Confirmar" = "Enter"',
            '"Cancelar" = "Escape"',
            '"Acao Z" = "Z"',
            '"Acao X" = "X"',
        ]
    if info.elements:
        lines += ["", "[html]", "elements = ["]
        for el in info.elements:
            parts = [f'tag = {toml_str(el["tag"])}', f'id = {toml_str(el["id"])}']
            if el.get("type"):
                parts.append(f'type = {toml_str(el["type"])}')
            lines.append("  { " + ", ".join(parts) + " },")
        lines.append("]")
    lines.append("")
    return "\n".join(lines)


def _port_json(title, portname, opts, cover_name):
    return json.dumps({
        "version": 4,
        "name": f"{portname}.zip",
        "items": [f"{title}.sh", portname],
        "items_opt": [],
        "attr": {
            "title": title,
            "porter": [opts.porter or "HTML2R36S"],
            "desc": opts.description or f"{title} (jogo HTML5) para o R36S.",
            "desc_md": None,
            "inst": "Pronto para jogar: o jogo já vai dentro do port. "
                    "Instale pelo PortMaster (pasta autoinstall).",
            "inst_md": None,
            "genres": [opts.genre],
            "image": {
                "screenshot": "screenshot.png",
                "covers": [cover_name],
                "thumbnail": None,
                "video": None,
            },
            "rtr": True,
            "exp": False,
            "runtime": None,
            "store": [],
            "availability": "full",
            "reqs": [],
            "arch": ["aarch64"],
            "min_glibc": "2.28",
        },
    }, ensure_ascii=False, indent=2) + "\n"


def _gameinfo_xml(title, portname, opts, cover_name):
    genre = opts.genre.replace("casino/card", "Casino").title()
    return f"""<?xml version="1.0" encoding="utf-8"?>
<gameList>
  <game>
    <path>./{xml_escape(title)}.sh</path>
    <name>{xml_escape(title)}</name>
    <desc>{xml_escape(opts.description or (title + ' (jogo HTML5) para o R36S.'))}</desc>
    <developer>{xml_escape(opts.developer or 'Desconhecido')}</developer>
    <publisher>{xml_escape(opts.developer or 'Desconhecido')}</publisher>
    <genre>{xml_escape(genre)}</genre>
    <image>./{portname}/{cover_name}</image>
    <thumbnail>./{portname}/screenshot.png</thumbnail>
  </game>
</gameList>
"""


def _readme_md(info, opts, title, portname):
    controls_txt = {
        "auto": """| Botão | Tecla enviada |
|---|---|
| D-pad / analógico esquerdo | Setas do teclado |
| A | Espaço |
| B | X |
| X | Z |
| Y | C |
| L1 / R1 | Q / E |
| L2 / R2 | Shift / Tab |
| Start | Enter |
| Select | Esc |

O mapeamento fica em `r36s-controls.js`, dentro da pasta do port — edite se
o jogo usar outras teclas. Jogos com suporte à Gamepad API também recebem
os botões diretamente.""",
        "launcher": """Na primeira vez, abra **Controls** no menu inicial do jogo e associe um
botão para cada ação (Cima, Baixo, Esquerda, Direita, Confirmar, Cancelar,
Ação Z, Ação X). Fica salvo para as próximas vezes.""",
        "gamepad": """O jogo usa a Gamepad API: os botões do R36S funcionam diretamente, no
mapeamento padrão (A/B/X/Y, D-pad, analógicos, L1/R1/L2/R2, Start/Select).""",
    }[opts.controls]
    warnings = ""
    if info.warnings:
        warnings = "\n## Avisos de compatibilidade\n\n" + "\n".join(
            f"- {w}" for w in info.warnings) + "\n"
    return f"""# {title}

Jogo HTML5 convertido para o R36S com o HTML2R36S. Roda pelo runtime
[quixjs]({QUIXJS_SOURCE}) (JavaScriptCore + SDL2 + OpenGL ES 2, sem
navegador), no formato de port do PortMaster.

## Como instalar

1. Copie o arquivo `{portname}.zip` (sem extrair) para a pasta
   `autoinstall` do PortMaster no cartão SD:
   - **ArkOS / dArkOS:** `roms/tools/PortMaster/autoinstall/`
   - **ROCKNIX / AmberELEC:** `roms/ports/PortMaster/autoinstall/`
2. Abra o **PortMaster** no R36S: ele instala o port sozinho.
3. Reinicie o aparelho (ou atualize a lista de jogos) e abra
   **{title}** no menu **Ports**.

Alternativa manual: extraia o zip direto na pasta `ports/` do cartão
(`{title}.sh` e a pasta `{portname}/` lado a lado).

## Controles

{controls_txt}

- **Select + Start:** sair do jogo.
- **Select + R2:** voltar ao menu inicial do port.
- **Select + R1:** captura de tela (pasta `screenshots/` do port).
- **Select + L1:** lupa (útil para texto pequeno).

## Saves

Ficam em `ports/{portname}/gamedata/save/` (incluindo o `localStorage`
do jogo, em `localstorage.json`). Faça backup dessa pasta ao trocar de
cartão ou atualizar o port.

## Problemas

- Tela preta ou o jogo fecha: veja `ports/{portname}/log.txt`.
- O runtime não é um navegador completo: `fetch()`, WebGL2, mouse/toque
  e alguns formatos de áudio/vídeo não funcionam. Canvas 2D, WebGL1,
  WebAudio (ogg/mp3/wav), Gamepad API e `localStorage` funcionam.
{warnings}
## Créditos

- Runtime quixjs {QUIXJS_VERSION} (GPL-3.0), de lowlevel-1989:
  {QUIXJS_SOURCE} — licenças em `licenses/`.
- Port gerado pelo HTML2R36S {APP_VERSION}.
"""


def convert(info, opts, out_zip, log=lambda msg: None):
    """Gera o zip do port. Devolve o caminho do zip."""
    title = safe_title(opts.title or info.title)
    portname = slugify(opts.portname or title)
    if not opts.width:
        opts.width = info.width
    if not opts.height:
        opts.height = info.height
    opts.fps = 30 if opts.fps not in (30, 60) else opts.fps
    if opts.genre not in GENRES:
        opts.genre = "other"
    out_zip = Path(out_zip).expanduser()
    if out_zip.suffix.lower() != ".zip":
        out_zip = out_zip.with_suffix(".zip")
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    log(f"Convertendo '{title}' -> port '{portname}' "
        f"({opts.width}x{opts.height}, {opts.fps} fps, controles: {opts.controls})")

    runtime = ensure_runtime(log) if opts.include_runtime else None

    with tempfile.TemporaryDirectory(prefix="html2r36s-port-") as tmp:
        stage = Path(tmp)
        port_dir = stage / portname
        gamedata = port_dir / "gamedata"
        gamedata.mkdir(parents=True)

        # arquivos do jogo (sem lixo de sistema/VCS)
        skip_dirs = {"__MACOSX", ".git", "node_modules"}
        copied = 0
        for dirpath, dirnames, filenames in os.walk(info.root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            rel_dir = Path(dirpath).relative_to(info.root)
            for name in filenames:
                if name in (".DS_Store", "Thumbs.db"):
                    continue
                src = Path(dirpath) / name
                if info.single_file and src != info.root / info.index_rel:
                    continue
                dest = gamedata / rel_dir / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                copied += 1
        log(f"Jogo copiado: {copied} arquivos ({human_size(info.total_size)}).")

        # scripts inline extraídos do index.html
        for name, code in info.inline_scripts.items():
            dest = gamedata / info.game_dir / name if info.game_dir else gamedata / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(code + "\n", encoding="utf-8")

        (gamedata / "save").mkdir(exist_ok=True)
        (gamedata / "save" / ".gitkeep").write_text(
            "Pasta de saves (localStorage e arquivos do jogo).\n", encoding="utf-8")

        if opts.controls == "auto":
            (port_dir / "r36s-controls.js").write_text(CONTROLS_JS, encoding="utf-8")

        # runtime quixjs aarch64
        if runtime:
            shutil.copy2(runtime / "quixjs.aarch64", port_dir / "quixjs.aarch64")
            os.chmod(port_dir / "quixjs.aarch64", 0o755)
            for sub in ("libs.aarch64", "fonts", "licenses"):
                src = runtime / sub
                if src.is_dir():
                    shutil.copytree(src, port_dir / sub)
            version_file = runtime / "VERSION"
            (port_dir / "VERSION").write_text(
                version_file.read_text() if version_file.is_file()
                else QUIXJS_VERSION + "\n")
            log(f"Runtime quixjs {QUIXJS_VERSION} (aarch64) embutido.")
        else:
            (port_dir / "VERSION").write_text(QUIXJS_VERSION + "\n")
            log("AVISO: port gerado SEM o runtime; copie quixjs.aarch64, "
                "libs.aarch64/, fonts/ e licenses/ para a pasta do port.")

        # capa / screenshot
        cover_name = "cover.png"
        cover_src = Path(opts.cover_image).expanduser() if opts.cover_image else None
        if cover_src and cover_src.is_file() and \
                cover_src.suffix.lower() in (".png", ".jpg", ".jpeg"):
            cover_name = "cover" + cover_src.suffix.lower().replace(".jpeg", ".jpg")
            shutil.copy2(cover_src, port_dir / cover_name)
            shutil.copy2(cover_src, port_dir / "screenshot.png")
        else:
            write_png_placeholder(port_dir / "screenshot.png", title)
            shutil.copy2(port_dir / "screenshot.png", port_dir / cover_name)

        (port_dir / "port.toml").write_text(
            _port_toml(info, opts, title, portname), encoding="utf-8")
        (port_dir / "port.json").write_text(
            _port_json(title, portname, opts, cover_name), encoding="utf-8")
        (port_dir / "gameinfo.xml").write_text(
            _gameinfo_xml(title, portname, opts, cover_name), encoding="utf-8")
        (port_dir / "README.md").write_text(
            _readme_md(info, opts, title, portname), encoding="utf-8")

        launcher = stage / f"{title}.sh"
        launcher.write_text(
            _launcher_script(title, portname, info.index_rel),
            encoding="utf-8", newline="\n")
        os.chmod(launcher, 0o755)

        # zip final, preservando o bit executável
        if out_zip.exists():
            out_zip.unlink()
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6) as z:
            for path in sorted(stage.rglob("*")):
                if path.is_dir():
                    continue
                arc = path.relative_to(stage).as_posix()
                zi = zipfile.ZipInfo(arc)
                zi.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o755 if os.access(path, os.X_OK) else 0o644
                zi.external_attr = mode << 16
                z.writestr(zi, path.read_bytes())

    log(f"Pronto: {out_zip} ({human_size(out_zip.stat().st_size)})")
    log("Instale copiando o zip para a pasta autoinstall do PortMaster "
        "no cartão do R36S e abrindo o PortMaster.")
    return out_zip


def describe(info):
    lines = [
        f"Título detectado: {info.title}",
        f"Engine: {info.engine}" + (" (nw.js)" if info.nwjs else ""),
        f"Resolução lógica: {info.width}x{info.height}  |  canvas: #{info.canvas_id}",
        f"Arquivos: {info.file_count} ({human_size(info.total_size)})  |  "
        f"scripts: {len(info.scripts)}",
    ]
    for note in info.notes:
        lines.append(f"• {note}")
    for warning in info.warnings:
        lines.append(f"⚠ {warning}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------

def run_cli(argv):
    parser = argparse.ArgumentParser(
        prog="html2r36s",
        description="Converte um jogo HTML5 para o formato PortMaster do R36S "
                    "(.zip instalável pelo autoinstall). Sem argumentos, abre "
                    "a interface gráfica.")
    parser.add_argument("entrada", nargs="?",
                        help="pasta do jogo, arquivo .zip ou .html")
    parser.add_argument("-o", "--saida", help="zip de saída (padrão: <port>.zip)")
    parser.add_argument("--title", default="", help="título do jogo")
    parser.add_argument("--portname", default="", help="nome interno do port (minúsculas)")
    parser.add_argument("--width", type=int, default=0)
    parser.add_argument("--height", type=int, default=0)
    parser.add_argument("--fps", type=int, choices=(30, 60), default=60)
    parser.add_argument("--genre", default="other", choices=GENRES)
    parser.add_argument("--description", default="")
    parser.add_argument("--developer", default="")
    parser.add_argument("--controls", default="auto",
                        choices=("auto", "launcher", "gamepad"),
                        help="auto = botões viram teclas; launcher = mapear no "
                             "menu do jogo; gamepad = Gamepad API direto")
    parser.add_argument("--scaling", default="sharp",
                        choices=("sharp", "smooth", "pixel_perfect"))
    parser.add_argument("--cover", default="", help="imagem de capa (png/jpg)")
    parser.add_argument("--no-runtime", action="store_true",
                        help="não embutir o runtime quixjs no port")
    parser.add_argument("--no-shrink-images", action="store_true")
    parser.add_argument("--analyze-only", action="store_true",
                        help="só analisa e mostra o relatório")
    parser.add_argument("--version", action="version",
                        version=f"{APP_NAME} {APP_VERSION} (quixjs {QUIXJS_VERSION})")
    args = parser.parse_args(argv)

    if not args.entrada:
        return run_gui()

    info = analyze_game(args.entrada)
    print(describe(info))
    if args.analyze_only:
        return 0
    opts = ConvertOptions(
        title=args.title, portname=args.portname, width=args.width,
        height=args.height, fps=args.fps, genre=args.genre,
        description=args.description, developer=args.developer,
        controls=args.controls, scaling=args.scaling,
        include_runtime=not args.no_runtime,
        shrink_images=not args.no_shrink_images, cover_image=args.cover)
    out = args.saida or f"{slugify(args.title or info.title)}.zip"
    convert(info, opts, out, log=print)
    return 0


# ---------------------------------------------------------------------------
# Interface gráfica (GTK4 via PyGObject)
# ---------------------------------------------------------------------------

def run_gui():
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, Gio, GLib, Gtk
    except (ImportError, ValueError) as exc:
        print(f"GTK4 não disponível ({exc}). Instale python3-gi e "
              "gir1.2-gtk-4.0, ou use a linha de comando (veja --help).",
              file=sys.stderr)
        return 2
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("Sem ambiente gráfico; use a linha de comando (veja --help).",
              file=sys.stderr)
        return 2

    import threading

    state = {"info": None, "busy": False}

    app = Gtk.Application(application_id="br.html2r36s.HTML2R36S")

    def build_window():
        window = Gtk.ApplicationWindow(application=app)
        window.set_title(f"{APP_NAME} — Jogos HTML para o R36S")
        window.set_default_size(780, 800)

        header = Gtk.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        title_label = Gtk.Label(label=f"<b>{APP_NAME}</b>", use_markup=True)
        subtitle_label = Gtk.Label(
            label="Jogos HTML5 → ports do PortMaster para o R36S")
        subtitle_label.add_css_class("dim-label")
        title_box.append(title_label)
        title_box.append(subtitle_label)
        header.set_title_widget(title_box)
        window.set_titlebar(header)

        css = Gtk.CssProvider()
        css.load_from_data(b"""
            .section-title { font-weight: bold; font-size: 1.05em;
                             margin-top: 6px; }
            .convert-button { padding: 10px; font-weight: bold; }
            textview.log { font-family: monospace; font-size: 0.92em; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root_box.set_margin_top(14)
        root_box.set_margin_bottom(14)
        root_box.set_margin_start(16)
        root_box.set_margin_end(16)
        scrolled.set_child(root_box)
        window.set_child(scrolled)

        def section(text):
            label = Gtk.Label(label=text, xalign=0)
            label.add_css_class("section-title")
            root_box.append(label)
            return label

        def entry_row(placeholder=""):
            entry = Gtk.Entry()
            entry.set_placeholder_text(placeholder)
            entry.set_hexpand(True)
            return entry

        # --- log (definido cedo: usado por tudo) ---
        log_view = Gtk.TextView()
        log_view.set_editable(False)
        log_view.set_cursor_visible(False)
        log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        log_view.add_css_class("log")
        log_buffer = log_view.get_buffer()

        def log(msg):
            def append():
                end = log_buffer.get_end_iter()
                log_buffer.insert(end, str(msg) + "\n")
                mark = log_buffer.create_mark(None, log_buffer.get_end_iter(),
                                              False)
                log_view.scroll_mark_onscreen(mark)
                log_buffer.delete_mark(mark)
                return False
            GLib.idle_add(append)

        def show_error(message):
            log(f"Erro: {message}")
            try:
                dialog = Gtk.AlertDialog(message=str(message))
                dialog.show(window)
            except Exception:  # noqa: BLE001 - versões antigas do GTK4
                pass

        # --- 1. origem ---
        section("1. Selecione o jogo HTML (pasta, .zip do itch.io ou .html único)")
        source_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        source_entry = entry_row("Caminho da pasta, do .zip ou do .html")
        folder_btn = Gtk.Button(label="Pasta…")
        file_btn = Gtk.Button(label="Arquivo…")
        source_row.append(source_entry)
        source_row.append(folder_btn)
        source_row.append(file_btn)
        root_box.append(source_row)
        hint = Gtk.Label(
            label="Dica: você também pode arrastar a pasta/zip do jogo para esta janela.",
            xalign=0)
        hint.add_css_class("dim-label")
        root_box.append(hint)

        # --- 2. dados do port ---
        section("2. Ajuste os dados do port")
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        grid.set_column_homogeneous(False)
        root_box.append(grid)

        def grid_field(row, col, label_text, widget):
            label = Gtk.Label(label=label_text, xalign=1)
            grid.attach(label, col, row, 1, 1)
            widget.set_hexpand(True)
            grid.attach(widget, col + 1, row, 1, 1)
            return widget

        title_entry = grid_field(0, 0, "Título:", entry_row("Nome do jogo"))
        portname_entry = grid_field(0, 2, "Nome do port:",
                                    entry_row("minúsculas, sem espaços"))

        def spin(value, low, high):
            adj = Gtk.Adjustment(value=value, lower=low, upper=high,
                                 step_increment=1, page_increment=10)
            return Gtk.SpinButton(adjustment=adj, numeric=True)

        width_spin = grid_field(1, 0, "Largura:", spin(640, 64, 3840))
        height_spin = grid_field(1, 2, "Altura:", spin(480, 64, 2160))

        fps_drop = Gtk.DropDown(model=Gtk.StringList.new(["60", "30"]))
        grid_field(2, 0, "FPS:", fps_drop)
        genre_drop = Gtk.DropDown(model=Gtk.StringList.new(GENRES))
        genre_drop.set_selected(GENRES.index("other"))
        grid_field(2, 2, "Gênero:", genre_drop)

        desc_entry = grid_field(3, 0, "Descrição:", entry_row("Opcional"))
        dev_entry = grid_field(3, 2, "Desenvolvedor:", entry_row("Opcional"))

        controls_drop = Gtk.DropDown(model=Gtk.StringList.new([
            "Automático: botões viram teclas (recomendado)",
            "Mapear botões no menu do jogo",
            "Gamepad API direto (jogo já suporta controle)",
        ]))
        grid_field(4, 0, "Controles:", controls_drop)
        grid.attach(Gtk.Label(label=""), 2, 4, 2, 1)

        scaling_drop = Gtk.DropDown(model=Gtk.StringList.new([
            "sharp (pixel art nítida)",
            "smooth (suave)",
            "pixel_perfect (múltiplos inteiros)",
        ]))
        grid_field(5, 0, "Escala da imagem:", scaling_drop)

        runtime_check = Gtk.CheckButton(
            label="Embutir runtime quixjs (aarch64)", active=True)
        grid.attach(runtime_check, 2, 5, 2, 1)
        shrink_check = Gtk.CheckButton(
            label="Reduzir imagens grandes (economiza RAM do R36S)",
            active=True)
        grid.attach(shrink_check, 1, 6, 3, 1)

        cover_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cover_label = Gtk.Label(label="Capa (opcional):", xalign=1)
        cover_entry = entry_row("Imagem png/jpg para capa e screenshot")
        cover_btn = Gtk.Button(label="Imagem…")
        cover_row.append(cover_label)
        cover_row.append(cover_entry)
        cover_row.append(cover_btn)
        root_box.append(cover_row)

        # --- 3. saída ---
        section("3. Salve o port (.zip do PortMaster)")
        out_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        out_entry = entry_row("Onde salvar o .zip do port")
        save_btn = Gtk.Button(label="Salvar como…")
        out_row.append(out_entry)
        out_row.append(save_btn)
        root_box.append(out_row)

        progress = Gtk.ProgressBar()
        progress.set_show_text(False)
        root_box.append(progress)

        convert_btn = Gtk.Button(label="Converter para o R36S")
        convert_btn.add_css_class("suggested-action")
        convert_btn.add_css_class("convert-button")
        root_box.append(convert_btn)

        log_scrolled = Gtk.ScrolledWindow()
        log_scrolled.set_min_content_height(170)
        log_scrolled.set_vexpand(True)
        log_scrolled.set_child(log_view)
        log_scrolled.add_css_class("card")
        root_box.append(log_scrolled)

        # --- análise ---
        def apply_info(info):
            state["info"] = info
            title_entry.set_text(info.title)
            portname_entry.set_text(info.portname)
            width_spin.set_value(info.width)
            height_spin.set_value(info.height)
            out_entry.set_text(str(Path.home() / f"{info.portname}.zip"))
            log(describe(info))
            log("—")
            return False

        def analyze(path):
            if not path:
                return
            source_entry.set_text(str(path))

            def work():
                try:
                    info = analyze_game(path)
                except Exception as exc:  # noqa: BLE001
                    GLib.idle_add(show_error, str(exc))
                    return
                GLib.idle_add(apply_info, info)

            threading.Thread(target=work, daemon=True).start()

        def file_filter(name, patterns):
            f = Gtk.FileFilter()
            f.set_name(name)
            for pattern in patterns:
                f.add_pattern(pattern)
            return f

        def on_folder_clicked(_btn):
            dialog = Gtk.FileDialog(title="Pasta do jogo HTML", modal=True)
            dialog.select_folder(
                window, None,
                lambda d, r: _folder_done(d, r))

        def _folder_done(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder and folder.get_path():
                analyze(folder.get_path())

        def on_file_clicked(_btn):
            dialog = Gtk.FileDialog(title="Jogo HTML (.zip ou .html)",
                                    modal=True)
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(file_filter("Jogos HTML",
                                       ["*.zip", "*.html", "*.htm"]))
            filters.append(file_filter("Todos os arquivos", ["*"]))
            dialog.set_filters(filters)
            dialog.open(window, None, lambda d, r: _file_done(d, r))

        def _file_done(dialog, result):
            try:
                chosen = dialog.open_finish(result)
            except GLib.Error:
                return
            if chosen and chosen.get_path():
                analyze(chosen.get_path())

        def on_cover_clicked(_btn):
            dialog = Gtk.FileDialog(title="Imagem de capa", modal=True)
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(file_filter("Imagens", ["*.png", "*.jpg", "*.jpeg"]))
            dialog.set_filters(filters)
            dialog.open(window, None, lambda d, r: _cover_done(d, r))

        def _cover_done(dialog, result):
            try:
                chosen = dialog.open_finish(result)
            except GLib.Error:
                return
            if chosen and chosen.get_path():
                cover_entry.set_text(chosen.get_path())

        def on_save_clicked(_btn):
            dialog = Gtk.FileDialog(title="Salvar port do PortMaster",
                                    modal=True)
            name = portname_entry.get_text().strip() or "meujogo"
            dialog.set_initial_name(f"{slugify(name)}.zip")
            dialog.set_initial_folder(
                Gio.File.new_for_path(str(Path.home())))
            dialog.save(window, None, lambda d, r: _save_done(d, r))

        def _save_done(dialog, result):
            try:
                chosen = dialog.save_finish(result)
            except GLib.Error:
                return
            if chosen and chosen.get_path():
                out_entry.set_text(chosen.get_path())

        folder_btn.connect("clicked", on_folder_clicked)
        file_btn.connect("clicked", on_file_clicked)
        cover_btn.connect("clicked", on_cover_clicked)
        save_btn.connect("clicked", on_save_clicked)
        source_entry.connect(
            "activate", lambda e: analyze(e.get_text().strip()))

        # arrastar e soltar pasta/zip/html na janela
        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)

        def on_drop(_target, value, _x, _y):
            if isinstance(value, Gio.File) and value.get_path():
                analyze(value.get_path())
                return True
            return False

        drop.connect("drop", on_drop)
        window.add_controller(drop)

        # --- conversão ---
        def pulse():
            if state["busy"]:
                progress.pulse()
                return True
            progress.set_fraction(0)
            return False

        def on_convert_clicked(_btn):
            if state["busy"]:
                return
            info = state["info"]
            if info is None:
                path = source_entry.get_text().strip()
                if path:
                    analyze(path)
                    log("Analisando o jogo… clique em Converter de novo "
                        "quando o relatório aparecer.")
                else:
                    show_error("Selecione primeiro o jogo HTML.")
                return
            out = out_entry.get_text().strip()
            if not out:
                show_error("Escolha onde salvar o .zip do port.")
                return
            controls = ["auto", "launcher", "gamepad"][controls_drop.get_selected()]
            scaling = ["sharp", "smooth",
                       "pixel_perfect"][scaling_drop.get_selected()]
            opts = ConvertOptions(
                title=title_entry.get_text(),
                portname=portname_entry.get_text(),
                width=int(width_spin.get_value()),
                height=int(height_spin.get_value()),
                fps=int(["60", "30"][fps_drop.get_selected()]),
                genre=GENRES[genre_drop.get_selected()],
                description=desc_entry.get_text(),
                developer=dev_entry.get_text(),
                controls=controls, scaling=scaling,
                include_runtime=runtime_check.get_active(),
                shrink_images=shrink_check.get_active(),
                cover_image=cover_entry.get_text())
            state["busy"] = True
            convert_btn.set_sensitive(False)
            GLib.timeout_add(120, pulse)

            def finish(ok, message):
                state["busy"] = False
                convert_btn.set_sensitive(True)
                progress.set_fraction(1.0 if ok else 0)
                if ok:
                    log(f"✔ Port criado: {message}")
                    log("Copie o zip para a pasta autoinstall do PortMaster "
                        "no cartão do R36S (ArkOS: "
                        "roms/tools/PortMaster/autoinstall/; "
                        "ROCKNIX/AmberELEC: "
                        "roms/ports/PortMaster/autoinstall/), abra o "
                        "PortMaster e depois reinicie o aparelho.")
                else:
                    show_error(message)
                return False

            def work():
                try:
                    result = convert(info, opts, out, log=log)
                except Exception as exc:  # noqa: BLE001
                    GLib.idle_add(finish, False, str(exc))
                else:
                    GLib.idle_add(finish, True, str(result))

            threading.Thread(target=work, daemon=True).start()

        convert_btn.connect("clicked", on_convert_clicked)

        log(f"{APP_NAME} {APP_VERSION} — converte jogos HTML5 para ports do "
            f"PortMaster do R36S (runtime quixjs {QUIXJS_VERSION}, aarch64).")
        log("Selecione a pasta/zip do jogo para começar.")
        return window

    def on_activate(application):
        window = application.get_active_window()
        if window is None:
            window = build_window()
        window.present()

    app.connect("activate", on_activate)
    return app.run([])


def main():
    try:
        return run_cli(sys.argv[1:])
    except (FileNotFoundError, ValueError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
