#!/bin/bash
# VESPER - the evening watch
# Vesper Slate APK - manual-toolchain build (the house pipeline, same as
# Sonus): aapt2 -> javac -> d8 -> zipalign -> apksigner. No Gradle daemon.
# The slate page is copied fresh from ../slate.html at build time, so the
# APK, the Studio's /slate page, and vesper-slate.pages.dev never drift.
set -euo pipefail

export JAVA_HOME="$HOME/workspace/android-toolchain/jdk"
export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="$HOME/workspace/android-toolchain/sdk"
BT="$ANDROID_HOME/build-tools/34.0.0"
ANDROID_JAR="$ANDROID_HOME/platforms/android-34/android.jar"
KEYSTORE="$HOME/workspace/surnia-ocr-test/manual-build/debug.keystore"

PROJ="$(cd "$(dirname "$0")" && pwd)"
MAIN="$PROJ/src/main"
OUT="$PROJ/build"
DIST="$PROJ/dist"
APK="$DIST/vesper-slate.apk"
PKG="org.stoicopposition.vesperslate"

rm -rf "$OUT"
mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex" "$OUT/assets" "$DIST"

cp "$PROJ/../slate.html" "$OUT/assets/slate.html"

# The manual pipeline needs the package attribute in the manifest;
# inject it into a build copy (the source manifest stays Gradle-shaped).
sed "s|<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\">|<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\" package=\"$PKG\">|" \
    "$MAIN/AndroidManifest.xml" > "$OUT/AndroidManifest.xml"

echo "== aapt2 link (manifest + assets, no resources)"
"$BT/aapt2" link -o "$OUT/base.apk" \
    -I "$ANDROID_JAR" \
    --manifest "$OUT/AndroidManifest.xml" \
    -A "$OUT/assets" \
    --min-sdk-version 24 --target-sdk-version 34 \
    --version-code 1 --version-name 1.0.0

echo "== javac"
"$JAVA_HOME/bin/javac" -encoding UTF-8 -source 8 -target 8 \
    -classpath "$ANDROID_JAR" -d "$OUT/classes" \
    "$MAIN/java/org/stoicopposition/vesperslate/MainActivity.java"

echo "== d8"
"$BT/d8" --min-api 24 --lib "$ANDROID_JAR" --output "$OUT/dex" \
    $(find "$OUT/classes" -name '*.class')

echo "== package dex"
cp "$OUT/base.apk" "$OUT/unsigned.apk"
(cd "$OUT/dex" && zip -q "$OUT/unsigned.apk" classes*.dex)

echo "== zipalign + sign"
"$BT/zipalign" -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign \
    --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
    --out "$APK" "$OUT/aligned.apk"

echo "== built: $APK"
ls -l "$APK"
sha256sum "$APK"
