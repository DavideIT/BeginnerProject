#!/usr/bin/env bash
# Build an x86_64 debug APK from a disposable copy. No release key needed.
set -euo pipefail
src="$(realpath "$1")"
out="$(realpath -m "$2")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
export XDG_DATA_HOME="$work/data" XDG_CONFIG_HOME="$work/config" XDG_CACHE_HOME="$work/cache"
export JAVA_HOME="${JAVA_HOME_17_X64:-$JAVA_HOME}"
export PATH="$JAVA_HOME/bin:$PATH"
templates="$XDG_DATA_HOME/godot/export_templates/4.8.stable"
mkdir -p "$templates" "$XDG_CONFIG_HOME/godot"
base=https://github.com/godotengine/godot/releases/download/4.8-stable
echo DIAG_ENGINE >&3
curl -fsSL --retry 3 "$base/Godot_v4.8-stable_linux.x86_64.zip" -o engine.zip
echo "df6cc1aa1dab73ae61bfe9607a4cbcd8e9d8312f1c2792bc7234c2c3bb3b8893  engine.zip"|sha256sum -c
unzip -qo engine.zip
mv Godot_v4.8-stable_linux.x86_64 godot
chmod +x godot
echo DIAG_TEMPLATES >&3
curl -fsSL --retry 3 "$base/Godot_v4.8-stable_export_templates.tpz" -o templates.zip
echo "b8469c093e25fab3b78c8e3e12474cd962550116ba363eac7bb83adc9c730c78  templates.zip"|sha256sum -c
unzip -jo templates.zip templates/android_debug.apk templates/android_release.apk templates/version.txt -d "$templates"
rm templates.zip
keytool -genkeypair -keystore "$work/debug.keystore" -storepass android -alias androiddebugkey -keypass android -keyalg RSA -keysize 2048 -validity 30 -dname 'CN=Android Debug,O=Android,C=US'
cat > "$XDG_CONFIG_HOME/godot/editor_settings-4.8.tres" <<END
[gd_resource type="EditorSettings" format=3]

[resource]
export/android/android_sdk_path = "$ANDROID_HOME"
export/android/java_sdk_path = "$JAVA_HOME"
export/android/debug_keystore = "$work/debug.keystore"
export/android/debug_keystore_user = "androiddebugkey"
export/android/debug_keystore_pass = "android"
END
cp -R "$src" project
rm -f project/bundle/.gdignore
cat > project/export_presets.cfg <<END
[preset.0]
name="Android"
platform="Android"
runnable=true
export_filter="all_resources"
include_filter="*.json,*.png,*.csv,*.txt,*.webp,*.jpg,*.bin,*.ogg,*.wav,*.mp3,*.ttf"
exclude_filter="*.py,*.md"
export_path="$out"

[preset.0.options]
gradle_build/use_gradle_build=false
architectures/armeabi-v7a=false
architectures/arm64-v8a=false
architectures/x86=false
architectures/x86_64=true
package/unique_name="org.example.replaylab"
package/name="Replay Lab"
package/signed=false
screen/immersive_mode=true
keystore/debug="$work/debug.keystore"
keystore/debug_user="androiddebugkey"
keystore/debug_password="android"
END
echo DIAG_IMPORT >&3
./godot --headless --path project --import >import.log 2>&1
echo DIAG_EXPORT >&3
if ./godot --headless --verbose --path project --export-debug Android "$work/unsigned.apk" >export.log 2>&1; then
    echo DIAG_EXPORTED >&3
else
    echo "DIAG_EXIT_$?" >&3
    for s in keystore template SDK 'Java' 'parse error' apksigner 'build-tools' 'missing' 'invalid' 'gradle' 'path' 'permission' 'no space' 'zip' 'preset' 'not found' 'arm64' 'signing' 'debug' 'identifier' 'library' 'failed' 'architecture' 'renderer' 'texture' 'compression'; do
        if grep -iEA8 'error|fail|invalid|missing|cannot|must |could not|please|not found' export.log | grep -i "$s" >/dev/null; then echo "DIAG_EXPORT_${s//[ -]/_}" | tr '[:lower:]' '[:upper:]' >&3; fi
    done
    grep -oE '[a-z_]+\.cpp:[0-9]+' export.log |grep -E '^(export_plugin|editor_export_platform|editor_node|editor_export|editor_settings|export)\.cpp:' |sed -E 's/.*:/DIAG_CPP_/'|sort -u >&3 || true
    exit 1
fi
test -s unsigned.apk
tools=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V |tail -1)
echo DIAG_ALIGN >&3
"$tools/zipalign" -f -P 16 4 unsigned.apk aligned.apk
echo DIAG_SIGN >&3
"$tools/apksigner" sign --ks "$work/debug.keystore" --ks-pass pass:android --key-pass pass:android --ks-key-alias androiddebugkey --out "$out" aligned.apk
echo DIAG_VERIFY >&3
"$tools/apksigner" verify "$out"
echo DIAG_ABI >&3
python3 -c 'import sys,zipfile;assert any(a.startswith("lib/x86_64/") and a.endswith(".so") for a in zipfile.ZipFile(sys.argv[1]).namelist())' "$out"
echo DIAG_BUILT >&3
