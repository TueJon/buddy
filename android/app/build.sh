#!/usr/bin/env bash
# Builds build/buddy.apk. Needs JDK 17+ and the Android SDK (platform 35, build-tools 35).
# KEYSTORE, KEY_ALIAS and KEY_PASS replace the debug key.
set -euo pipefail
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:-$HOME/Android/Sdk}; tools=$sdk/build-tools/35.0.0; android=$sdk/platforms/android-35/android.jar
rm -rf build; mkdir -p build/gen build/classes build/dex
"$tools/aapt2" compile --dir res -o build/res.zip
"$tools/aapt2" link -I "$android" --manifest AndroidManifest.xml --java build/gen -o build/raw.apk build/res.zip
javac -encoding UTF-8 -nowarn --release 17 -classpath "$android" -d build/classes $(find src build/gen -name '*.java')
"$tools/d8" --min-api 31 --lib "$android" --output build/dex $(find build/classes -name '*.class')
(cd build/dex && zip -q ../raw.apk classes.dex)
"$tools/zipalign" -f 4 build/raw.apk build/aligned.apk
"$tools/apksigner" sign --ks "${KEYSTORE:-$HOME/.android/debug.keystore}" --ks-key-alias "${KEY_ALIAS:-androiddebugkey}" \
  --ks-pass "pass:${KEY_PASS:-android}" --key-pass "pass:${KEY_PASS:-android}" --out build/buddy.apk build/aligned.apk
ls -l build/buddy.apk
