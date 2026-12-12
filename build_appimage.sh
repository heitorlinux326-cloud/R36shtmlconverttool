#!/bin/bash
# Monta o HTML2R36S-<versão>-x86_64.AppImage (interface GTK4)
# Pré-requisitos:
#   - research/pbs/python/   python-build-standalone 3.12 x86_64
#   - research/appimagetool-x86_64.AppImage
#   - src/assets/runtime-aarch64/  (quixjs aarch64, do tarball oficial)
#   - GTK4 + PyGObject instalados no sistema de build (Ubuntu 24.04):
#       sudo apt install python3-gi python3-cairo gir1.2-gtk-4.0
#     As bibliotecas GTK4 são copiadas para dentro do AppImage; por isso a
#     interface gráfica pede glibc >= 2.39 (Ubuntu 24.04+, Debian 13,
#     Arch/CachyOS, Fedora 40+). A linha de comando roda em sistemas mais
#     antigos.
set -euo pipefail
cd "$(dirname "$0")"

VERSION="1.3.0"
APPDIR="build/HTML2R36S.AppDir"
OUT="dist/HTML2R36S-${VERSION}-x86_64.AppImage"
SYS_LIB="/usr/lib/x86_64-linux-gnu"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" \
         "$APPDIR/usr/share/html2r36s/assets" "$APPDIR/usr/share/doc/html2r36s" dist

# --- Python embutido (enxuto, sem Tkinter) ----------------------------------
PBS="research/pbs/python"
cp "$PBS/bin/python3.12" "$APPDIR/usr/bin/"
ln -sf python3.12 "$APPDIR/usr/bin/python3"
cp "$PBS/lib/libpython3.12.so.1.0" "$APPDIR/usr/lib/"
cp -r "$PBS/lib/python3.12" "$APPDIR/usr/lib/"
rm -rf "$APPDIR/usr/lib/python3.12/test" \
       "$APPDIR/usr/lib/python3.12/idlelib" \
       "$APPDIR/usr/lib/python3.12/ensurepip" \
       "$APPDIR/usr/lib/python3.12/lib2to3" \
       "$APPDIR/usr/lib/python3.12/pydoc_data" \
       "$APPDIR/usr/lib/python3.12/site-packages" \
       "$APPDIR/usr/lib/python3.12/tkinter" \
       "$APPDIR/usr/lib/python3.12/config-3.12-x86_64-linux-gnu"
find "$APPDIR/usr/lib/python3.12" -name '__pycache__' -type d -prune -exec rm -rf {} +
strip "$APPDIR/usr/bin/python3.12" "$APPDIR/usr/lib/libpython3.12.so.1.0" || true

# --- GTK4 + PyGObject embutidos ---------------------------------------------
# módulos Python gi/ e cairo/ (compilados p/ CPython 3.12 do sistema)
cp -r /usr/lib/python3/dist-packages/gi "$APPDIR/usr/lib/python3.12/"
cp -r /usr/lib/python3/dist-packages/cairo "$APPDIR/usr/lib/python3.12/"
find "$APPDIR/usr/lib/python3.12/gi" "$APPDIR/usr/lib/python3.12/cairo" \
     -name '__pycache__' -type d -prune -exec rm -rf {} +

# typelibs do GObject Introspection
mkdir -p "$APPDIR/usr/lib/girepository-1.0"
cp "$SYS_LIB"/girepository-1.0/*.typelib "$APPDIR/usr/lib/girepository-1.0/"

# loaders do gdk-pixbuf (png/jpeg/...) + ferramenta p/ gerar o cache
mkdir -p "$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders"
cp "$SYS_LIB"/gdk-pixbuf-2.0/2.10.0/loaders/*.so \
   "$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders/"
cp /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders \
   "$APPDIR/usr/bin/" 2>/dev/null || true

# schemas do GSettings que o GTK4 consulta
mkdir -p "$APPDIR/usr/share/glib-2.0/schemas"
cp /usr/share/glib-2.0/schemas/org.gtk*.xml \
   "$APPDIR/usr/share/glib-2.0/schemas/" 2>/dev/null || true
glib-compile-schemas "$APPDIR/usr/share/glib-2.0/schemas" || true

# temas de ícones (se instalados no sistema de build)
for theme in Adwaita hicolor; do
  if [ -d "/usr/share/icons/$theme" ]; then
    mkdir -p "$APPDIR/usr/share/icons"
    cp -r "/usr/share/icons/$theme" "$APPDIR/usr/share/icons/"
  fi
done
# corta tamanhos grandes do Adwaita que a interface não usa
rm -rf "$APPDIR/usr/share/icons/Adwaita/cursors" \
       "$APPDIR/usr/share/icons/Adwaita/512x512" \
       "$APPDIR/usr/share/icons/Adwaita/256x256" \
       "$APPDIR/usr/share/icons/Adwaita/128x128" \
       "$APPDIR/usr/share/icons/Adwaita/96x96" 2>/dev/null || true

# fechamento de bibliotecas compartilhadas (ldd) do GTK e dos módulos gi,
# exceto a libc e cia. (essas vêm do sistema do usuário)
python3 - "$APPDIR" <<'PY'
import os, re, shutil, subprocess, sys
from pathlib import Path
appdir = Path(sys.argv[1])
dest = appdir / "usr/lib"
seeds = [
    "/usr/lib/x86_64-linux-gnu/libgtk-4.so.1",
    "/usr/lib/x86_64-linux-gnu/libgdk_pixbuf-2.0.so.0",
]
seeds += [str(p) for p in (appdir / "usr/lib/python3.12/gi").glob("*.so")]
seeds += [str(p) for p in (appdir / "usr/lib/python3.12/cairo").glob("*.so")]
seeds += [str(p) for p in (appdir / "usr/lib/gdk-pixbuf-2.0/2.10.0/loaders").glob("*.so")]
skip = re.compile(r"^(libc|libm|libpthread|libdl|librt|libresolv|libutil)\.so|^ld-linux")
found = {}
for seed in seeds:  # as próprias libs-semente do sistema também entram
    if seed.startswith("/usr/"):
        found[os.path.basename(seed)] = seed
for seed in seeds:
    out = subprocess.run(["ldd", seed], capture_output=True, text=True).stdout
    for line in out.splitlines():
        m = re.search(r"^\s*(\S+)\s+=>\s+(\S+)", line)
        if m and not skip.match(m.group(1)):
            found[m.group(1)] = m.group(2)
for name, path in sorted(found.items()):
    if (dest / name).exists():
        continue
    shutil.copy2(path, dest / name)
    print("lib:", name)
PY
# strip nas libs copiadas (mantém símbolos dinâmicos)
find "$APPDIR/usr/lib" -maxdepth 1 -name '*.so*' -exec strip {} + 2>/dev/null || true

# --- O aplicativo -----------------------------------------------------------
cp src/html2r36s.py "$APPDIR/usr/share/html2r36s/"
cp -r src/assets/runtime-aarch64 "$APPDIR/usr/share/html2r36s/assets/"
cp README.md "$APPDIR/usr/share/doc/html2r36s/"
chmod +x "$APPDIR/usr/share/html2r36s/assets/runtime-aarch64/quixjs.aarch64"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/bash
HERE="$(dirname "$(readlink -f "$0")")"
# O mount FUSE do AppImage pode cair no meio do uso em alguns sistemas
# ("Ponto final de transporte não está conectado" + "Erro no barramento"),
# inclusive durante a cópia inicial. Por isso, na primeira execução o
# AppRun se re-executa com --appimage-extract-and-run (extrai sem FUSE),
# copia o app para o cache do usuário e roda de lá. Nas próximas, vai
# direto para a cópia em cache.
if [ -z "${HTML2R36S_EXTRACTED:-}" ] && [ -n "${APPIMAGE:-}" ]; then
  CACHE_BASE="${XDG_CACHE_HOME:-$HOME/.cache}/html2r36s"
  DEST="$CACHE_BASE/app-__VERSION__"
  if [ -x "$DEST/AppRun" ]; then
    HTML2R36S_EXTRACTED=1 exec "$DEST/AppRun" "$@"
  fi
  if [ -z "${HTML2R36S_EXTRACT_RUN:-}" ]; then
    HTML2R36S_EXTRACT_RUN=1 exec "$APPIMAGE" --appimage-extract-and-run "$@"
  fi
  # aqui já estamos na cópia extraída (sem FUSE): instala no cache
  TMP_DEST="$CACHE_BASE/.app-__VERSION__.tmp.$$"
  rm -rf "$TMP_DEST"
  if mkdir -p "$TMP_DEST" && cp -a "$HERE/." "$TMP_DEST/" 2>/dev/null; then
    rm -rf "$DEST"
    mv "$TMP_DEST" "$DEST" 2>/dev/null || rm -rf "$TMP_DEST"
  else
    rm -rf "$TMP_DEST"
  fi
  if [ -x "$DEST/AppRun" ]; then
    HTML2R36S_EXTRACTED=1 exec "$DEST/AppRun" "$@"
  fi
  # se a cópia falhar, segue rodando da pasta extraída temporária
fi
export HTML2R36S_ASSETS="$HERE/usr/share/html2r36s/assets"
export LD_LIBRARY_PATH="$HERE/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export GI_TYPELIB_PATH="$HERE/usr/lib/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$HERE/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GDK_PIXBUF_MODULEDIR="$HERE/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders"
# cache de loaders do gdk-pixbuf (caminhos absolutos: um por localização
# do app, para não apontar para um mount FUSE antigo)
if [ -x "$HERE/usr/bin/gdk-pixbuf-query-loaders" ]; then
  CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/html2r36s"
  LOADERS_CACHE="$CACHE_DIR/loaders-$(printf '%s' "$HERE" | cksum | cut -d' ' -f1).cache"
  if [ ! -f "$LOADERS_CACHE" ]; then
    mkdir -p "$CACHE_DIR" 2>/dev/null && \
      "$HERE/usr/bin/gdk-pixbuf-query-loaders" > "$LOADERS_CACHE" 2>/dev/null
  fi
  [ -f "$LOADERS_CACHE" ] && \
    export GDK_PIXBUF_MODULE_FILE="$LOADERS_CACHE"
fi
exec "$HERE/usr/bin/python3" "$HERE/usr/share/html2r36s/html2r36s.py" "$@"
EOF
sed -i "s/__VERSION__/$VERSION/g" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/html2r36s.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=HTML2R36S
Comment=Converte jogos HTML5 para ports do PortMaster do R36S
Exec=AppRun
Icon=html2r36s
Categories=Game;
Terminal=false
EOF

# --- Ícone 256x256 (PNG gerado com a stdlib) --------------------------------
python3 - "$APPDIR/html2r36s.png" <<'PY'
import struct, sys, zlib
w = h = 256
rows = []
for y in range(h):
    row = bytearray(b"\x00")
    for x in range(w):
        if x < 8 or x >= w - 8 or y < 8 or y >= h - 8:
            px = (240, 180, 60)
        elif 38 < x < 218 and 48 < y < 183:
            px = (24, 32, 56)
        elif (x - 128) ** 2 + (y - 105) ** 2 < 34 ** 2:
            px = (245, 200, 80)
        elif 196 < y < 210 and 78 < x < 178:
            px = (220, 220, 230)
        else:
            px = (16, 20, 38)
        row += bytes(px)
    rows.append(bytes(row))
def chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
png = (b"\x89PNG\r\n\x1a\n"
       + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
       + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
       + chunk(b"IEND", b""))
open(sys.argv[1], "wb").write(png)
PY
cp "$APPDIR/html2r36s.png" "$APPDIR/.DirIcon"

# --- Gera o AppImage ----------------------------------------------------------
chmod -R a+rX "$APPDIR"
find "$APPDIR" -type d -exec chmod g-s {} +
ARCH=x86_64 research/appimagetool-x86_64.AppImage \
    --appimage-extract-and-run "$APPDIR" "$OUT"
chmod +x "$OUT"
ls -lh "$OUT"
