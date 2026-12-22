#!/usr/bin/env bash
# Build (and with --install, install) Loft Lite, the Android app (Loft's web app in a small
# shell), without Gradle: aapt2, javac, d8, zipalign and apksigner from the Android SDK. Set
# ANDROID_HOME and JAVA_HOME, or the defaults under ~/.local/share/android-build are used.
#   bash android-lite/build.sh [--install [device-serial]]
# It installs as app.loft.lite, leaving app.loft for a full app later.
set -euo pipefail
cd "$(dirname "$0")"
TOOLS="${ANDROID_BUILD:-$HOME/.local/share/android-build}"
export JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk}"
export PATH="$JAVA_HOME/bin:$PATH"
SDK="${ANDROID_HOME:-$TOOLS/sdk}"
BT="$SDK/build-tools/${BUILD_TOOLS:-34.0.0}"
JAR="$SDK/platforms/android-34/android.jar"
APP=app/src/main
OUT=build
VERSION_NAME="${VERSION_NAME:-0.2.0}"
# The version code follows the name: major*10000 + minor*100 + patch (0.2.1 is 201; a test build,
# 0.2.1-test1, has its release's code).
IFS=. read -r _MAJOR _MINOR _PATCH <<< "${VERSION_NAME%%-*}"
VERSION_CODE="${VERSION_CODE:-$((_MAJOR * 10000 + _MINOR * 100 + _PATCH))}"

rm -rf "$OUT" && mkdir -p "$OUT/classes" "$OUT/dex" "$OUT/gen"
"$BT/aapt2" compile --dir "$APP/res" -o "$OUT/res.zip"
"$BT/aapt2" link -o "$OUT/unsigned.apk" -I "$JAR" --manifest "$APP/AndroidManifest.xml" -A "$APP/assets" \
  --min-sdk-version 21 --target-sdk-version 34 --version-code $VERSION_CODE --version-name $VERSION_NAME \
  --rename-manifest-package app.loft.lite --java "$OUT/gen" "$OUT/res.zip"
"$JAVA_HOME/bin/javac" -nowarn -Xlint:-options -source 8 -target 8 -encoding UTF-8 -classpath "$JAR" \
  -d "$OUT/classes" $(find "$APP/java" "$OUT/gen" -name '*.java')
"$BT/d8" --release --min-api 21 --lib "$JAR" --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
(cd "$OUT/dex" && zip -q -j ../unsigned.apk classes.dex)
"$BT/zipalign" -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"

# The signing key: every update must be signed with the same one. LOFT_KEYSTORE and
# LOFT_KEYSTORE_PASSWORD point at it (the release workflow restores it from a GitHub secret);
# otherwise it's the personal key kept outside the project, made the first time.
KEY="${LOFT_KEYSTORE:-$TOOLS/loft.keystore}"
PASS="${LOFT_KEYSTORE_PASSWORD:-android}"
if [ ! -f "$KEY" ]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -keystore "$KEY" -storepass "$PASS" -keypass "$PASS" -alias loft \
    -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Loft" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks "$KEY" --ks-pass "pass:$PASS" --key-pass "pass:$PASS" --out "$OUT/loft-lite.apk" "$OUT/aligned.apk"
echo "Built $(pwd)/$OUT/loft-lite.apk"

if [ "${1:-}" = "--install" ]; then
  adb ${2:+-s "$2"} install -r "$OUT/loft-lite.apk"
  adb ${2:+-s "$2"} shell am start -n app.loft.lite/app.loft.MainActivity
fi
