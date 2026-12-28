#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SDK="${ANDROID_SDK_ROOT:-/usr/lib/android-sdk}"
PLATFORM="${SDK}/platforms/android-23/android.jar"
OUT="${ROOT}/dist"
TMP="${OUT}/build"
KEYSTORE="${OUT}/renkopulse-debug.keystore"

for tool in aapt smali zipalign apksigner keytool; do
  command -v "$tool" >/dev/null || { echo "Missing required Android tool: $tool" >&2; exit 1; }
done
[[ -f "$PLATFORM" ]] || { echo "Android API 23 platform not found at $PLATFORM" >&2; exit 1; }

mkdir -p "$TMP/classes" "$TMP/assets/public" "$OUT"
cp -R "${ROOT}/www/." "$TMP/assets/public/"
smali assemble "${ROOT}/native-wrapper/smali" -o "$TMP/classes.dex"
aapt package -f -M "${ROOT}/native-wrapper/AndroidManifest.xml" \
  -S "${ROOT}/native-wrapper/res" -A "$TMP/assets" -I "$PLATFORM" \
  -F "$TMP/unsigned.apk"
(
  cd "$TMP"
  jar uf unsigned.apk classes.dex
)
zipalign -f 4 "$TMP/unsigned.apk" "$TMP/aligned.apk"

if [[ ! -f "$KEYSTORE" ]]; then
  keytool -genkeypair -keystore "$KEYSTORE" -storepass android -keypass android \
    -alias androiddebugkey -dname "CN=RenkoPulse Debug,O=RenkoPulse,C=IN" \
    -keyalg RSA -keysize 2048 -validity 10000 >/dev/null 2>&1
fi
apksigner sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
  --out "${OUT}/RenkoPulse.apk" "$TMP/aligned.apk"
apksigner verify --verbose "${OUT}/RenkoPulse.apk"
echo "APK created: ${OUT}/RenkoPulse.apk"
