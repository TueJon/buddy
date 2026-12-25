#!/bin/sh
# Builds the screen reader. Needs JDK 17+ and the Android SDK (platform 35, build-tools 35).
set -eu
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:-$HOME/Android/Sdk}
mkdir -p build/classes
javac -nowarn --release 17 -cp "$sdk/platforms/android-35/android.jar" -d build/classes src/Reader.java
"$sdk/build-tools/35.0.0/d8" --min-api 30 --lib "$sdk/platforms/android-35/android.jar" --output build/reader.jar build/classes/*.class
