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
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

APP_NAME = "HTML2R36S"
APP_VERSION = "1.3.0"
QUIXJS_VERSION = "0.7.0"
QUIXJS_URL = (
    "https://github.com/lowlevel-1989/quixjs/releases/download/"
    f"{QUIXJS_VERSION}/quixjs-{QUIXJS_VERSION}-linux-aarch64.tar.gz"
)
QUIXJS_SOURCE = "https://github.com/lowlevel-1989/quixjs"

# Limites anti zip-bomb na extração (zip do jogo e tar do runtime) e na
# cópia do jogo para o port. Generosos para jogos HTML — o R36S tem 1 GB
# de RAM e o relatório já avisa acima de 250 MB — mas impedem um arquivo
# malicioso/corrompido de encher o disco ou a RAM (mobile) ao extrair.
MAX_EXTRACT_BYTES = 2 * 1024 ** 3      # 2 GiB descomprimidos no total
MAX_EXTRACT_ENTRIES = 50_000           # nº máximo de entradas no arquivo

GENRES = [
    "action", "adventure", "arcade", "casino/card", "fps", "platformer",
    "puzzle", "racing", "rhythm", "rpg", "simulation", "sports",
    "strategy", "visual novel", "other",
]

# ---------------------------------------------------------------------------
# Internacionalização: inglês é o padrão; português com --lang pt / seletor
# ---------------------------------------------------------------------------

LANG = "en"


def set_lang(lang):
    global LANG
    LANG = "pt" if str(lang or "").lower().startswith("pt") else "en"
    return LANG


def tr(key, **kwargs):
    text = TR[LANG].get(key) or TR["en"][key]
    return text.format(**kwargs) if kwargs else text


GENRE_LABELS = {
    "en": {g: g for g in GENRES},
    "pt": {
        "action": "ação", "adventure": "aventura", "arcade": "arcade",
        "casino/card": "cassino/cartas", "fps": "fps",
        "platformer": "plataforma", "puzzle": "quebra-cabeça",
        "racing": "corrida", "rhythm": "ritmo", "rpg": "rpg",
        "simulation": "simulação", "sports": "esportes",
        "strategy": "estratégia", "visual novel": "visual novel",
        "other": "outro",
    },
}

TR = {
    "en": {
        "my_game": "My Game",
        "mygame_slug": "mygame",
        "not_found": "Not found: {path}",
        "select_input": "Select a game folder, a .zip file or an .html file.",
        "bad_zip": "That .zip file is corrupt or not a zip at all.",
        "no_index": "No index.html found in that folder/zip. Select the "
                    "game's root folder (the one containing index.html).",
        "nwjs_note": "package.json detected: nw.js mode on "
                     "(require('fs'), process etc.).",
        "module_warn": "There is a <script type=\"module\">: the runtime "
                       "may not load ES modules; if the game does not "
                       "start, make a build without modules.",
        "external_script": "External script ignored (no internet on the "
                           "R36S): {src}",
        "script_missing": "Script referenced in index.html but not "
                          "found: {src}",
        "no_scripts": "No scripts found in index.html — the game may be "
                      "incomplete.",
        "single_external_warn": "This .html references external scripts "
                                "that will NOT be copied in single-file "
                                "mode — select the game folder instead.",
        "single_note": "Single .html file: only it will be copied into "
                       "the port. If the game has other files (scripts, "
                       "images, sounds), select the game folder instead "
                       "of the .html.",
        "rpgmaker_note": "{engine} detected: logical resolution "
                         "{width}x{height} (the R36S screen scales it).",
        "fetch_warn": "The game uses fetch(): the runtime does not "
                      "implement fetch (local files only, via "
                      "XMLHttpRequest). Assets loaded with fetch may fail.",
        "webgl2_warn": "There is a reference to WebGL2: the R36S/runtime "
                       "only has WebGL1 (OpenGL ES 2). If the game "
                       "requires WebGL2, it will not start.",
        "wasm_warn": "There are .wasm files: WebAssembly may not run on "
                     "the runtime; prefer the JavaScript build of the "
                     "game, if one exists.",
        "mouse_warn": "The game seems to use only mouse/touch: the R36S "
                      "has neither mouse nor touchscreen, so it may be "
                      "unplayable.",
        "gamepad_note": "The game uses the Gamepad API: the R36S buttons "
                        "should work directly.",
        "keyboard_note": "The game uses the keyboard: the automatic "
                         "controls profile translates the R36S buttons "
                         "into keys.",
        "big_warn": "Large game ({size}): the R36S has 1 GB of RAM; very "
                    "heavy games may close due to lack of memory.",
        "hires_note": "High logical resolution ({width}x{height}) for "
                      "the 640x480 screen: consider lowering it to "
                      "640x480 or 640x360.",
        "runtime_copy_fail": "Could not copy the embedded runtime "
                             "({exc}); trying to download it…",
        "runtime_download": "quixjs runtime not embedded; downloading "
                            "version {version} (aarch64)…",
        "converting": "Converting '{title}' -> port '{portname}' "
                      "({width}x{height}, {fps} fps, controls: {controls})",
        "game_copied": "Game copied: {count} files ({size}).",
        "runtime_embedded": "quixjs {version} runtime (aarch64) embedded.",
        "runtime_missing_warn": "WARNING: port generated WITHOUT the "
                                "runtime; copy quixjs.aarch64, "
                                "libs.aarch64/, fonts/ and licenses/ "
                                "into the port folder.",
        "done": "Done: {path} ({size})",
        "install_hint": "Install by copying the zip into PortMaster's "
                        "autoinstall folder on the R36S card and opening "
                        "PortMaster.",
        "save_folder_note": "Saves folder (localStorage and game files).\n",
        "detected_title": "Detected title: {title}",
        "engine_line": "Engine: {engine}{nwjs}",
        "logical_res": "Logical resolution: {width}x{height}  |  "
                       "canvas: #{canvas}",
        "files_scripts": "Files: {count} ({size})  |  scripts: {scripts}",
        "toml_header": "# port.toml for {title} — generated by "
                       "HTML2R36S {version}",
        "toml_desc": "# Describes the game to the quixjs runtime. "
                     "You can edit it by hand.",
        "toml_js_memory": "# the R36S has 1 GB of RAM",
        "toml_image_scale": "# large images scaled down to fit the "
                            "screen/RAM",
        "toml_local_storage": "# localStorage saved to disk",
        "toml_keys_comment": "# Actions that press keys; bind buttons "
                             "under Controls in the game's start menu\n"
                             "# (first run). Maximum of 8 actions.",
        "action_up": "Up", "action_down": "Down", "action_left": "Left",
        "action_right": "Right", "action_confirm": "Confirm",
        "action_cancel": "Cancel", "action_z": "Action Z",
        "action_x": "Action X",
        "desc_default": "{title} (HTML5 game) for the R36S.",
        "inst_text": "Ready to play: the game is already inside the "
                     "port. Install it with PortMaster (autoinstall "
                     "folder).",
        "unknown_dev": "Unknown",
        "readme_warnings_title": "Compatibility warnings",
        "readme_auto": """| Button | Key sent |
|---|---|
| D-pad / left stick | Arrow keys |
| A | Space |
| B | X |
| X | Z |
| Y | C |
| L1 / R1 | Q / E |
| L2 / R2 | Shift / Tab |
| Start | Enter |
| Select | Esc |

The mapping lives in `r36s-controls.js`, inside the port folder — edit it
if the game uses other keys. Games with Gamepad API support also receive
the buttons directly.""",
        "readme_launcher": """The first time, open **Controls** in the game's start menu and bind a
button to each action (Up, Down, Left, Right, Confirm, Cancel, Action Z,
Action X). It is saved for the next runs.""",
        "readme_gamepad": """The game uses the Gamepad API: the R36S buttons work directly, in the
standard mapping (A/B/X/Y, D-pad, sticks, L1/R1/L2/R2, Start/Select).""",
        "readme_template": """# {title}

HTML5 game converted for the R36S with HTML2R36S. It runs on the
[quixjs]({source}) runtime (JavaScriptCore + SDL2 + OpenGL ES 2, no
browser), in PortMaster port format.

## How to install

1. Copy the `{portname}.zip` file (without extracting it) into
   PortMaster's `autoinstall` folder on the SD card:
   - **ArkOS / dArkOS:** `roms/tools/PortMaster/autoinstall/`
   - **ROCKNIX / AmberELEC:** `roms/ports/PortMaster/autoinstall/`
2. Open **PortMaster** on the R36S: it installs the port by itself.
3. Restart the device (or refresh the game list) and open
   **{title}** in the **Ports** menu.

Manual alternative: extract the zip straight into the card's `ports/`
folder (`{title}.sh` and the `{portname}/` folder side by side).

## Controls

{controls}

- **Select + Start:** quit the game.
- **Select + R2:** back to the port's start menu.
- **Select + R1:** screenshot (the port's `screenshots/` folder).
- **Select + L1:** magnifier (useful for small text).

## Saves

Stored in `ports/{portname}/gamedata/save/` (including the game's
`localStorage`, in `localstorage.json`). Back up that folder when
changing cards or updating the port.

## Troubleshooting

- Black screen or the game closes: check `ports/{portname}/log.txt`.
- The runtime is not a full browser: `fetch()`, WebGL2, mouse/touch
  and some audio/video formats do not work. Canvas 2D, WebGL1,
  WebAudio (ogg/mp3/wav), Gamepad API and `localStorage` do work.
{warnings}
## Credits

- quixjs {quixjs_version} runtime (GPL-3.0), by lowlevel-1989:
  {source} — licenses in `licenses/`.
- Port generated by HTML2R36S {version}.
""",
        "launcher_comment": "{title} — HTML game converted by HTML2R36S "
                            "(quixjs runtime)",
        "launcher_running": "{title}: quixjs $(cat VERSION 2>/dev/null) "
                            "on quixjs.${{DEVICE_ARCH}} ($CFW_NAME)",
        "launcher_missing": "Game files not found in "
                            "ports/{portname}/gamedata (see README.md)",
        "launcher_gptokeyb": "# quixjs reads the controller via SDL; "
                             "gptokeyb only provides the quit shortcut\n"
                             "# (Select + Start).",
        "controls_js_header": """// r36s-controls.js — generated by HTML2R36S. You can edit the mapping below.
// Translates the gamepad (standard mapping) into keyboard events, for HTML
// games that only listen to the keyboard. Games using the Gamepad API keep
// receiving the gamepad normally (this script blocks nothing).""",
        "controls_js_button_keys": "// button index (standard mapping) -> key",
        "controls_js_space": "Space",
        "controls_js_dpad_up": "D-pad up",
        "controls_js_dpad_down": "D-pad down",
        "controls_js_dpad_left": "D-pad left",
        "controls_js_dpad_right": "D-pad right",
        "controls_js_axis": "// left stick -> arrow keys",
        "controls_js_state": "// code -> true while pressed",
        "controls_js_poll_comment": """      // only use the stick if that direction's D-pad is not active,
      // to avoid a spurious keyup when releasing one of the two""",
        "cli_desc": "Converts an HTML5 game into a PortMaster port for "
                    "the R36S (.zip installable via autoinstall). With "
                    "no arguments, opens the graphical interface.",
        "cli_input": "game folder, .zip file or .html file",
        "cli_output": "output zip (default: <port>.zip)",
        "cli_title": "game title",
        "cli_portname": "internal port name (lowercase)",
        "cli_controls": "auto = buttons become keys; launcher = bind in "
                        "the game's menu; gamepad = direct Gamepad API",
        "cli_cover": "cover image (png/jpg)",
        "cli_no_runtime": "do not embed the quixjs runtime in the port",
        "cli_analyze": "only analyze and show the report",
        "cli_lang": "interface language: en (default) or pt",
        "cli_mouse": "left analog stick works as a mouse (A = left "
                     "click, B = right click, L2/R2 = wheel); works "
                     "with the auto and gamepad profiles",
        "mouse_check": "Analog stick as mouse (A = click, B = right "
                       "click, L2/R2 = wheel)",
        "cover_invalid": "Cover image not found or not a valid PNG/JPEG; using the generated cover instead.",
        "mouse_launcher_ignored": "Analog-stick mouse ignored with the "
                                  "launcher profile (bind buttons in "
                                  "the game's menu instead).",
        "readme_mouse": """**Analog-stick mouse is on** (`r36s-mouse.js`): the left stick moves
a virtual mouse cursor, **A** is the left click, **B** is the right
click and **L2/R2** are the mouse wheel. With the automatic profile,
A/B/L2/R2 and the left stick no longer send keys (D-pad, X, Y, L1, R1,
Start and Select still do).""",
        "mouse_js_header": """// r36s-mouse.js — generated by HTML2R36S. You can edit the values below.
// Left analog stick = mouse cursor, A = left click, B = right click,
// L2/R2 = mouse wheel. For games/menus that only listen to the mouse.
// Events go to the canvas, body, document and window (quixjs does not
// bubble them), with touch twins for touch-only games. The arrow is
// drawn onto the game canvas itself (WebGL or 2D), since quixjs only
// presents that canvas.""",
        "error_prefix": "Error: {message}",
        "gtk_missing": "GTK4 not available ({exc}). Install python3-gi "
                       "and gir1.2-gtk-4.0, or use the command line "
                       "(see --help).",
        "no_display": "No graphical environment; use the command line "
                      "(see --help).",
        "window_title": "{app} — HTML games for the R36S",
        "subtitle": "HTML5 games → PortMaster ports for the R36S",
        "section1": "1. Select the HTML game (folder, itch.io .zip or "
                    "single .html)",
        "source_placeholder": "Path to the folder, .zip or .html",
        "folder_btn": "Folder…",
        "file_btn": "File…",
        "hint": "Tip: you can also drag the game folder/zip onto this "
                "window.",
        "section2": "2. Adjust the port details",
        "title_label": "Title:",
        "title_placeholder": "Game name",
        "portname_label": "Port name:",
        "portname_placeholder": "lowercase, no spaces",
        "width_label": "Width:",
        "height_label": "Height:",
        "genre_label": "Genre:",
        "desc_label": "Description:",
        "optional": "Optional",
        "dev_label": "Developer:",
        "controls_label": "Controls:",
        "controls_auto": "Automatic: buttons become keys (recommended)",
        "controls_launcher": "Bind buttons in the game's menu",
        "controls_gamepad": "Direct Gamepad API (game already supports "
                            "a controller)",
        "scaling_label": "Image scaling:",
        "scaling_sharp": "sharp (crisp pixel art)",
        "scaling_smooth": "smooth",
        "scaling_pixel": "pixel_perfect (integer multiples)",
        "runtime_check": "Embed quixjs runtime (aarch64)",
        "shrink_check": "Shrink large images (saves R36S RAM)",
        "cover_label": "Cover (optional):",
        "cover_placeholder": "png/jpg image for cover and screenshot",
        "image_btn": "Image…",
        "section3": "3. Save the port (PortMaster .zip)",
        "out_placeholder": "Where to save the port .zip",
        "save_btn": "Save as…",
        "convert_btn": "Convert for the R36S",
        "analyzing_log": "Analyzing the game… click Convert again once "
                         "the report shows up.",
        "select_first": "Select the HTML game first.",
        "choose_out": "Choose where to save the port .zip.",
        "port_created": "✔ Port created: {path}",
        "install_instructions_log": "Copy the zip into PortMaster's "
                                    "autoinstall folder on the R36S card "
                                    "(ArkOS: "
                                    "roms/tools/PortMaster/autoinstall/; "
                                    "ROCKNIX/AmberELEC: "
                                    "roms/ports/PortMaster/autoinstall/), "
                                    "open PortMaster, then restart the "
                                    "device.",
        "welcome_log": "{app} {version} — converts HTML5 games into "
                       "PortMaster ports for the R36S (quixjs "
                       "{quixjs} runtime, aarch64).",
        "select_to_start": "Select the game folder/zip to get started.",
        "folder_dialog": "HTML game folder",
        "file_dialog": "HTML game (.zip or .html)",
        "filter_games": "HTML games",
        "filter_all": "All files",
        "cover_dialog": "Cover image",
        "filter_images": "Images",
        "save_dialog": "Save PortMaster port",
        "language_label": "Language:",
        "archive_too_large": "That archive expands to more than {limit} "
                             "uncompressed, which is far beyond any HTML "
                             "game for the R36S, so it was not extracted "
                             "(zip-bomb protection).",
        "archive_too_many": "That archive has more than {limit} files, "
                            "which is far beyond any HTML game for the "
                            "R36S, so it was not extracted (zip-bomb "
                            "protection).",
        "output_is_input": "The output zip is the same file as the game "
                           "(or cover image) you selected; converting "
                           "would destroy the original. Choose a "
                           "different output path.",
        "report_title": "Compatibility report",
        "empty_state": "No game selected yet.\n\nPick the game folder, "
                       "a .zip (e.g. an itch.io HTML5 export) or a "
                       "single .html above and the compatibility "
                       "report will show up here.",
        "status_ready": "Ready.",
        "status_analyzing": "Analyzing the game…",
        "status_converting": "Converting…",
        "status_done": "Done — port created.",
        "log_title": "Log",
        "hint_tk": "Tip: pick the game with the buttons, or type/paste "
                   "its path and press Enter.",
    },
    "pt": {
        "my_game": "Meu Jogo",
        "mygame_slug": "meujogo",
        "not_found": "Não encontrei: {path}",
        "select_input": "Selecione uma pasta do jogo, um arquivo .zip ou "
                        "um .html.",
        "bad_zip": "Esse .zip está corrompido ou nem é um zip.",
        "no_index": "Não achei nenhum index.html nessa pasta/zip. "
                    "Selecione a pasta raiz do jogo HTML (a que contém o "
                    "index.html).",
        "nwjs_note": "package.json detectado: modo nw.js ligado "
                     "(require('fs'), process etc.).",
        "module_warn": "Há <script type=\"module\">: o runtime pode não "
                       "carregar módulos ES; se o jogo não abrir, gere "
                       "uma build sem módulos.",
        "external_script": "Script externo ignorado (sem internet no "
                           "R36S): {src}",
        "script_missing": "Script citado no index.html mas não "
                          "encontrado: {src}",
        "no_scripts": "Nenhum script encontrado no index.html — o jogo "
                      "pode estar incompleto.",
        "single_external_warn": "Este .html referencia scripts externos "
                                "que NÃO serão copiados no modo arquivo "
                                "único — selecione a pasta do jogo.",
        "single_note": "Arquivo .html único: só ele será copiado para o "
                       "port. Se o jogo tiver outros arquivos (scripts, "
                       "imagens, sons), selecione a pasta do jogo em vez "
                       "do .html.",
        "rpgmaker_note": "{engine} detectado: resolução lógica "
                         "{width}x{height} (a tela do R36S escala).",
        "fetch_warn": "O jogo usa fetch(): o runtime não implementa "
                      "fetch (só arquivos locais via XMLHttpRequest). "
                      "Assets carregados com fetch podem falhar.",
        "webgl2_warn": "Há referência a WebGL2: o R36S/runtime só tem "
                       "WebGL1 (OpenGL ES 2). Se o jogo exigir WebGL2, "
                       "ele não vai abrir.",
        "wasm_warn": "Há arquivos .wasm: WebAssembly pode não rodar no "
                     "runtime; prefira a build JavaScript do jogo, se "
                     "existir.",
        "mouse_warn": "O jogo parece usar só mouse/toque: o R36S não tem "
                      "mouse nem tela de toque, então ele pode ficar "
                      "injogável.",
        "gamepad_note": "O jogo usa a Gamepad API: os botões do R36S "
                        "devem funcionar direto.",
        "keyboard_note": "O jogo usa teclado: o perfil de controles "
                         "automático traduz os botões do R36S para "
                         "teclas.",
        "big_warn": "Jogo grande ({size}): o R36S tem 1 GB de RAM; jogos "
                    "muito pesados podem fechar por falta de memória.",
        "hires_note": "Resolução lógica alta ({width}x{height}) para a "
                      "tela 640x480: considere baixar para 640x480 ou "
                      "640x360.",
        "runtime_copy_fail": "Não consegui copiar o runtime embutido "
                             "({exc}); tentando baixar…",
        "runtime_download": "Runtime quixjs não embutido; baixando a "
                            "versão {version} (aarch64)…",
        "converting": "Convertendo '{title}' -> port '{portname}' "
                      "({width}x{height}, {fps} fps, controles: "
                      "{controls})",
        "game_copied": "Jogo copiado: {count} arquivos ({size}).",
        "runtime_embedded": "Runtime quixjs {version} (aarch64) embutido.",
        "runtime_missing_warn": "AVISO: port gerado SEM o runtime; copie "
                                "quixjs.aarch64, libs.aarch64/, fonts/ e "
                                "licenses/ para a pasta do port.",
        "done": "Pronto: {path} ({size})",
        "install_hint": "Instale copiando o zip para a pasta autoinstall "
                        "do PortMaster no cartão do R36S e abrindo o "
                        "PortMaster.",
        "save_folder_note": "Pasta de saves (localStorage e arquivos do "
                            "jogo).\n",
        "detected_title": "Título detectado: {title}",
        "engine_line": "Engine: {engine}{nwjs}",
        "logical_res": "Resolução lógica: {width}x{height}  |  canvas: "
                       "#{canvas}",
        "files_scripts": "Arquivos: {count} ({size})  |  scripts: "
                         "{scripts}",
        "toml_header": "# port.toml de {title} — gerado pelo HTML2R36S "
                       "{version}",
        "toml_desc": "# Descreve o jogo para o runtime quixjs. Pode "
                     "editar à mão.",
        "toml_js_memory": "# o R36S tem 1 GB de RAM",
        "toml_image_scale": "# imagens grandes reduzidas p/ caber na "
                            "tela/RAM",
        "toml_local_storage": "# localStorage salvo em disco",
        "toml_keys_comment": "# Ações que apertam teclas; associe os "
                             "botões em Controls no menu inicial do jogo\n"
                             "# (primeira vez). Máximo de 8 ações.",
        "action_up": "Cima", "action_down": "Baixo",
        "action_left": "Esquerda", "action_right": "Direita",
        "action_confirm": "Confirmar", "action_cancel": "Cancelar",
        "action_z": "Acao Z", "action_x": "Acao X",
        "desc_default": "{title} (jogo HTML5) para o R36S.",
        "inst_text": "Pronto para jogar: o jogo já vai dentro do port. "
                     "Instale pelo PortMaster (pasta autoinstall).",
        "unknown_dev": "Desconhecido",
        "readme_warnings_title": "Avisos de compatibilidade",
        "readme_auto": """| Botão | Tecla enviada |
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
        "readme_launcher": """Na primeira vez, abra **Controls** no menu inicial do jogo e associe um
botão para cada ação (Cima, Baixo, Esquerda, Direita, Confirmar, Cancelar,
Ação Z, Ação X). Fica salvo para as próximas vezes.""",
        "readme_gamepad": """O jogo usa a Gamepad API: os botões do R36S funcionam diretamente, no
mapeamento padrão (A/B/X/Y, D-pad, analógicos, L1/R1/L2/R2, Start/Select).""",
        "readme_template": """# {title}

Jogo HTML5 convertido para o R36S com o HTML2R36S. Roda pelo runtime
[quixjs]({source}) (JavaScriptCore + SDL2 + OpenGL ES 2, sem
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

{controls}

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

- Runtime quixjs {quixjs_version} (GPL-3.0), de lowlevel-1989:
  {source} — licenças em `licenses/`.
- Port gerado pelo HTML2R36S {version}.
""",
        "launcher_comment": "{title} — jogo HTML convertido pelo "
                            "HTML2R36S (runtime quixjs)",
        "launcher_running": "{title}: quixjs $(cat VERSION 2>/dev/null) "
                            "em quixjs.${{DEVICE_ARCH}} ($CFW_NAME)",
        "launcher_missing": "Arquivos do jogo nao encontrados em "
                            "ports/{portname}/gamedata (veja README.md)",
        "launcher_gptokeyb": "# O quixjs le o controle via SDL; o "
                             "gptokeyb so fornece o atalho de saida\n"
                             "# (Select + Start).",
        "controls_js_header": """// r36s-controls.js — gerado pelo HTML2R36S. Pode editar o mapeamento abaixo.
// Traduz o gamepad (mapeamento padrão) para eventos de teclado, para jogos
// HTML que só escutam o teclado. Jogos que usam a Gamepad API continuam
// recebendo o gamepad normalmente (este script não bloqueia nada).""",
        "controls_js_button_keys": "// índice do botão (standard "
                                   "mapping) -> tecla",
        "controls_js_space": "Espaço",
        "controls_js_dpad_up": "D-pad cima",
        "controls_js_dpad_down": "D-pad baixo",
        "controls_js_dpad_left": "D-pad esquerda",
        "controls_js_dpad_right": "D-pad direita",
        "controls_js_axis": "// analógico esquerdo -> setas",
        "controls_js_state": "// code -> true enquanto pressionado",
        "controls_js_poll_comment": """      // só usa o analógico se o D-pad daquela direção não estiver ativo,
      // para não gerar keyup espúrio ao soltar um dos dois""",
        "cli_desc": "Converte um jogo HTML5 para o formato PortMaster "
                    "do R36S (.zip instalável pelo autoinstall). Sem "
                    "argumentos, abre a interface gráfica.",
        "cli_input": "pasta do jogo, arquivo .zip ou .html",
        "cli_output": "zip de saída (padrão: <port>.zip)",
        "cli_title": "título do jogo",
        "cli_portname": "nome interno do port (minúsculas)",
        "cli_controls": "auto = botões viram teclas; launcher = mapear "
                        "no menu do jogo; gamepad = Gamepad API direto",
        "cli_cover": "imagem de capa (png/jpg)",
        "cli_no_runtime": "não embutir o runtime quixjs no port",
        "cli_analyze": "só analisa e mostra o relatório",
        "cli_lang": "idioma da interface: en (padrão) ou pt",
        "cli_mouse": "analógico esquerdo funciona como mouse (A = "
                     "clique esquerdo, B = clique direito, L2/R2 = "
                     "roda); funciona com os perfis auto e gamepad",
        "mouse_check": "Analógico como mouse (A = clique, B = clique "
                       "direito, L2/R2 = roda)",
        "cover_invalid": "Imagem de capa não encontrada ou não é PNG/JPEG válido; usando a capa gerada.",
        "mouse_launcher_ignored": "Mouse no analógico ignorado com o "
                                  "perfil launcher (mapeie os botões "
                                  "no menu do jogo).",
        "readme_mouse": """**Mouse no analógico ligado** (`r36s-mouse.js`): o analógico
esquerdo move um cursor de mouse virtual, **A** é o clique esquerdo,
**B** é o clique direito e **L2/R2** são a roda do mouse. No perfil
automático, A/B/L2/R2 e o analógico esquerdo não enviam mais teclas
(D-pad, X, Y, L1, R1, Start e Select continuam enviando).""",
        "mouse_js_header": """// r36s-mouse.js — gerado pelo HTML2R36S. Pode editar os valores abaixo.
// Analógico esquerdo = cursor do mouse, A = clique esquerdo,
// B = clique direito, L2/R2 = roda do mouse. Para jogos/menus que só
// escutam o mouse. Os eventos vão para o canvas, body, document e
// window (o quixjs não propaga eventos), com equivalentes de toque
// para jogos que só escutam touch. A setinha é desenhada no próprio
// canvas do jogo (WebGL ou 2D), pois o quixjs só mostra esse canvas.""",
        "error_prefix": "Erro: {message}",
        "gtk_missing": "GTK4 não disponível ({exc}). Instale "
                       "python3-gi e gir1.2-gtk-4.0, ou use a linha de "
                       "comando (veja --help).",
        "no_display": "Sem ambiente gráfico; use a linha de comando "
                      "(veja --help).",
        "window_title": "{app} — Jogos HTML para o R36S",
        "subtitle": "Jogos HTML5 → ports do PortMaster para o R36S",
        "section1": "1. Selecione o jogo HTML (pasta, .zip do itch.io "
                    "ou .html único)",
        "source_placeholder": "Caminho da pasta, do .zip ou do .html",
        "folder_btn": "Pasta…",
        "file_btn": "Arquivo…",
        "hint": "Dica: você também pode arrastar a pasta/zip do jogo "
                "para esta janela.",
        "section2": "2. Ajuste os dados do port",
        "title_label": "Título:",
        "title_placeholder": "Nome do jogo",
        "portname_label": "Nome do port:",
        "portname_placeholder": "minúsculas, sem espaços",
        "width_label": "Largura:",
        "height_label": "Altura:",
        "genre_label": "Gênero:",
        "desc_label": "Descrição:",
        "optional": "Opcional",
        "dev_label": "Desenvolvedor:",
        "controls_label": "Controles:",
        "controls_auto": "Automático: botões viram teclas (recomendado)",
        "controls_launcher": "Mapear botões no menu do jogo",
        "controls_gamepad": "Gamepad API direto (jogo já suporta "
                            "controle)",
        "scaling_label": "Escala da imagem:",
        "scaling_sharp": "sharp (pixel art nítida)",
        "scaling_smooth": "smooth (suave)",
        "scaling_pixel": "pixel_perfect (múltiplos inteiros)",
        "runtime_check": "Embutir runtime quixjs (aarch64)",
        "shrink_check": "Reduzir imagens grandes (economiza RAM do "
                        "R36S)",
        "cover_label": "Capa (opcional):",
        "cover_placeholder": "Imagem png/jpg para capa e screenshot",
        "image_btn": "Imagem…",
        "section3": "3. Salve o port (.zip do PortMaster)",
        "out_placeholder": "Onde salvar o .zip do port",
        "save_btn": "Salvar como…",
        "convert_btn": "Converter para o R36S",
        "analyzing_log": "Analisando o jogo… clique em Converter de "
                         "novo quando o relatório aparecer.",
        "select_first": "Selecione primeiro o jogo HTML.",
        "choose_out": "Escolha onde salvar o .zip do port.",
        "port_created": "✔ Port criado: {path}",
        "install_instructions_log": "Copie o zip para a pasta "
                                    "autoinstall do PortMaster no "
                                    "cartão do R36S (ArkOS: "
                                    "roms/tools/PortMaster/autoinstall/; "
                                    "ROCKNIX/AmberELEC: "
                                    "roms/ports/PortMaster/autoinstall/), "
                                    "abra o PortMaster e depois "
                                    "reinicie o aparelho.",
        "welcome_log": "{app} {version} — converte jogos HTML5 para "
                       "ports do PortMaster do R36S (runtime quixjs "
                       "{quixjs}, aarch64).",
        "select_to_start": "Selecione a pasta/zip do jogo para começar.",
        "folder_dialog": "Pasta do jogo HTML",
        "file_dialog": "Jogo HTML (.zip ou .html)",
        "filter_games": "Jogos HTML",
        "filter_all": "Todos os arquivos",
        "cover_dialog": "Imagem de capa",
        "filter_images": "Imagens",
        "save_dialog": "Salvar port do PortMaster",
        "language_label": "Idioma:",
        "archive_too_large": "Esse arquivo expande para mais de {limit} "
                             "descomprimidos, muito além de qualquer jogo "
                             "HTML para o R36S, então ele não foi extraído "
                             "(proteção contra zip-bomb).",
        "archive_too_many": "Esse arquivo tem mais de {limit} arquivos, "
                            "muito além de qualquer jogo HTML para o "
                            "R36S, então ele não foi extraído (proteção "
                            "contra zip-bomb).",
        "output_is_input": "O zip de saída é o mesmo arquivo do jogo "
                           "(ou da capa) selecionado; converter destruiria "
                           "o original. Escolha outro caminho de saída.",
        "report_title": "Relatório de compatibilidade",
        "empty_state": "Nenhum jogo selecionado ainda.\n\nEscolha a pasta "
                       "do jogo, um .zip (ex.: exportação HTML5 do "
                       "itch.io) ou um .html único acima e o "
                       "relatório de compatibilidade aparece aqui.",
        "status_ready": "Pronto.",
        "status_analyzing": "Analisando o jogo…",
        "status_converting": "Convertendo…",
        "status_done": "Pronto — port criado.",
        "log_title": "Registro",
        "hint_tk": "Dica: escolha o jogo pelos botões, ou digite/cole o "
                   "caminho e aperte Enter.",
    },
}

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def slugify(text, fallback=None):
    if fallback is None:
        fallback = tr("mygame_slug")
    """Nome de port válido no PortMaster: [a-z0-9] + [a-z0-9._], minúsculo."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "", text)
    if not text or not (text[0].isalpha() or text[0].isdigit()):
        text = fallback
    return text[:40]


def safe_title(text, fallback=None):
    if fallback is None:
        fallback = tr("my_game")
    text = re.sub(r'[\\/:*?"<>|]', "", str(text or ""))
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()
    text = re.sub(r"\s+", " ", text)
    text = text[:60].strip()
    return text if re.search(r"[0-9A-Za-zÀ-￿]", text) else fallback


def toml_str(value):
    return json.dumps(str(value), ensure_ascii=False)


def toml_list(values):
    return "[" + ", ".join(toml_str(v) for v in values) + "]"


def xml_safe(text):
    """Remove caracteres de controle que invalidam o XML."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or ""))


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
    title: str = "My Game"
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

    def cleanup(self):
        """Apaga a extração temporária do zip (se houver). Idempotente."""
        if self._tmpdir:
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            self._tmpdir = None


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
        if len(rel.parts) > 6:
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


def _extract_base():
    """Pasta p/ extrair o zip do jogo: cache do usuário (não /tmp, que em
    muitas distros é tmpfs pequeno e enche com jogo grande)."""
    base = (os.environ.get("XDG_CACHE_HOME")
            or os.environ.get("LOCALAPPDATA")  # Windows
            or Path.home() / ".cache")
    extract_dir = Path(base) / "html2r36s" / "extract"
    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
        return str(extract_dir)
    except OSError:
        return None  # cai para a pasta temporária do sistema


def _check_archive_limits(count, total_bytes):
    if count > MAX_EXTRACT_ENTRIES:
        raise ValueError(tr("archive_too_many",
                            limit=f"{MAX_EXTRACT_ENTRIES:,}"))
    if total_bytes > MAX_EXTRACT_BYTES:
        raise ValueError(tr("archive_too_large",
                            limit=human_size(MAX_EXTRACT_BYTES)))


def _extract_zip(path):
    tmp = tempfile.mkdtemp(prefix="html2r36s-", dir=_extract_base())
    root = Path(tmp)
    try:
        with zipfile.ZipFile(path) as z:
            members = z.infolist()
            # limites antes de extrair qualquer byte (zip-bomb)
            _check_archive_limits(len(members),
                                  sum(m.file_size for m in members))
            total = 0
            for member in members:
                # zips gerados no Windows às vezes usam "\" como separador
                name = member.filename.replace("\\", "/")
                if not name or name.endswith("/"):
                    continue  # entrada de diretório
                dest = (root / name).resolve()
                if not dest.is_relative_to(root.resolve()):
                    continue  # zip slip
                dest.parent.mkdir(parents=True, exist_ok=True)
                # cópia em fluxo contando os bytes reais: o tamanho
                # declarado no cabeçalho pode mentir
                with z.open(member) as src, open(dest, "wb") as out:
                    while True:
                        chunk = src.read(1024 * 256)
                        if not chunk:
                            break
                        total += len(chunk)
                        _check_archive_limits(len(members), total)
                        out.write(chunk)
    except ValueError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError,
            OSError) as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError(tr("bad_zip")) from exc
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


def _walk(root):
    """os.walk seguindo pastas symlink, sem loop infinito em ciclos."""
    seen = set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        try:
            real = os.path.realpath(dirpath)
        except OSError:
            real = dirpath
        if real in seen:
            dirnames[:] = []
            continue
        seen.add(real)
        yield dirpath, dirnames, filenames


def analyze_game(source):
    """Analisa uma pasta, um .zip ou um .html e devolve um GameInfo."""
    source = Path(source).expanduser()
    if not source.exists():
        raise FileNotFoundError(tr("not_found", path=source))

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
        raise ValueError(tr("select_input"))

    try:
        return _analyze_extracted(source, root, tmpdir, single_html)
    except Exception:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def _analyze_extracted(source, root, tmpdir, single_html):
    if single_html:
        index_rel = Path(single_html)
    else:
        index_rel = _find_index(root)
        if index_rel is None:
            raise ValueError(tr("no_index"))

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
            if not isinstance(pkg, dict):
                pkg = {}
            break
    if pkg.get("main") or pkg.get("window"):
        info.nwjs = True
        info.notes.append(tr("nwjs_note"))

    title = parser.title.strip()
    if not title and isinstance(pkg.get("window"), dict):
        title = str(pkg["window"].get("title") or "")
    if not title:
        title = str(pkg.get("name") or "") or (source.stem if source.is_file() else source.name)
    info.title = safe_title(title)

    if parser.canvas:
        info.canvas_id = parser.canvas.get("id") or "canvas"
        for attr, field_name in (("width", "width"), ("height", "height")):
            try:
                value = int(float(parser.canvas.get(attr) or 0))
                if value > 0:
                    setattr(info, field_name, min(value, 3840))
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
    single_dropped = False
    for kind, value in parser.scripts:
        if kind == "module":
            info.warnings.append(tr("module_warn"))
            continue
        if kind == "inline":
            while True:
                name = f"__html2r36s_inline_{inline_n}.js"
                inline_n += 1
                if not (root / game_dir / name).exists() and name not in info.inline_scripts:
                    break
            info.inline_scripts[name] = value
            info.scripts.append(name)
            continue
        src = urllib.parse.unquote(value.split("?")[0].split("#")[0])
        if src.startswith(("http://", "https://", "//", "data:")):
            info.warnings.append(tr("external_script", src=src))
            continue
        # caminho absoluto do HTML vira relativo à raiz do jogo; qualquer
        # caminho que escape da raiz é ignorado (não entra no port)
        src = src.replace("\\", "/")
        base = "" if src.startswith("/") else game_dir
        rel = os.path.normpath(os.path.join(base, src.lstrip("/"))).replace(os.sep, "/")
        if rel.startswith("../") or rel == ".." or os.path.isabs(rel):
            info.warnings.append(tr("script_missing", src=src))
            continue
        rel_from_game = os.path.relpath(rel, game_dir or ".").replace(os.sep, "/")
        if not (root / rel).is_file():
            info.warnings.append(tr("script_missing", src=src))
            continue
        if info.single_file:
            single_dropped = True
            continue  # modo arquivo único: só o .html é copiado
        info.scripts.append(rel_from_game)

    if not info.scripts:
        info.warnings.append(tr("no_scripts"))
    if info.single_file and single_dropped:
        info.warnings.append(tr("single_external_warn"))

    # fontes @font-face
    css_texts = [(css, index_path.parent) for css in parser.inline_css]
    for href in parser.stylesheets:
        href = urllib.parse.unquote(href.split("?")[0].split("#")[0])
        if href.startswith(("http://", "https://", "//", "data:")):
            continue
        href_clean = href.replace("\\", "/")
        css_base = root if href_clean.startswith("/") else index_path.parent
        css_path = (css_base / href_clean.lstrip("/")).resolve()
        if not css_path.is_relative_to(root.resolve()):
            continue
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
        info.notes.append(tr("rpgmaker_note", engine=info.engine.upper(),
                             width=info.width, height=info.height))

    # inventário + varredura de compatibilidade
    total = 0
    count = 0
    scan_hits = {"fetch(": 0, "webgl2": 0, "wasm": 0}
    mouse_only_hint = False
    keyboard_hint = False
    gamepad_hint = False
    if info.single_file:
        info.notes.append(tr("single_note"))
    for dirpath, dirnames, filenames in _walk(root):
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
        info.warnings.append(tr("fetch_warn"))
    if scan_hits["webgl2"]:
        info.warnings.append(tr("webgl2_warn"))
    if scan_hits["wasm"]:
        info.warnings.append(tr("wasm_warn"))
    if mouse_only_hint and not keyboard_hint and not gamepad_hint:
        info.warnings.append(tr("mouse_warn"))
    if gamepad_hint:
        info.notes.append(tr("gamepad_note"))
    elif keyboard_hint:
        info.notes.append(tr("keyboard_note"))
    if total > 250 * 1024 * 1024:
        info.warnings.append(tr("big_warn", size=human_size(total)))
    if info.width > 1280 or info.height > 720:
        info.notes.append(tr("hires_note", width=info.width,
                             height=info.height))

    return info


# ---------------------------------------------------------------------------
# Shim de controles: botões do R36S -> teclas (para jogos de teclado)
# ---------------------------------------------------------------------------

def controls_js(mouse=False):
    body = _CONTROLS_JS_BODY
    if mouse:
        # Com o mouse no analógico, A/B/L2/R2 e o analógico esquerdo são
        # do mouse (r36s-mouse.js): não geram teclas, para não clicar e
        # apertar tecla ao mesmo tempo. D-pad/X/Y/L1/R1/Start/Select ficam.
        for idx in (0, 1, 6, 7):
            body = re.sub(rf"^    {idx}:.*\n", "", body, flags=re.M)
        body = re.sub(r"^      if \(!dpad\(1[2-5]\)\).*\n", "", body,
                      flags=re.M)
    return tr("controls_js_header") + "\n" + body.replace(
        "@BUTTON_KEYS@", tr("controls_js_button_keys")).replace(
        "@SPACE@", tr("controls_js_space")).replace(
        "@DPAD_UP@", tr("controls_js_dpad_up")).replace(
        "@DPAD_DOWN@", tr("controls_js_dpad_down")).replace(
        "@DPAD_LEFT@", tr("controls_js_dpad_left")).replace(
        "@DPAD_RIGHT@", tr("controls_js_dpad_right")).replace(
        "@AXIS@", tr("controls_js_axis")).replace(
        "@STATE@", tr("controls_js_state")).replace(
        "@POLL@", tr("controls_js_poll_comment"))


_CONTROLS_JS_BODY = r"""
(function () {
  "use strict";
  if (window.__r36sControls) return;
  window.__r36sControls = true;

  @BUTTON_KEYS@
  var BUTTON_KEYS = {
    0:  { key: " ",         code: "Space",      keyCode: 32 },  // A  -> @SPACE@
    1:  { key: "x",         code: "KeyX",       keyCode: 88 },  // B  -> X
    2:  { key: "z",         code: "KeyZ",       keyCode: 90 },  // X  -> Z
    3:  { key: "c",         code: "KeyC",       keyCode: 67 },  // Y  -> C
    4:  { key: "q",         code: "KeyQ",       keyCode: 81 },  // L1 -> Q
    5:  { key: "e",         code: "KeyE",       keyCode: 69 },  // R1 -> E
    6:  { key: "Shift",     code: "ShiftLeft",  keyCode: 16 },  // L2 -> Shift
    7:  { key: "Tab",       code: "Tab",        keyCode: 9 },   // R2 -> Tab
    8:  { key: "Escape",    code: "Escape",     keyCode: 27 },  // Select -> Esc
    9:  { key: "Enter",     code: "Enter",      keyCode: 13 },  // Start -> Enter
    12: { key: "ArrowUp",   code: "ArrowUp",    keyCode: 38 },  // @DPAD_UP@
    13: { key: "ArrowDown", code: "ArrowDown",  keyCode: 40 },  // @DPAD_DOWN@
    14: { key: "ArrowLeft", code: "ArrowLeft",  keyCode: 37 },  // @DPAD_LEFT@
    15: { key: "ArrowRight",code: "ArrowRight", keyCode: 39 }   // @DPAD_RIGHT@
  };
  @AXIS@
  var AXIS_KEYS = {
    up:    BUTTON_KEYS[12], down: BUTTON_KEYS[13],
    left:  BUTTON_KEYS[14], right: BUTTON_KEYS[15]
  };
  var DEADZONE = 0.45;
  var state = {};   @STATE@

  function send(type, k) {
    // quixjs does not bubble events: deliver a fresh event to every
    // place games listen (canvas, body, document, window).
    var targets = [], seen = [];
    try {
      var c = document.querySelectorAll && document.querySelectorAll("canvas");
      if (c && c.length) targets.push(c[0]);
    } catch (e) {}
    try { if (document.body) targets.push(document.body); } catch (e) {}
    targets.push(document);
    try { targets.push(window); } catch (e) {}
    for (var i = 0; i < targets.length; i++) {
      var t = targets[i];
      if (!t || !t.dispatchEvent || seen.indexOf(t) >= 0) continue;
      seen.push(t);
      try {
        var ev;
        try {
          ev = new KeyboardEvent(type, {
            key: k.key, code: k.code, keyCode: k.keyCode, which: k.keyCode,
            bubbles: true, cancelable: true
          });
        } catch (e2) {
          ev = document.createEvent("Event");
          ev.initEvent(type, true, true);
        }
        try {
          ev.key = k.key; ev.code = k.code;
          ev.keyCode = k.keyCode; ev.which = k.keyCode;
        } catch (e3) {}
        t.dispatchEvent(ev);
      } catch (e4) { /* one bad target must not stop the others */ }
    }
  }

  function setKey(k, down) {
    if (!!state[k.code] === down) return;
    state[k.code] = down;
    send(down ? "keydown" : "keyup", k);
    if (down && k.key.length === 1) send("keypress", k);
  }

  function poll() {
   try {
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
@POLL@
      var dpad = function (i) { var b = pad.buttons[i]; return !!(b && b.pressed); };
      if (!dpad(14)) setKey(AXIS_KEYS.left, ax < -DEADZONE);
      if (!dpad(15)) setKey(AXIS_KEYS.right, ax > DEADZONE);
      if (!dpad(12)) setKey(AXIS_KEYS.up, ay < -DEADZONE);
      if (!dpad(13)) setKey(AXIS_KEYS.down, ay > DEADZONE);
    }
   } catch (e) { /* never let one bad frame kill the shim */ }
    requestAnimationFrame(poll);
  }
  requestAnimationFrame(poll);
})();
"""

# ---------------------------------------------------------------------------
# Shim de mouse: analógico esquerdo -> cursor (para jogos/menus de mouse)
# ---------------------------------------------------------------------------

def mouse_js(width=640, height=480):
    return tr("mouse_js_header") + "\n" + _MOUSE_JS_BODY.replace(
        "@WIDTH@", str(int(width) or 640)).replace(
        "@HEIGHT@", str(int(height) or 480))


_MOUSE_JS_BODY = r"""
(function () {
  "use strict";
  if (window.__r36sMouse) return;

  var FALLBACK_W = @WIDTH@, FALLBACK_H = @HEIGHT@;
  var DEADZONE = 0.18;      // stick deadzone
  var SPEED = 1.5;          // screens per second at full tilt
  var WHEEL_STEP = 120;     // deltaY per wheel tick (L2 up / R2 down)
  var WHEEL_REPEAT_MS = 130;

  var x = null, y = null;   // cursor in game (canvas) coordinates
  var buttons = 0;          // bitmask: 1 = left, 2 = right
  var downPos = {};         // button -> {x, y} where it was pressed
  var lastTarget = null, lastMoveAt = 0, lastTime = 0;
  var wheelAt = { 6: 0, 7: 0 };
  var prev = {};            // gamepad button index -> pressed
  var overlay = null, overlayCtx = null, overlayFailed = false;
  var drawCanvas = null, drawKind = null, gl = null, glProg = null;
  var glBuf = null, glUColor = null, glUSize = null, ctx2d = null;
  var interacted = false;   // stick moved or a button was pressed

  function gameCanvas() {
    try {
      var list = document.querySelectorAll
        ? document.querySelectorAll("canvas") : [];
      var best = null, bestArea = 0;
      for (var i = 0; i < list.length; i++) {
        var c = list[i];
        if (c === overlay) continue;
        var area = (c.width || 0) * (c.height || 0);
        if (area > bestArea) { bestArea = area; best = c; }
      }
      return best;
    } catch (e) { return null; }
  }

  function view() {
    var canvas = gameCanvas();
    var w = (canvas && canvas.width) || FALLBACK_W;
    var h = (canvas && canvas.height) || FALLBACK_H;
    var rect = null;
    try {
      if (canvas && canvas.getBoundingClientRect)
        rect = canvas.getBoundingClientRect();
    } catch (e) { rect = null; }
    if (!rect || !rect.width || !rect.height)
      rect = { left: 0, top: 0, width: w, height: h };
    return { canvas: canvas, w: w, h: h, rect: rect };
  }

  function ensureCursor(v) {
    if (x === null || y === null) { x = v.w / 2; y = v.h / 2; }
    x = Math.max(0, Math.min(v.w - 1, x));
    y = Math.max(0, Math.min(v.h - 1, y));
  }

  function cssSize(canvas, key, fallback) {
    // CSS size the game itself set (e.g. GDevelop sets style.width =
    // "640px" fitted to the window, while canvas.width may be the full
    // game resolution). Only trust an explicit px value.
    try {
      var raw = canvas && canvas.style ? canvas.style[key] : null;
      if (typeof raw === "number" && raw > 0) return raw;
      if (typeof raw === "string" && /px\s*$/.test(raw)) {
        var n = parseFloat(raw);
        if (n > 0) return n;
      }
    } catch (e) {}
    return fallback;
  }

  function coords(v) {
    var fx = v.w ? x / v.w : 0, fy = v.h ? y / v.h : 0;
    var clientX = v.rect.left + fx * v.rect.width;
    var clientY = v.rect.top + fy * v.rect.height;
    // pageX/pageY in CSS space: engines like GDevelop convert with
    // (pageX - canvas.offsetLeft) * gameRes / cssWidth, and in quixjs
    // getBoundingClientRect() reports the canvas pixel size, not the
    // CSS size, so clientX alone would double-count the scaling.
    var cssW = cssSize(v.canvas, "width", v.rect.width);
    var cssH = cssSize(v.canvas, "height", v.rect.height);
    var offX = 0, offY = 0;
    try {
      offX = (v.canvas && v.canvas.offsetLeft) || 0;
      offY = (v.canvas && v.canvas.offsetTop) || 0;
    } catch (e) {}
    return {
      clientX: clientX, clientY: clientY,
      pageX: offX + fx * cssW, pageY: offY + fy * cssH
    };
  }

  // Fresh event per target: quixjs does NOT bubble events (its
  // dispatchEvent only calls the exact target's listeners and its
  // on<type> handler), and re-dispatching one event object would keep
  // the first target. So every target gets its own event below.
  function makeEvent(type, v, button, deltaY) {
    var c = coords(v);
    var init = {
      bubbles: true, cancelable: true,
      clientX: c.clientX, clientY: c.clientY,
      screenX: c.clientX, screenY: c.clientY,
      button: button || 0, buttons: buttons,
      ctrlKey: false, altKey: false, shiftKey: false, metaKey: false,
      detail: (type === "click" || type === "mousedown" ||
               type === "mouseup") ? 1 : 0
    };
    // view: window can throw in some environments; it is optional.
    try { init.view = window; } catch (e) {}
    var ev = null;
    try {
      if (type === "wheel" && typeof WheelEvent === "function") {
        init.deltaY = deltaY; init.deltaX = 0; init.deltaMode = 0;
        ev = new WheelEvent(type, init);
      } else if (type.indexOf("pointer") === 0 &&
                 typeof PointerEvent === "function") {
        init.pointerId = 1; init.pointerType = "mouse";
        init.isPrimary = true; init.pressure = buttons ? 0.5 : 0;
        init.width = 1; init.height = 1;
        ev = new PointerEvent(type, init);
      } else if (typeof MouseEvent === "function") {
        ev = new MouseEvent(type, init);
      }
    } catch (e) { ev = null; }
    if (!ev) {
      try {
        ev = document.createEvent("Event");
        ev.initEvent(type, true, true);
      } catch (e2) { return null; }
      for (var k in init) { try { ev[k] = init[k]; } catch (e3) {} }
    }
    // Fields some constructors drop (quixjs copies the init, browsers
    // ignore unknown members): set them directly, guarded.
    try {
      if (type === "wheel") {
        ev.deltaY = deltaY; ev.deltaX = 0; ev.deltaMode = 0;
      }
      if (type.indexOf("pointer") === 0) {
        ev.pointerId = 1; ev.pointerType = "mouse"; ev.isPrimary = true;
        ev.pressure = buttons ? 0.5 : 0;
      }
      ev.offsetX = x; ev.offsetY = y;
      ev.pageX = c.pageX;
      ev.pageY = c.pageY;
      ev.layerX = x; ev.layerY = y;
      ev.movementX = 0; ev.movementY = 0;
      ev.getModifierState = ev.getModifierState || function () {
        return false;
      };
    } catch (e) {}
    return ev;
  }

  function makeTouchEvent(type, v) {
    // Touch twin of the left-button mouse events, for games that only
    // listen to touch (emitted alongside mouse/pointer, like browser
    // touch emulation; engines that unify input deduplicate by id).
    var c = coords(v);
    var touch = {
      identifier: 1, target: v.canvas || document,
      clientX: c.clientX, clientY: c.clientY,
      pageX: c.pageX, pageY: c.pageY,
      screenX: c.clientX, screenY: c.clientY,
      radiusX: 1, radiusY: 1, rotationAngle: 0,
      force: type === "touchend" || type === "touchcancel" ? 0 : 1
    };
    var active = (type === "touchend" || type === "touchcancel")
      ? [] : [touch];
    var init = {
      bubbles: true, cancelable: true,
      touches: active, targetTouches: active, changedTouches: [touch],
      ctrlKey: false, altKey: false, shiftKey: false, metaKey: false
    };
    try { init.view = window; } catch (e) {}
    var ev = null;
    try {
      if (typeof TouchEvent === "function") ev = new TouchEvent(type, init);
    } catch (e) { ev = null; }
    if (!ev) {
      try {
        ev = document.createEvent("Event");
        ev.initEvent(type, true, true);
      } catch (e2) { return null; }
      for (var k in init) { try { ev[k] = init[k]; } catch (e3) {} }
    }
    try {
      ev.touches = active; ev.targetTouches = active;
      ev.changedTouches = [touch];
      ev.offsetX = x; ev.offsetY = y;
    } catch (e) {}
    return ev;
  }

  function targets(v) {
    // No bubbling in quixjs: deliver to every place games listen.
    var list = [], seen = [];
    var candidates = [v.canvas, null, null, null];
    try { candidates[1] = document.body; } catch (e) {}
    try { candidates[2] = document; } catch (e) {}
    try { candidates[3] = window; } catch (e) {}
    for (var i = 0; i < candidates.length; i++) {
      var t = candidates[i];
      if (!t || seen.indexOf(t) >= 0) continue;
      seen.push(t);
      if (t.dispatchEvent) list.push(t);
    }
    return list;
  }

  function dispatch(type, v, button, deltaY) {
    var list = targets(v);
    for (var i = 0; i < list.length; i++) {
      try {
        var ev = makeEvent(type, v, button, deltaY);
        if (ev) {
          try { if (!ev.target) ev.target = v.canvas || list[i]; }
          catch (e) {}
          list[i].dispatchEvent(ev);
        }
      } catch (e) { /* one bad target must not stop the others */ }
    }
  }

  function dispatchTouch(type, v) {
    var list = targets(v);
    for (var i = 0; i < list.length; i++) {
      try {
        var ev = makeTouchEvent(type, v);
        if (ev) {
          try { if (!ev.target) ev.target = v.canvas || list[i]; }
          catch (e) {}
          list[i].dispatchEvent(ev);
        }
      } catch (e) {}
    }
  }

  function moveEvents(v) {
    var target = v.canvas || document;
    if (target !== lastTarget) {
      dispatch("pointerover", v, 0);
      dispatch("mouseover", v, 0);
      dispatch("mouseenter", v, 0);
      lastTarget = target;
    }
    dispatch("pointermove", v, 0);
    dispatch("mousemove", v, 0);
    if (buttons & 1) dispatchTouch("touchmove", v);
    lastMoveAt = Date.now();
  }

  function press(v, button) {
    buttons |= (button === 2 ? 2 : 1);
    downPos[button] = { x: x, y: y };
    if (button === 0) dispatchTouch("touchstart", v);
    dispatch("pointerdown", v, button);
    dispatch("mousedown", v, button);
  }

  function release(v, button) {
    buttons &= ~(button === 2 ? 2 : 1);
    dispatch("pointerup", v, button);
    dispatch("mouseup", v, button);
    if (button === 0) dispatchTouch("touchend", v);
    var d = downPos[button];
    if (d && Math.abs(d.x - x) < 24 && Math.abs(d.y - y) < 24) {
      if (button === 0) dispatch("click", v, 0);
      else dispatch("contextmenu", v, 2);
    }
    delete downPos[button];
  }

  // ---- visible cursor -------------------------------------------------
  // quixjs only presents the game canvas, so an overlay canvas never
  // shows on the R36S. Draw the arrow straight onto the game canvas,
  // after the game drew its frame (this poll is registered after the
  // game's frame callback; see start()). WebGL drawing adapted from
  // the quixjs controller mod (GPL-3.0, lowlevel-1989):
  // games/millionmonstermilitia/mods/controller/pointer.js
  var ATTR = 7;  // vertex attribute Construct 3 does not use

  function setupGL(canvas) {
    var ctx = null;
    try {
      ctx = (canvas.getContext && (canvas.getContext("webgl2") ||
             canvas.getContext("webgl") ||
             canvas.getContext("experimental-webgl"))) || null;
    } catch (e) { ctx = null; }
    if (!ctx) return false;
    gl = ctx;
    function shader(type, src) {
      var s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    }
    glProg = gl.createProgram();
    gl.attachShader(glProg, shader(gl.VERTEX_SHADER,
      "attribute vec2 p; uniform vec2 size;" +
      "void main() { gl_Position = vec4(p / size * vec2(2.0, -2.0)" +
      " + vec2(-1.0, 1.0), 0.0, 1.0); }"));
    gl.attachShader(glProg, shader(gl.FRAGMENT_SHADER,
      "precision mediump float; uniform vec4 color;" +
      "void main() { gl_FragColor = color; }"));
    try { gl.bindAttribLocation(glProg, ATTR, "p"); } catch (e) {}
    gl.linkProgram(glProg);
    glUColor = gl.getUniformLocation(glProg, "color");
    glUSize = gl.getUniformLocation(glProg, "size");
    glBuf = gl.createBuffer();
    return true;
  }

  function arrowTris(cx, cy, s) {
    // classic arrow outline as triangles, tip at (cx, cy)
    var pts = [
      [0, 0], [0, 1.25], [0.32, 0.95], [0.55, 1.45],
      [0.78, 1.32], [0.55, 0.85], [0.95, 0.85]
    ];
    var tris = [];
    for (var i = 1; i + 1 < pts.length; i++) {
      tris.push(cx + pts[0][0] * s, cy + pts[0][1] * s,
                cx + pts[i][0] * s, cy + pts[i][1] * s,
                cx + pts[i + 1][0] * s, cy + pts[i + 1][1] * s);
    }
    return tris;
  }

  function drawGL(v) {
    if (gl.getVertexAttrib &&
        gl.getVertexAttrib(ATTR, gl.VERTEX_ATTRIB_ARRAY_ENABLED))
      return;  // attribute in use by the game; do not disturb it
    var s = Math.max(12, v.h * 0.045);
    var groups = [
      [arrowTris(x - 1.5, y - 1.5, s * 1.18), [0, 0, 0, 1]],
      [arrowTris(x, y, s),
       buttons ? [0.94, 0.71, 0.24, 1] : [1, 1, 1, 1]]
    ];
    var old = {
      prog: gl.getParameter(gl.CURRENT_PROGRAM),
      buf: gl.getParameter(gl.ARRAY_BUFFER_BINDING),
      fb: gl.getParameter(gl.FRAMEBUFFER_BINDING),
      view: gl.getParameter(gl.VIEWPORT),
      blend: [gl.getParameter(gl.BLEND_SRC_RGB),
              gl.getParameter(gl.BLEND_DST_RGB),
              gl.getParameter(gl.BLEND_SRC_ALPHA),
              gl.getParameter(gl.BLEND_DST_ALPHA)]
    };
    var caps = [gl.BLEND, gl.SCISSOR_TEST, gl.DEPTH_TEST,
                gl.STENCIL_TEST, gl.CULL_FACE];
    var on = caps.map(function (c) { return gl.isEnabled(c); });
    var all = [];
    groups.forEach(function (g) { all = all.concat(g[0]); });

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, gl.drawingBufferWidth || v.w,
                gl.drawingBufferHeight || v.h);
    caps.forEach(function (c) { gl.disable(c); });
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(glProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, glBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(all),
                  gl.STREAM_DRAW);
    gl.enableVertexAttribArray(ATTR);
    gl.vertexAttribPointer(ATTR, 2, gl.FLOAT, false, 0, 0);
    gl.uniform2f(glUSize, v.w, v.h);
    var at = 0;
    groups.forEach(function (g) {
      gl.uniform4fv(glUColor, g[1]);
      gl.drawArrays(gl.TRIANGLES, at / 2, g[0].length / 2);
      at += g[0].length;
    });

    gl.disableVertexAttribArray(ATTR);
    gl.bindBuffer(gl.ARRAY_BUFFER, old.buf);
    gl.useProgram(old.prog);
    gl.bindFramebuffer(gl.FRAMEBUFFER, old.fb);
    if (old.view) gl.viewport(old.view[0], old.view[1],
                              old.view[2], old.view[3]);
    gl.blendFuncSeparate(old.blend[0], old.blend[1],
                         old.blend[2], old.blend[3]);
    caps.forEach(function (c, i) {
      if (on[i]) gl.enable(c); else gl.disable(c);
    });
  }

  function draw2D(v) {
    var s = Math.max(12, v.h * 0.045);
    var pts = [
      [0, 0], [0, 1.25], [0.32, 0.95], [0.55, 1.45],
      [0.78, 1.32], [0.55, 0.85], [0.95, 0.85]
    ];
    ctx2d.save();
    ctx2d.beginPath();
    ctx2d.moveTo(x, y);
    for (var i = 1; i < pts.length; i++)
      ctx2d.lineTo(x + pts[i][0] * s, y + pts[i][1] * s);
    ctx2d.closePath();
    ctx2d.fillStyle = buttons ? "#f0b43c" : "#ffffff";
    ctx2d.strokeStyle = "#000000";
    ctx2d.lineWidth = Math.max(1, s / 12);
    ctx2d.fill();
    ctx2d.stroke();
    ctx2d.restore();
  }

  // Fallback for plain browsers: fixed overlay canvas on top.
  function drawOverlay(v) {
    if (overlayFailed) return;
    if (!overlay) {
      if (!v.canvas || !document.body || !document.createElement) return;
      overlay = document.createElement("canvas");
      overlay.width = window.innerWidth || v.w;
      overlay.height = window.innerHeight || v.h;
      overlay.style.position = "fixed";
      overlay.style.left = "0"; overlay.style.top = "0";
      overlay.style.width = "100%"; overlay.style.height = "100%";
      overlay.style.pointerEvents = "none";
      overlay.style.zIndex = "2147483647";
      document.body.appendChild(overlay);
      overlayCtx = overlay.getContext && overlay.getContext("2d");
      if (!overlayCtx) { overlay = null; overlayFailed = true; return; }
    }
    var sx = overlay.width / v.w, sy = overlay.height / v.h;
    var cx = x * sx, cy = y * sy, s = Math.max(10, 14 * sx);
    overlayCtx.clearRect(0, 0, overlay.width, overlay.height);
    overlayCtx.beginPath();
    overlayCtx.moveTo(cx, cy);
    overlayCtx.lineTo(cx, cy + s * 1.25);
    overlayCtx.lineTo(cx + s * 0.32, cy + s * 0.95);
    overlayCtx.lineTo(cx + s * 0.55, cy + s * 1.45);
    overlayCtx.lineTo(cx + s * 0.78, cy + s * 1.32);
    overlayCtx.lineTo(cx + s * 0.55, cy + s * 0.85);
    overlayCtx.lineTo(cx + s * 0.95, cy + s * 0.85);
    overlayCtx.closePath();
    overlayCtx.fillStyle = buttons ? "#f0b43c" : "#ffffff";
    overlayCtx.strokeStyle = "#000000";
    overlayCtx.lineWidth = Math.max(1, sx);
    overlayCtx.fill(); overlayCtx.stroke();
  }

  function drawCursor(v) {
    if (!interacted || !v.canvas) return;
    try {
      if (drawCanvas !== v.canvas) {
        // New canvas: probe its context kind. Only after the user
        // interacted, so the game has surely created its context
        // already (probing first could lock the canvas type).
        drawCanvas = v.canvas; drawKind = null; gl = null; ctx2d = null;
        if (setupGL(v.canvas)) drawKind = "gl";
        else {
          try { ctx2d = v.canvas.getContext("2d"); } catch (e) {}
          if (ctx2d) drawKind = "2d";
        }
      }
      if (drawKind === "gl") { drawGL(v); return; }
      if (drawKind === "2d") { draw2D(v); return; }
    } catch (e) { drawKind = null; }
    try { drawOverlay(v); } catch (e) { overlayFailed = true; }
  }

  function pressed(pad, idx) {
    var b = pad.buttons[idx];
    return !!(b && (b.pressed || b.value > 0.5));
  }

  function schedule() {
    if (typeof requestAnimationFrame === "function")
      requestAnimationFrame(poll);
    else
      setTimeout(function () { poll(Date.now()); }, 16);
  }

  function poll(now) {
    try {
      now = (typeof now === "number" && now) ? now : Date.now();
      var dt = lastTime ? Math.max(0, Math.min(0.05, (now - lastTime) / 1000)) : 0.016;
      lastTime = now;
      var pads = (navigator.getGamepads && navigator.getGamepads()) || [];
      var pad = null;
      for (var i = 0; i < pads.length; i++) {
        if (pads[i] && pads[i].connected) { pad = pads[i]; break; }
      }
      if (pad) {
        var v = view();
        ensureCursor(v);
        var ax = pad.axes[0] || 0, ay = pad.axes[1] || 0;
        var mag = Math.sqrt(ax * ax + ay * ay);
        if (mag > DEADZONE) {
          interacted = true;
          var t = Math.min(1, (mag - DEADZONE) / (1 - DEADZONE));
          var speed = Math.pow(t, 1.5) * SPEED;  // screens/second
          x += (ax / mag) * speed * v.w * dt;
          y += (ay / mag) * speed * v.h * dt;
          ensureCursor(v);
          moveEvents(v);
        }
        // A = left click, B = right click
        var a = pressed(pad, 0), b = pressed(pad, 1);
        if (a || b) interacted = true;
        if (a && !prev[0]) press(v, 0);
        if (!a && prev[0]) release(v, 0);
        if (b && !prev[1]) press(v, 2);
        if (!b && prev[1]) release(v, 2);
        prev[0] = a; prev[1] = b;
        // L2 = wheel up, R2 = wheel down (with repeat while held)
        [6, 7].forEach(function (idx) {
          if (pressed(pad, idx) &&
              now - wheelAt[idx] >= WHEEL_REPEAT_MS) {
            interacted = true;
            wheelAt[idx] = now;
            dispatch("wheel", v, 0, idx === 6 ? -WHEEL_STEP : WHEEL_STEP);
            lastMoveAt = now;
          }
        });
        // Drawn last, on the game canvas, after the game drew (this
        // poll runs after the game's frame callback: see start()).
        drawCursor(v);
      }
    } catch (e) { /* never let one bad frame kill the shim */ }
    schedule();
  }

  window.__r36sMouse = {
    get x() { return x; }, get y() { return y; },
    get buttons() { return buttons; }
  };
  // Start on a timer so the first poll registers for animation frames
  // AFTER the game's own frame callback; from then on, rescheduling at
  // the end of poll keeps the poll (and the cursor drawing) after the
  // game's drawing in every frame. The try/catch + unconditional
  // schedule() in poll keep the loop alive whatever happens.
  if (typeof setTimeout === "function")
    setTimeout(function () { schedule(); }, 0);
  else
    schedule();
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
    meipass = getattr(sys, "_MEIPASS", None)  # PyInstaller (Windows .exe)
    if meipass:
        candidates.append(Path(meipass) / "assets")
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
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        return _extract_tarball(tar_path, dest)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)  # sem runtime parcial
        raise


def _extract_tarball(tar_path, dest):
    import tarfile
    with tarfile.open(tar_path) as tar:
        members = tar.getmembers()
        _check_archive_limits(
            len(members),
            sum(m.size for m in members if m.isfile()))
        total = 0
        for member in members:
            parts = Path(member.name).parts
            if len(parts) < 2:
                continue
            rel = Path(*parts[1:])  # tira a pasta quixjs-VERSION-linux-aarch64/
            target = (dest / rel).resolve()
            if not target.is_relative_to(dest.resolve()):
                continue  # tar slip
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as out:
                    while True:
                        chunk = src.read(1024 * 256)
                        if not chunk:
                            break
                        total += len(chunk)
                        _check_archive_limits(len(members), total)
                        out.write(chunk)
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
    cache_base = (os.environ.get("XDG_CACHE_HOME")
                  or os.environ.get("LOCALAPPDATA")  # Windows
                  or Path.home() / ".cache")
    cache = Path(cache_base) / "html2r36s"
    runtime = cache / f"runtime-aarch64-{QUIXJS_VERSION}"
    if ((runtime / "quixjs.aarch64").is_file()
            and (runtime / "libs.aarch64").is_dir()
            and (runtime / "fonts").is_dir()
            and (runtime / "licenses").is_dir()
            and (runtime / "VERSION").is_file()):
        return runtime  # cache completo; parcial é refeito abaixo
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
            log(tr("runtime_copy_fail", exc=exc))
    log(tr("runtime_download", version=QUIXJS_VERSION))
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
    mouse: bool = False          # analógico esquerdo como mouse
    scaling: str = "sharp"       # sharp | smooth | pixel_perfect
    include_runtime: bool = True
    shrink_images: bool = True
    cover_image: str = ""


def _sh_escape(text):
    """Escapa para dentro de aspas duplas no shell (sem executar $()/crase)."""
    return re.sub(r'([\\"$`])', r"\\\1", str(text))


def _launcher_script(title, portname, index_rel):
    # Mesmo esqueleto dos ports quixjs oficiais do PortMaster.
    launcher_comment = tr("launcher_comment", title=title)
    launcher_running = tr("launcher_running", title=_sh_escape(title))
    index_rel = _sh_escape(index_rel)
    launcher_missing = tr("launcher_missing", portname=portname)
    launcher_gptokeyb = tr("launcher_gptokeyb")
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

# {launcher_comment}

GAMEDIR=/$directory/ports/{portname}
cd $GAMEDIR

> "$GAMEDIR/log.txt" && exec > >(tee "$GAMEDIR/log.txt") 2>&1

echo "{launcher_running}"
$controlfolder/device_info.txt 2> /dev/null
$ESUDO chmod +x "$GAMEDIR/quixjs.${{DEVICE_ARCH}}"

export QUIXJS_FONT="$GAMEDIR/fonts/DejaVuSans-Bold.ttf"
export LD_LIBRARY_PATH="$GAMEDIR/libs.${{DEVICE_ARCH}}:$LD_LIBRARY_PATH"

if [ ! -f "$GAMEDIR/gamedata/{index_rel}" ]; then
  pm_message "{launcher_missing}"
  sleep 8
  pm_finish
  exit 1
fi

{launcher_gptokeyb}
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
    # shims antes de todos os scripts do jogo
    prefix = "../" if not info.game_dir else \
        "../" * (info.game_dir.count("/") + 1)
    shims = []
    if opts.mouse and opts.controls != "launcher":
        shims.append(prefix + "r36s-mouse.js")
    if opts.controls == "auto":
        shims.append(prefix + "r36s-controls.js")
    if shims:
        includes = shims + includes
        if not entry:
            entry = includes.pop(0)

    lines = [
        tr("toml_header", title=title, version=APP_VERSION),
        tr("toml_desc"),
        "",
        "[engine]",
        f"name = {toml_str(info.engine)}",
        f"nwjs = {'true' if info.nwjs else 'false'}",
        f"fps = {opts.fps}",
        f"scaling = {toml_str(opts.scaling)}",
        f"js_memory = 128        {tr('toml_js_memory')}",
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
        'language = "%s"' % ("en" if LANG == "en" else "pt-BR"),
        f"width = {opts.width}",
        f"height = {opts.height}",
    ]
    if opts.shrink_images:
        lines += [
            f'image_scale = "auto"   {tr("toml_image_scale")}', 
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
        f'local_storage = "localstorage.json"  {tr("toml_local_storage")}', 
        "",
        "[controls]",
        "gamepad = true",
        "vibration = true",
    ]
    if opts.controls == "launcher":
        lines += [
            "",
            tr("toml_keys_comment"),
            "[controls.keys]",
            f'"{tr("action_up")}" = "ArrowUp"',
            f'"{tr("action_down")}" = "ArrowDown"',
            f'"{tr("action_left")}" = "ArrowLeft"',
            f'"{tr("action_right")}" = "ArrowRight"',
            f'"{tr("action_confirm")}" = "Enter"',
            f'"{tr("action_cancel")}" = "Escape"',
            f'"{tr("action_z")}" = "Z"',
            f'"{tr("action_x")}" = "X"', 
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
            "desc": opts.description or tr("desc_default", title=title),
            "desc_md": None,
            "inst": tr("inst_text"),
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
    <desc>{xml_escape(xml_safe(opts.description or tr('desc_default', title=title)))}</desc>
    <developer>{xml_escape(xml_safe(opts.developer or tr('unknown_dev')))}</developer>
    <publisher>{xml_escape(xml_safe(opts.developer or tr('unknown_dev')))}</publisher>
    <genre>{xml_escape(genre)}</genre>
    <image>./{portname}/{cover_name}</image>
    <thumbnail>./{portname}/screenshot.png</thumbnail>
  </game>
</gameList>
"""


def _readme_md(info, opts, title, portname):
    controls_txt = tr({"auto": "readme_auto", "launcher": "readme_launcher",
                       "gamepad": "readme_gamepad"}[opts.controls])
    if opts.mouse and opts.controls != "launcher":
        controls_txt += "\n\n" + tr("readme_mouse")
    warnings = ""
    if info.warnings:
        warnings = ("\n## " + tr("readme_warnings_title") + "\n\n"
                    + "\n".join(f"- {w}" for w in info.warnings) + "\n")
    return tr("readme_template", title=title, portname=portname,
              controls=controls_txt, warnings=warnings,
              source=QUIXJS_SOURCE, quixjs_version=QUIXJS_VERSION,
              version=APP_VERSION)

def convert(info, opts, out_zip, log=lambda msg: None):
    """Gera o zip do port. Devolve o caminho do zip."""
    title = safe_title(opts.title or info.title)
    portname = slugify(opts.portname or title)
    try:
        opts.width = int(opts.width)
    except (TypeError, ValueError):
        opts.width = 0
    try:
        opts.height = int(opts.height)
    except (TypeError, ValueError):
        opts.height = 0
    if not 16 <= opts.width <= 3840:
        opts.width = min(max(info.width, 16), 3840)
    if not 16 <= opts.height <= 2160:
        opts.height = min(max(info.height, 16), 2160)
    opts.fps = 30 if opts.fps not in (30, 60) else opts.fps
    if opts.genre not in GENRES:
        opts.genre = "other"
    if opts.controls not in ("auto", "launcher", "gamepad"):
        opts.controls = "auto"
    if opts.scaling not in ("sharp", "smooth", "pixel_perfect"):
        opts.scaling = "sharp"
    opts.description = xml_safe(opts.description)
    opts.developer = xml_safe(opts.developer)
    out_zip = Path(out_zip).expanduser()
    if out_zip.suffix.lower() != ".zip":
        out_zip = out_zip.with_suffix(".zip")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    # nunca destruir o jogo/capa selecionados sobrescrevendo o original
    for protected in (info.source,
                      Path(opts.cover_image).expanduser()
                      if opts.cover_image else None):
        if protected is not None and Path(protected).is_file():
            try:
                same = Path(protected).resolve() == out_zip.resolve()
            except OSError:
                same = False
            if same:
                raise ValueError(tr("output_is_input"))

    log(tr("converting", title=title, portname=portname,
           width=opts.width, height=opts.height, fps=opts.fps,
           controls=opts.controls))

    runtime = ensure_runtime(log) if opts.include_runtime else None

    # staging ao lado do zip de saída (mesmo disco): /tmp costuma ser
    # tmpfs pequeno e um jogo grande encheria a RAM ao copiar
    with tempfile.TemporaryDirectory(prefix=".html2r36s-port-",
                                     dir=out_zip.parent) as tmp:
        stage = Path(tmp)
        port_dir = stage / portname
        gamedata = port_dir / "gamedata"
        gamedata.mkdir(parents=True)

        # arquivos do jogo (sem lixo de sistema/VCS)
        skip_dirs = {"__MACOSX", ".git"}
        copied = 0
        copied_bytes = 0
        stage_resolved = stage.resolve()
        for dirpath, dirnames, filenames in _walk(info.root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            # saída dentro da pasta do jogo: não copiar o próprio staging
            dirnames[:] = [
                d for d in dirnames
                if (Path(dirpath) / d).resolve() != stage_resolved
                and not (Path(dirpath) / d).resolve()
                .is_relative_to(stage_resolved)]
            rel_dir = Path(dirpath).relative_to(info.root)
            for name in filenames:
                if name in (".DS_Store", "Thumbs.db"):
                    continue
                src = Path(dirpath) / name
                if info.single_file and src != info.root / info.index_rel:
                    continue
                try:
                    if src.resolve() == out_zip.resolve():
                        continue  # saída dentro da pasta do jogo
                except OSError:
                    pass
                dest = gamedata / rel_dir / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                copied += 1
                copied_bytes += dest.stat().st_size
                _check_archive_limits(copied, copied_bytes)
        log(tr("game_copied", count=copied, size=human_size(info.total_size)))

        # scripts inline extraídos do index.html
        for name, code in info.inline_scripts.items():
            dest = gamedata / info.game_dir / name if info.game_dir else gamedata / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(code + "\n", encoding="utf-8")

        (gamedata / "save").mkdir(exist_ok=True)
        (gamedata / "save" / ".gitkeep").write_text(
            tr("save_folder_note"), encoding="utf-8")

        if opts.mouse and opts.controls == "launcher":
            log(tr("mouse_launcher_ignored"))
        if opts.mouse and opts.controls != "launcher":
            (port_dir / "r36s-mouse.js").write_text(
                mouse_js(opts.width, opts.height), encoding="utf-8")
        if opts.controls == "auto":
            (port_dir / "r36s-controls.js").write_text(
                controls_js(mouse=opts.mouse), encoding="utf-8")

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
            log(tr("runtime_embedded", version=QUIXJS_VERSION))
        else:
            (port_dir / "VERSION").write_text(QUIXJS_VERSION + "\n")
            log(tr("runtime_missing_warn"))

        # capa / screenshot
        cover_name = "cover.png"
        cover_src = Path(opts.cover_image).expanduser() if opts.cover_image else None
        cover_kind = None
        if cover_src and cover_src.is_file():
            try:
                head = cover_src.read_bytes()[:8]
            except OSError:
                head = b""
            if head.startswith(b"\x89PNG\r\n\x1a\n"):
                cover_kind = "png"
            elif head.startswith(b"\xff\xd8\xff"):
                cover_kind = "jpg"
        if cover_kind:
            cover_name = "cover." + cover_kind
            shutil.copy2(cover_src, port_dir / cover_name)
            if cover_kind == "png":
                shutil.copy2(cover_src, port_dir / "screenshot.png")
            else:
                # screenshot.png precisa ser PNG de verdade
                write_png_placeholder(port_dir / "screenshot.png", title)
        else:
            if opts.cover_image:
                log(tr("cover_invalid"))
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
                zi = zipfile.ZipInfo.from_file(path, arc)
                zi.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o755 if os.access(path, os.X_OK) else 0o644
                zi.external_attr = mode << 16
                with open(path, "rb") as fh:
                    with z.open(zi, "w", force_zip64=True) as dest:
                        shutil.copyfileobj(fh, dest, 1024 * 256)

    log(tr("done", path=out_zip, size=human_size(out_zip.stat().st_size)))
    log(tr("install_hint"))
    return out_zip


def describe(info):
    lines = [
        tr("detected_title", title=info.title),
        tr("engine_line", engine=info.engine,
           nwjs=" (nw.js)" if info.nwjs else ""),
        tr("logical_res", width=info.width, height=info.height,
           canvas=info.canvas_id),
        tr("files_scripts", count=info.file_count,
           size=human_size(info.total_size), scripts=len(info.scripts)),
    ]
    for note in info.notes:
        lines.append(f"• {note}")
    for warning in info.warnings:
        lines.append(f"⚠ {warning}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------

def run_cli(argv, allow_gui=True):
    parser = argparse.ArgumentParser(prog="html2r36s",
                                     description=tr("cli_desc"))
    parser.add_argument("entrada", nargs="?", metavar="INPUT",
                        help=tr("cli_input"))
    parser.add_argument("-o", "--output", "--saida", dest="saida",
                        help=tr("cli_output"))
    parser.add_argument("--lang", default=LANG, choices=("en", "pt"),
                        help=tr("cli_lang"))
    parser.add_argument("--title", default="", help=tr("cli_title"))
    parser.add_argument("--portname", default="", help=tr("cli_portname"))
    parser.add_argument("--width", type=int, default=0)
    parser.add_argument("--height", type=int, default=0)
    parser.add_argument("--fps", type=int, choices=(30, 60), default=60)
    parser.add_argument("--genre", default="other", choices=GENRES)
    parser.add_argument("--description", default="")
    parser.add_argument("--developer", default="")
    parser.add_argument("--controls", default="auto",
                        choices=("auto", "launcher", "gamepad"),
                        help=tr("cli_controls"))
    parser.add_argument("--mouse", action=argparse.BooleanOptionalAction,
                        default=False, help=tr("cli_mouse"))
    parser.add_argument("--scaling", default="sharp",
                        choices=("sharp", "smooth", "pixel_perfect"))
    parser.add_argument("--cover", default="", help=tr("cli_cover"))
    parser.add_argument("--no-runtime", action="store_true",
                        help=tr("cli_no_runtime"))
    parser.add_argument("--no-shrink-images", action="store_true")
    parser.add_argument("--analyze-only", action="store_true",
                        help=tr("cli_analyze"))
    parser.add_argument("--version", action="version",
                        version=f"{APP_NAME} {APP_VERSION} (quixjs {QUIXJS_VERSION})")
    args = parser.parse_args(argv)
    set_lang(args.lang)

    if not args.entrada:
        if not allow_gui:
            parser.error("INPUT is required")
        return run_gui()

    info = analyze_game(args.entrada)
    try:
        print(describe(info))
        if args.analyze_only:
            return 0
        opts = ConvertOptions(
            title=args.title, portname=args.portname, width=args.width,
            height=args.height, fps=args.fps, genre=args.genre,
            description=args.description, developer=args.developer,
            controls=args.controls, mouse=args.mouse, scaling=args.scaling,
            include_runtime=not args.no_runtime,
            shrink_images=not args.no_shrink_images, cover_image=args.cover)
        out = args.saida or f"{slugify(args.title or info.title)}.zip"
        convert(info, opts, out, log=print)
        return 0
    finally:
        info.cleanup()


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
        print(tr("gtk_missing", exc=exc), file=sys.stderr)
        return 2
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print(tr("no_display"), file=sys.stderr)
        return 2

    import threading

    # libadwaita não é usado de propósito: não está no cache apt do build
    # e embuti-la no AppImage (lib + typelib + schemas) inchava o pacote e
    # arriscava quebrar em distros com glibc antiga. GTK4 puro com CSS,
    # frames e ícones simbólicos do tema Adwaita já embutido dá o mesmo
    # acabamento sem dependência nova.
    state = {"info": None, "busy": False, "analyzing": False,
             "source": None, "gen": 0, "ui": None}

    app = Gtk.Application(application_id="br.html2r36s.HTML2R36S")

    css = Gtk.CssProvider()
    css.load_from_data(b"""
        .section-title { font-weight: bold; font-size: 1.02em; }
        frame.section > border { border-radius: 12px; }
        .convert-button { padding: 12px; font-weight: bold;
                          font-size: 1.05em; }
        .status-label { font-weight: 600; }
        textview.report { font-size: 0.98em; }
        textview.log { font-family: monospace; font-size: 0.9em; }
    """)
    css_done = [False]

    def icon_button(icon_name, label):
        button = Gtk.Button()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_halign(Gtk.Align.CENTER)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=label))
        button.set_child(box)
        return button

    def build_window(saved=None):
        saved = saved or {}
        ui = {"alive": True}
        state["ui"] = ui
        window = Gtk.ApplicationWindow(application=app)
        ui["window"] = window
        window.set_title(tr("window_title", app=APP_NAME))
        window.set_default_size(820, 900)

        def on_destroy(_win):
            ui["alive"] = False
            if state["ui"] is ui:
                state["ui"] = None
        window.connect("destroy", on_destroy)

        # --- cabeçalho ---
        header = Gtk.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            spacing=10)
        app_icon = Gtk.Image.new_from_icon_name(
            "applications-games-symbolic")
        app_icon.set_pixel_size(28)
        title_box.append(app_icon)
        title_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        title_text.append(Gtk.Label(label=f"<b>{APP_NAME}</b>",
                                    use_markup=True, xalign=0))
        subtitle = Gtk.Label(label=tr("subtitle"), xalign=0)
        subtitle.add_css_class("dim-label")
        title_text.append(subtitle)
        title_box.append(title_text)
        header.set_title_widget(title_box)
        lang_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                           spacing=6)
        lang_box.append(Gtk.Label(label=tr("language_label")))
        lang_drop = Gtk.DropDown(
            model=Gtk.StringList.new(["English", "Português"]))
        lang_drop.set_selected(0 if LANG == "en" else 1)
        lang_box.append(lang_drop)
        header.pack_end(lang_box)
        window.set_titlebar(header)

        if not css_done[0]:
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), css,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            css_done[0] = True

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        root_box.set_margin_top(16)
        root_box.set_margin_bottom(16)
        root_box.set_margin_start(18)
        root_box.set_margin_end(18)
        scrolled.set_child(root_box)
        window.set_child(scrolled)

        def section(icon_name, text):
            frame = Gtk.Frame()
            frame.add_css_class("section")
            label_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=6)
            label_box.set_margin_start(6)
            label_box.set_margin_end(6)
            label_box.append(Gtk.Image.new_from_icon_name(icon_name))
            label = Gtk.Label(label=text)
            label.add_css_class("section-title")
            label_box.append(label)
            frame.set_label_widget(label_box)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                            spacing=10)
            inner.set_margin_top(9)
            inner.set_margin_bottom(9)
            inner.set_margin_start(14)
            inner.set_margin_end(14)
            frame.set_child(inner)
            root_box.append(frame)
            return inner

        def entry_row(placeholder=""):
            entry = Gtk.Entry()
            entry.set_placeholder_text(placeholder)
            entry.set_hexpand(True)
            return entry

        # --- relatório + log (definidos cedo: usados por tudo) ---
        def text_view(css_class, min_height):
            view = Gtk.TextView()
            view.set_editable(False)
            view.set_cursor_visible(False)
            view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            view.set_left_margin(10)
            view.set_right_margin(10)
            view.set_top_margin(8)
            view.set_bottom_margin(8)
            view.add_css_class(css_class)
            scroll = Gtk.ScrolledWindow()
            scroll.set_min_content_height(min_height)
            scroll.set_child(view)
            scroll.add_css_class("card")
            return view, scroll

        report_view, report_scroll = text_view("report", 80)
        report_buffer = report_view.get_buffer()
        log_view, log_scroll = text_view("log", 84)
        log_scroll.set_vexpand(True)
        log_buffer = log_view.get_buffer()

        def set_report(text):
            report_buffer.set_text(text)

        def log(msg):
            def append():
                if not ui["alive"] or state["ui"] is not ui:
                    return False
                end = log_buffer.get_end_iter()
                log_buffer.insert(end, str(msg) + "\n")
                mark = log_buffer.create_mark(
                    None, log_buffer.get_end_iter(), False)
                log_view.scroll_mark_onscreen(mark)
                log_buffer.delete_mark(mark)
                return False
            GLib.idle_add(append)

        # --- status / progresso ---
        spinner = Gtk.Spinner()
        status_label = Gtk.Label(label=tr("status_ready"), xalign=0)
        status_label.add_css_class("status-label")
        progress = Gtk.ProgressBar()
        progress.set_hexpand(True)
        progress.set_show_text(False)
        progress.set_valign(Gtk.Align.CENTER)

        def set_status(text, spinning=False):
            status_label.set_text(text)
            if spinning:
                spinner.start()
            else:
                spinner.stop()
                progress.set_fraction(0)

        def pulse():
            if (state["busy"] or state["analyzing"]) \
                    and ui["alive"] and state["ui"] is ui:
                progress.pulse()
                return True
            progress.set_fraction(0)
            return False

        def refresh_sensitivity():
            idle = not state["busy"] and not state["analyzing"]
            for widget in ui.get("lockable", []):
                widget.set_sensitive(idle)
            convert_btn.set_sensitive(idle)

        def show_error(message):
            ui["log_expander"].set_expanded(True)
            log(tr("error_prefix", message=message))
            set_status(tr("status_ready"))
            if ui["alive"]:
                try:
                    dialog = Gtk.AlertDialog(message=str(message))
                    dialog.show(window)
                except Exception:  # noqa: BLE001 - GTK4 antigo
                    pass

        # --- 1. origem ---
        box1 = section("folder-open-symbolic", tr("section1"))
        source_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                             spacing=8)
        source_entry = entry_row(tr("source_placeholder"))
        folder_btn = icon_button("folder-open-symbolic", tr("folder_btn"))
        file_btn = icon_button("document-open-symbolic", tr("file_btn"))
        source_row.append(source_entry)
        source_row.append(folder_btn)
        source_row.append(file_btn)
        box1.append(source_row)
        hint = Gtk.Label(label=tr("hint"), xalign=0)
        hint.add_css_class("dim-label")
        hint.set_wrap(True)
        box1.append(hint)

        # relatório de compatibilidade (estado vazio amigável)
        box_report = section("dialog-information-symbolic",
                             tr("report_title"))
        box_report.append(report_scroll)
        set_report(tr("empty_state"))

        # --- 2. dados do port ---
        box2 = section("emblem-ok-symbolic", tr("section2"))
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        box2.append(grid)

        def grid_field(row, col, label_text, widget, span=1):
            label = Gtk.Label(label=label_text, xalign=1)
            grid.attach(label, col, row, 1, 1)
            widget.set_hexpand(True)
            grid.attach(widget, col + 1, row, span, 1)
            return widget

        title_entry = grid_field(0, 0, tr("title_label"),
                                 entry_row(tr("title_placeholder")))
        portname_entry = grid_field(0, 2, tr("portname_label"),
                                    entry_row(tr("portname_placeholder")))

        def spin(value, low, high):
            adj = Gtk.Adjustment(value=value, lower=low, upper=high,
                                 step_increment=1, page_increment=10)
            return Gtk.SpinButton(adjustment=adj, numeric=True)

        width_spin = grid_field(1, 0, tr("width_label"), spin(640, 64, 3840))
        height_spin = grid_field(1, 2, tr("height_label"),
                                 spin(480, 64, 2160))

        fps_drop = Gtk.DropDown(model=Gtk.StringList.new(["60", "30"]))
        grid_field(2, 0, "FPS:", fps_drop)
        genre_drop = Gtk.DropDown(model=Gtk.StringList.new(
            [GENRE_LABELS[LANG][g] for g in GENRES]))
        genre_drop.set_selected(GENRES.index("other"))
        grid_field(2, 2, tr("genre_label"), genre_drop)

        desc_entry = grid_field(3, 0, tr("desc_label"),
                                entry_row(tr("optional")))
        dev_entry = grid_field(3, 2, tr("dev_label"),
                               entry_row(tr("optional")))

        controls_drop = Gtk.DropDown(model=Gtk.StringList.new([
            tr("controls_auto"), tr("controls_launcher"),
            tr("controls_gamepad"),
        ]))
        grid_field(4, 0, tr("controls_label"), controls_drop, span=3)

        scaling_drop = Gtk.DropDown(model=Gtk.StringList.new([
            tr("scaling_sharp"), tr("scaling_smooth"), tr("scaling_pixel"),
        ]))
        scaling_drop.set_valign(Gtk.Align.CENTER)
        grid_field(5, 0, tr("scaling_label"), scaling_drop)

        checks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        runtime_check = Gtk.CheckButton(label=tr("runtime_check"),
                                        active=True)
        shrink_check = Gtk.CheckButton(label=tr("shrink_check"),
                                       active=True)
        mouse_check = Gtk.CheckButton(label=tr("mouse_check"))
        checks.append(runtime_check)
        checks.append(shrink_check)
        checks.append(mouse_check)
        grid.attach(checks, 2, 5, 2, 1)

        def on_controls_changed(drop, _param):
            # launcher: mouse não se aplica (botões mapeados no menu)
            mouse_check.set_sensitive(drop.get_selected() != 1)

        controls_drop.connect("notify::selected", on_controls_changed)

        cover_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            spacing=8)
        cover_label = Gtk.Label(label=tr("cover_label"), xalign=1)
        cover_entry = entry_row(tr("cover_placeholder"))
        cover_btn = icon_button("image-x-generic-symbolic",
                                tr("image_btn"))
        cover_row.append(cover_label)
        cover_row.append(cover_entry)
        cover_row.append(cover_btn)
        box2.append(cover_row)

        # --- 3. saída ---
        box3 = section("document-save-symbolic", tr("section3"))
        out_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=8)
        out_entry = entry_row(tr("out_placeholder"))
        save_btn = icon_button("document-save-as-symbolic", tr("save_btn"))
        out_row.append(out_entry)
        out_row.append(save_btn)
        box3.append(out_row)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                             spacing=10)
        status_row.append(spinner)
        status_row.append(status_label)
        status_row.append(progress)
        box3.append(status_row)

        convert_btn = icon_button("media-playback-start-symbolic",
                                  tr("convert_btn"))
        convert_btn.add_css_class("suggested-action")
        convert_btn.add_css_class("convert-button")
        box3.append(convert_btn)

        # log recolhido: relatório + status já contam a história; o log
        # abre sozinho ao converter ou quando algo dá errado
        log_expander = Gtk.Expander(label=tr("log_title"))
        log_expander.set_child(log_scroll)
        root_box.append(log_expander)
        ui["log_expander"] = log_expander

        ui["lockable"] = [source_entry, folder_btn, file_btn, cover_btn,
                          save_btn, lang_drop]

        # --- campos salvos (troca de idioma sem reiniciar o processo) ---
        def save_fields():
            start, end = log_buffer.get_bounds()
            rstart, rend = report_buffer.get_bounds()
            return {
                "source": source_entry.get_text(),
                "title": title_entry.get_text(),
                "portname": portname_entry.get_text(),
                "width": width_spin.get_value(),
                "height": height_spin.get_value(),
                "fps": fps_drop.get_selected(),
                "genre": genre_drop.get_selected(),
                "desc": desc_entry.get_text(),
                "dev": dev_entry.get_text(),
                "controls": controls_drop.get_selected(),
                "scaling": scaling_drop.get_selected(),
                "runtime": runtime_check.get_active(),
                "shrink": shrink_check.get_active(),
                "mouse": mouse_check.get_active(),
                "cover": cover_entry.get_text(),
                "out": out_entry.get_text(),
                "log": log_buffer.get_text(start, end, False),
                "report": report_buffer.get_text(rstart, rend, False),
            }

        def restore_fields(fields):
            source_entry.set_text(fields.get("source", ""))
            title_entry.set_text(fields.get("title", ""))
            portname_entry.set_text(fields.get("portname", ""))
            width_spin.set_value(fields.get("width", 640))
            height_spin.set_value(fields.get("height", 480))
            fps_drop.set_selected(fields.get("fps", 0))
            genre_drop.set_selected(fields.get("genre",
                                               GENRES.index("other")))
            desc_entry.set_text(fields.get("desc", ""))
            dev_entry.set_text(fields.get("dev", ""))
            controls_drop.set_selected(fields.get("controls", 0))
            scaling_drop.set_selected(fields.get("scaling", 0))
            runtime_check.set_active(fields.get("runtime", True))
            shrink_check.set_active(fields.get("shrink", True))
            mouse_check.set_active(fields.get("mouse", False))
            on_controls_changed(controls_drop, None)
            cover_entry.set_text(fields.get("cover", ""))
            out_entry.set_text(fields.get("out", ""))
            if fields.get("report"):
                set_report(fields["report"])
            if fields.get("log"):
                log_buffer.set_text(fields["log"])

        def on_language_changed(drop, _param):
            new_lang = ["en", "pt"][drop.get_selected()]
            if state["busy"] or state["analyzing"]:
                # não reconstruir a janela com worker rodando; desfaz a
                # seleção para o seletor não mentir o idioma atual
                drop.set_selected(0 if LANG == "en" else 1)
                return
            if new_lang == LANG:
                return
            fields = save_fields()
            set_lang(new_lang)
            new_window = build_window(fields)
            new_window.present()
            window.destroy()

        lang_drop.connect("notify::selected", on_language_changed)

        # --- análise (fora da thread da UI, resultado obsoleto descartado)
        def apply_info(info, gen):
            if gen != state["gen"] or state["ui"] is not ui \
                    or not ui["alive"]:
                info.cleanup()
                return False
            state["analyzing"] = False
            old = state["info"]
            if old is not None and old is not info:
                old.cleanup()  # extração do jogo anterior não vaza
            state["info"] = info
            state["source"] = str(info.source)
            title_entry.set_text(info.title)
            portname_entry.set_text(info.portname)
            width_spin.set_value(info.width)
            height_spin.set_value(info.height)
            # campos do jogo anterior não vazam para o novo
            desc_entry.set_text("")
            dev_entry.set_text("")
            cover_entry.set_text("")
            out_entry.set_text(str(Path.home() / f"{info.portname}.zip"))
            set_report(describe(info))
            log(describe(info).splitlines()[0])
            set_status(tr("status_ready"))
            refresh_sensitivity()
            return False

        def analyze_failed(message, gen):
            if gen != state["gen"] or state["ui"] is not ui:
                return False
            state["analyzing"] = False
            if state["info"] is not None:
                state["info"].cleanup()
            state["info"] = None
            state["source"] = None
            set_report(tr("empty_state"))
            refresh_sensitivity()
            show_error(message)
            return False

        def analyze(path):
            if not path or state["busy"] or state["analyzing"]:
                return
            source_entry.set_text(str(path))
            state["gen"] += 1
            gen = state["gen"]
            state["analyzing"] = True
            set_status(tr("status_analyzing"), spinning=True)
            refresh_sensitivity()
            GLib.timeout_add(120, pulse)

            def work():
                try:
                    info = analyze_game(path)
                except Exception as exc:  # noqa: BLE001
                    GLib.idle_add(analyze_failed, str(exc), gen)
                    return
                GLib.idle_add(apply_info, info, gen)

            threading.Thread(target=work, daemon=True).start()

        def file_filter(name, patterns):
            f = Gtk.FileFilter()
            f.set_name(name)
            for pattern in patterns:
                f.add_pattern(pattern)
            return f

        def on_folder_clicked(_btn):
            dialog = Gtk.FileDialog(title=tr("folder_dialog"), modal=True)
            dialog.select_folder(window, None,
                                 lambda d, r: _folder_done(d, r))

        def _folder_done(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder and folder.get_path():
                analyze(folder.get_path())

        def on_file_clicked(_btn):
            dialog = Gtk.FileDialog(title=tr("file_dialog"), modal=True)
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(file_filter(tr("filter_games"),
                                       ["*.zip", "*.html", "*.htm"]))
            filters.append(file_filter(tr("filter_all"), ["*"]))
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
            dialog = Gtk.FileDialog(title=tr("cover_dialog"), modal=True)
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(file_filter(tr("filter_images"),
                                       ["*.png", "*.jpg", "*.jpeg"]))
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
            dialog = Gtk.FileDialog(title=tr("save_dialog"), modal=True)
            name = portname_entry.get_text().strip() or tr("mygame_slug")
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
            if state["busy"] or state["analyzing"]:
                return False
            if isinstance(value, Gio.File) and value.get_path():
                analyze(value.get_path())
                return True
            return False

        drop.connect("drop", on_drop)
        window.add_controller(drop)

        # --- conversão ---
        def on_convert_clicked(_btn):
            if state["busy"] or state["analyzing"]:
                return
            info = state["info"]
            path = source_entry.get_text().strip()
            if info is None or (path and path != state["source"]):
                # caminho editado depois da análise: reanalisa antes
                if path:
                    analyze(path)
                    log(tr("analyzing_log"))
                else:
                    show_error(tr("select_first"))
                return
            out = out_entry.get_text().strip()
            if not out:
                show_error(tr("choose_out"))
                return
            controls = ["auto", "launcher",
                        "gamepad"][controls_drop.get_selected()]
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
                controls=controls, mouse=mouse_check.get_active(),
                scaling=scaling,
                include_runtime=runtime_check.get_active(),
                shrink_images=shrink_check.get_active(),
                cover_image=cover_entry.get_text())
            state["busy"] = True
            ui["log_expander"].set_expanded(True)
            set_status(tr("status_converting"), spinning=True)
            refresh_sensitivity()
            GLib.timeout_add(120, pulse)

            def finish(ok, message):
                state["busy"] = False
                if state["ui"] is not ui or not ui["alive"]:
                    return False
                refresh_sensitivity()
                if ok:
                    progress.set_fraction(1.0)
                    set_status(tr("status_done"))
                    progress.set_fraction(1.0)
                    log(tr("port_created", path=message))
                    log(tr("install_instructions_log"))
                    try:
                        dialog = Gtk.AlertDialog(
                            message=tr("port_created", path=message))
                        dialog.show(window)
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    set_status(tr("status_ready"))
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

        if saved:
            restore_fields(saved)
        else:
            log(tr("welcome_log", app=APP_NAME, version=APP_VERSION,
                   quixjs=QUIXJS_VERSION))
            log(tr("select_to_start"))
        refresh_sensitivity()
        return window

    def on_activate(application):
        window = application.get_active_window()
        if window is None:
            window = build_window()
        window.present()

    app.connect("activate", on_activate)
    return app.run([])

def main():
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):  # --lang antes do argparse (p/ o --help)
        if arg == "--lang" and i + 1 < len(argv):
            set_lang(argv[i + 1])
        elif arg.startswith("--lang="):
            set_lang(arg.split("=", 1)[1])
    try:
        return run_cli(argv)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(tr("error_prefix", message=exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
