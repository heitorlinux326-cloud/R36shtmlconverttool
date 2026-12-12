#!/usr/bin/env bash
# Gera o pacote .deb do HTML2R36S com dpkg-deb --build (sem debhelper).
#
# Layout instalado:
#   /usr/bin/html2r36s                              lancador (relocavel)
#   /usr/lib/html2r36s/html2r36s.py                 nucleo (src/)
#   /usr/lib/html2r36s/assets/runtime-aarch64/...   runtime quixjs
#   /usr/share/applications/html2r36s.desktop
#   /usr/share/icons/hicolor/{scalable,256x256}/apps/html2r36s.{svg,png}
#   /usr/share/doc/html2r36s/{copyright,changelog.gz}
#
# O nucleo localiza o runtime sozinho nesse layout: assets_dir() procura
# <pasta do html2r36s.py>/assets e tambem respeita HTML2R36S_ASSETS, que o
# lancador exporta. Nenhum ajuste no nucleo e necessario.
#
# Uso:
#   ./build_deb.sh [--version X.Y.Z] [--src DIR] [--out CAMINHO.deb]
#
# Variaveis de ambiente equivalentes (a opcao de linha de comando vence):
#   HTML2R36S_VERSION    versao do pacote (padrao: 1.3.0)
#   HTML2R36S_SRC_DIR    pasta com html2r36s.py + assets/
#                        (padrao: ../../src)
#   HTML2R36S_DEB_OUT    caminho do .deb gerado
#                        (padrao: ../../packaging-work/out/html2r36s_<versao>_all.deb)
#   HTML2R36S_BUILD_DIR  pasta de trabalho/staging
#                        (padrao: ../../packaging-work/deb-build)
#   SOURCE_DATE_EPOCH    data do changelog (reprodutibilidade)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

VERSION="${HTML2R36S_VERSION:-1.3.0}"
SRC="${HTML2R36S_SRC_DIR:-$ROOT/../../src}"
OUT="${HTML2R36S_DEB_OUT:-}"
BUILD="${HTML2R36S_BUILD_DIR:-$ROOT/../../packaging-work/deb-build}"

while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --src) SRC="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    *) echo "opcao desconhecida: $1" >&2; exit 2 ;;
  esac
done

case "$SRC" in /*) ;; *) SRC="$ROOT/$SRC" ;; esac
[ -f "$SRC/html2r36s.py" ] || { echo "nao achei $SRC/html2r36s.py" >&2; exit 1; }
[ -f "$SRC/assets/runtime-aarch64/quixjs.aarch64" ] || {
  echo "nao achei o runtime em $SRC/assets/runtime-aarch64/" >&2; exit 1; }
[ -n "$OUT" ] || OUT="$ROOT/../../packaging-work/out/html2r36s_${VERSION}_all.deb"
case "$OUT" in /*) ;; *) OUT="$ROOT/$OUT" ;; esac
mkdir -p "$(dirname "$OUT")"

STAGE="$BUILD/root"
echo "Montando staging em $STAGE (versao $VERSION, fonte $SRC)..."
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/lib/html2r36s" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE/usr/share/icons/hicolor/256x256/apps" \
         "$STAGE/usr/share/doc/html2r36s"

install -m 0755 html2r36s.launcher "$STAGE/usr/bin/html2r36s"
install -m 0644 "$SRC/html2r36s.py" "$STAGE/usr/lib/html2r36s/html2r36s.py"
cp -r "$SRC/assets" "$STAGE/usr/lib/html2r36s/assets"
# O binario do runtime vai copiado para dentro do port; manter executavel.
chmod 0755 "$STAGE/usr/lib/html2r36s/assets/runtime-aarch64/quixjs.aarch64"
install -m 0644 html2r36s.desktop \
  "$STAGE/usr/share/applications/html2r36s.desktop"
install -m 0644 icons/html2r36s.svg \
  "$STAGE/usr/share/icons/hicolor/scalable/apps/html2r36s.svg"
install -m 0644 icons/html2r36s.png \
  "$STAGE/usr/share/icons/hicolor/256x256/apps/html2r36s.png"
install -m 0644 copyright "$STAGE/usr/share/doc/html2r36s/copyright"

# Changelog minimo no formato Debian.
DATE=$(date -u -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" \
  '+%a, %d %b %Y %H:%M:%S +0000')
{
  echo "html2r36s ($VERSION) unstable; urgency=medium"
  echo
  echo "  * Release $VERSION."
  echo
  echo " -- Heitor <heitor@localhost>  $DATE"
} | gzip -9n > "$STAGE/usr/share/doc/html2r36s/changelog.gz"
chmod 0644 "$STAGE/usr/share/doc/html2r36s/changelog.gz"

# Normaliza permissoes (o checkout pode trazer modos estranhos).
chmod 0755 "$STAGE" "$STAGE/DEBIAN"
find "$STAGE/usr" -type d -exec chmod 0755 {} +
find "$STAGE/usr" -type f -exec chmod 0644 {} +
chmod 0755 "$STAGE/usr/bin/html2r36s" \
           "$STAGE/usr/lib/html2r36s/assets/runtime-aarch64/quixjs.aarch64"

INSTALLED_SIZE=$(du -sk "$STAGE/usr" | cut -f1)
cat > "$STAGE/DEBIAN/control" <<EOF
Package: html2r36s
Version: $VERSION
Section: games
Priority: optional
Architecture: all
Maintainer: Heitor
Installed-Size: $INSTALLED_SIZE
Depends: python3, python3-gi, gir1.2-gtk-4.0, python3-cairo
Homepage: https://github.com/heitorlinux326-cloud/R36shtmlconverttool
Description: Convert HTML5 games to PortMaster ports for the R36S
 HTML2R36S converts HTML5 games (folder, .zip or single .html) into
 PortMaster ports for the R36S retro handheld, embedding the quixjs
 aarch64 runtime. It provides a GTK4 graphical interface and a
 command-line interface (html2r36s INPUT -o OUTPUT.zip).
EOF
chmod 0644 "$STAGE/DEBIAN/control"

echo "Gerando $OUT ..."
dpkg-deb --root-owner-group --build "$STAGE" "$OUT"
dpkg-deb --info "$OUT"
sha256sum "$OUT"
