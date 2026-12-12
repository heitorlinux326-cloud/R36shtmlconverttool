#!/usr/bin/env bash
# Gera o instalador .msi do HTML2R36S no Linux com wixl (msitools).
#
# Uso:
#   ./build_msi.sh [--exe CAMINHO.exe] [--version X.Y.Z] [--out CAMINHO.msi]
#
# Variaveis de ambiente equivalentes (a opcao de linha de comando vence):
#   HTML2R36S_EXE        .exe do Windows (PyInstaller) a empacotar
#                        (padrao: ~/workspace/your_files/HTML2R36S-<versao>-windows-x64.exe)
#   HTML2R36S_VERSION    versao do produto (padrao: 1.3.0; precisa ser
#                        numerica X.Y.Z, exigencia do MSI)
#   HTML2R36S_MSI_OUT    caminho do .msi gerado
#                        (padrao: ../../packaging-work/out/HTML2R36S-<versao>-x64.msi)
#   HTML2R36S_BUILD_DIR  pasta de trabalho (padrao: ../../packaging-work)
#
# Ferramenta: usa o wixl do PATH se existir. Senao, baixa os .deb do Ubuntu
# (wixl, wixl-data, msitools, libgcab-1.0-0, libmsi-1.0-0, libgsf-1-114)
# com apt-get download e extrai sem sudo em
# $HTML2R36S_BUILD_DIR/msitools-root, rodando com LD_LIBRARY_PATH e
# --wxidir/--extdir apontando para a arvore extraida. Testado no Ubuntu
# 24.04 (noble) com wixl 0.103.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

VERSION="${HTML2R36S_VERSION:-1.3.0}"
EXE="${HTML2R36S_EXE:-}"
OUT="${HTML2R36S_MSI_OUT:-}"
BUILD="${HTML2R36S_BUILD_DIR:-$ROOT/../../packaging-work}"

while [ $# -gt 0 ]; do
  case "$1" in
    --exe) EXE="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "opcao desconhecida: $1" >&2; exit 2 ;;
  esac
done

if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "versao invalida para MSI (precisa X.Y.Z numerico): $VERSION" >&2
  exit 2
fi
[ -n "$EXE" ] || EXE="$HOME/workspace/your_files/HTML2R36S-$VERSION-windows-x64.exe"
case "$EXE" in /*) ;; *) EXE="$ROOT/$EXE" ;; esac
[ -f "$EXE" ] || { echo "exe nao encontrado: $EXE (use --exe)" >&2; exit 1; }
[ -n "$OUT" ] || OUT="$BUILD/out/HTML2R36S-$VERSION-x64.msi"
case "$OUT" in /*) ;; *) OUT="$ROOT/$OUT" ;; esac
mkdir -p "$BUILD" "$(dirname "$OUT")"

# --- wixl: PATH ou download/extracao sem sudo -------------------------------
WIXL_ARGS=()
if command -v wixl >/dev/null 2>&1; then
  WIXL="$(command -v wixl)"
else
  TOOLROOT="$BUILD/msitools-root"
  if [ ! -x "$TOOLROOT/usr/bin/wixl" ]; then
    echo "wixl nao encontrado; baixando .deb do Ubuntu sem sudo..."
    mkdir -p "$BUILD/debs" "$TOOLROOT"
    (cd "$BUILD/debs" && apt-get download \
      wixl wixl-data msitools libgcab-1.0-0 libmsi-1.0-0 libgsf-1-114)
    for deb in "$BUILD"/debs/*.deb; do
      dpkg-deb -x "$deb" "$TOOLROOT"
    done
  fi
  WIXL="$TOOLROOT/usr/bin/wixl"
  export LD_LIBRARY_PATH="$TOOLROOT/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  WIXL_DATA=$(echo "$TOOLROOT"/usr/share/wixl-*)
  WIXL_ARGS=(--wxidir "$WIXL_DATA/include" --extdir "$WIXL_DATA/ext")
fi
echo "Usando $("$WIXL" --version 2>/dev/null || echo wixl) em $WIXL"
echo "Exe: $EXE ($(stat -c%s "$EXE") bytes), versao $VERSION"

"$WIXL" "${WIXL_ARGS[@]}" \
  --arch x64 \
  --ext ui \
  -D Version="$VERSION" \
  -D ExeSource="$EXE" \
  -D IconSource="$ROOT/html2r36s.ico" \
  -o "$OUT" \
  html2r36s.wxs

echo "MSI pronto: $OUT"
ls -lh "$OUT"
sha256sum "$OUT"
