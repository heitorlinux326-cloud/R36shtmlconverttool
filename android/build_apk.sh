#!/usr/bin/env bash
# Compila o APK do HTML2R36S sem Gradle:
#   aapt2 (recursos + assets) -> javac -> d8 (dex) -> zipalign -> apksigner.
#
# Uso:
#   ./build_apk.sh [--html CAMINHO] [--version X.Y.Z] [--version-code N]
#                  [--out CAMINHO.apk] [--keystore CAMINHO]
#
# Variaveis de ambiente equivalentes (a opcao de linha de comando vence):
#   HTML2R36S_MOBILE_HTML  html da versao mobile embutido como
#                          assets/mobile.html
#                          (padrao: ../mobile/HTML2R36S-mobile.html)
#   HTML2R36S_VERSION      versao (padrao: 1.3.0); versionCode e derivado
#                          dela (1.3.0 -> 10300) salvo --version-code
#   HTML2R36S_APK_OUT      caminho do APK gerado
#                          (padrao: ../packaging-work/out/HTML2R36S-<versao>.apk)
#   HTML2R36S_KEYSTORE     keystore de assinatura (padrao: ./debug.keystore,
#                          criado na primeira vez; GUARDE o mesmo arquivo
#                          entre releases para o Android aceitar atualizar
#                          o app sem desinstalar)
#   ANDROID_TOOLS_DIR      pasta com jdk17/ e android-sdk/
#                          (padrao: ~/workspace/camera-app/tools; se nao
#                          existir, baixa JDK 17 + platform 34 +
#                          build-tools 34 para ./tools — zips diretos do
#                          dl.google.com, pois o sdkmanager nao passa pelo
#                          proxy; requer curl, unzip e tar)
#   HTML2R36S_BUILD_DIR    pasta de trabalho (padrao:
#                          ../packaging-work/apk-build; /tmp e pequeno)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

HTML="${HTML2R36S_MOBILE_HTML:-$ROOT/../mobile/HTML2R36S-mobile.html}"
VERSION="${HTML2R36S_VERSION:-1.3.0}"
VERSION_CODE=""
OUT="${HTML2R36S_APK_OUT:-}"
KEYSTORE="${HTML2R36S_KEYSTORE:-$ROOT/debug.keystore}"
TOOLS="${ANDROID_TOOLS_DIR:-$HOME/workspace/camera-app/tools}"
BUILD="${HTML2R36S_BUILD_DIR:-$ROOT/../packaging-work/apk-build}"

while [ $# -gt 0 ]; do
  case "$1" in
    --html) HTML="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --version-code) VERSION_CODE="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --keystore) KEYSTORE="$2"; shift 2 ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "opcao desconhecida: $1" >&2; exit 2 ;;
  esac
done

case "$HTML" in /*) ;; *) HTML="$ROOT/$HTML" ;; esac
[ -f "$HTML" ] || { echo "html nao encontrado: $HTML" >&2; exit 1; }
if [ -z "$VERSION_CODE" ]; then
  IFS=. read -r MAJ MIN PAT <<<"$VERSION"
  VERSION_CODE=$((10#${MAJ:-0} * 10000 + 10#${MIN:-0} * 100 + 10#${PAT:-0}))
fi
[ -n "$OUT" ] || OUT="$ROOT/../packaging-work/out/HTML2R36S-$VERSION.apk"
case "$OUT" in /*) ;; *) OUT="$ROOT/$OUT" ;; esac
mkdir -p "$BUILD" "$(dirname "$OUT")"
export TMPDIR="$BUILD/tmp"
mkdir -p "$TMPDIR"

# --- Ferramentas (JDK 17 + Android SDK 34), com download de reserva --------
if [ ! -x "$TOOLS/jdk17/bin/java" ] || \
   [ ! -f "$TOOLS/android-sdk/platforms/android-34/android.jar" ] || \
   [ ! -x "$TOOLS/android-sdk/build-tools/34.0.0/aapt2" ]; then
  if [ -n "${ANDROID_TOOLS_DIR:-}" ]; then
    echo "ferramentas nao encontradas em ANDROID_TOOLS_DIR=$TOOLS" >&2
    exit 1
  fi
  echo "Ferramentas Android nao encontradas em $TOOLS; baixando para $ROOT/tools ..."
  TOOLS="$ROOT/tools"
  mkdir -p "$TOOLS" "$BUILD/dl"
  if [ ! -x "$TOOLS/jdk17/bin/java" ]; then
    curl -sL -o "$BUILD/dl/jdk17.tar.gz" \
      "https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse"
    tar xzf "$BUILD/dl/jdk17.tar.gz" -C "$TOOLS"
    mv "$TOOLS"/jdk-17* "$TOOLS/jdk17"
  fi
  SDK="$TOOLS/android-sdk"
  if [ ! -f "$SDK/platforms/android-34/android.jar" ]; then
    curl -sL -o "$BUILD/dl/platform.zip" \
      "https://dl.google.com/android/repository/platform-34-ext7_r03.zip"
    mkdir -p "$SDK/platforms"
    unzip -q -o "$BUILD/dl/platform.zip" -d "$SDK/platforms"
    mv "$SDK"/platforms/android-34* "$SDK/platforms/android-34"
  fi
  if [ ! -x "$SDK/build-tools/34.0.0/aapt2" ]; then
    curl -sL -o "$BUILD/dl/buildtools.zip" \
      "https://dl.google.com/android/repository/build-tools_r34-linux.zip"
    mkdir -p "$SDK/build-tools" "$BUILD/dl/bt"
    unzip -q -o "$BUILD/dl/buildtools.zip" -d "$BUILD/dl/bt"
    mv "$BUILD/dl/bt/android-14" "$SDK/build-tools/34.0.0"
  fi
fi
export JAVA_HOME="$TOOLS/jdk17"
export PATH="$JAVA_HOME/bin:$PATH"
BT="$TOOLS/android-sdk/build-tools/34.0.0"
ANDROID_JAR="$TOOLS/android-sdk/platforms/android-34/android.jar"

# --- Recursos + manifesto + asset mobile.html -------------------------------
echo "Compilando recursos (versao $VERSION, versionCode $VERSION_CODE)..."
echo "Asset: $HTML ($(stat -c%s "$HTML") bytes)"
rm -rf "$BUILD/gen" "$BUILD/classes" "$BUILD/assets" "$BUILD/res.zip"
mkdir -p "$BUILD/gen" "$BUILD/classes" "$BUILD/assets"
cp "$HTML" "$BUILD/assets/mobile.html"
"$BT/aapt2" compile --dir res -o "$BUILD/res.zip"
"$BT/aapt2" link -o "$BUILD/sem-dex.apk" \
  -I "$ANDROID_JAR" \
  --manifest AndroidManifest.xml \
  --java "$BUILD/gen" \
  -A "$BUILD/assets" \
  --version-code "$VERSION_CODE" \
  --version-name "$VERSION" \
  "$BUILD/res.zip"

# --- Codigo Java -> dex ------------------------------------------------------
echo "Compilando Java..."
find src "$BUILD/gen" -name '*.java' > "$BUILD/fontes.txt"
javac -encoding UTF-8 -source 8 -target 8 -classpath "$ANDROID_JAR" \
  -XDignore.symbol.file -d "$BUILD/classes" @"$BUILD/fontes.txt"
echo "Gerando classes.dex..."
"$BT/d8" --lib "$ANDROID_JAR" --output "$BUILD" \
  $(find "$BUILD/classes" -name '*.class')

# --- Monta, alinha e assina --------------------------------------------------
cp "$BUILD/sem-dex.apk" "$BUILD/com-dex.apk"
(cd "$BUILD" && zip -q com-dex.apk classes.dex)
"$BT/zipalign" -f 4 "$BUILD/com-dex.apk" "$BUILD/alinhado.apk"

if [ ! -f "$KEYSTORE" ]; then
  echo "Criando keystore debug em $KEYSTORE ..."
  keytool -genkeypair -keystore "$KEYSTORE" -storepass android \
    -alias androiddebugkey -keypass android -keyalg RSA -keysize 2048 \
    -validity 10000 -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android \
  --key-pass pass:android --out "$OUT" "$BUILD/alinhado.apk"

echo "APK pronto: $OUT"
"$BT/apksigner" verify --verbose "$OUT" | sed -n '1,6p'
"$BT/aapt2" dump badging "$OUT" | sed -n '1,8p'
unzip -l "$OUT" | grep -E 'assets/mobile.html|classes.dex' || true
sha256sum "$OUT"
