#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
case "$1" in
 native64) IMAGE=redroid/redroid@sha256:a6c464bbedcf1dcb67dbf91f329fbb19bee5b50631f0ca6bda6ed7c41b0e64e2 ;;
 native32) IMAGE=redroid/redroid@sha256:60b0810684be4578733a847be3314c50b70f73bc92405b5a627ebe9b633ebb5e ;;
 *) exit 2 ;;
esac
docker pull "$IMAGE" | tail -2 &
pull=$!
sudo apt-get update -qq
sudo apt-get install -y -qq adb ffmpeg tesseract-ocr tesseract-ocr-eng >/dev/null &
apt=$!
python3 -m pip install -q Pillow==11.3.0
wait "$apt"
wait "$pull"
sudo modprobe binder_linux devices="binder,hwbinder,vndbinder"
lsmod | grep binder || true
ls -l /dev/*binder* || true
cat /sys/module/binder_linux/parameters/devices || true

docker image inspect "$IMAGE" --format '{{index .RepoDigests 0}}'
docker network create --internal qa-lab >/dev/null
for pass in 1 2 3; do
docker run -d --name android --network qa-lab --privileged --memory=7g "$IMAGE" androidboot.use_memfd=true androidboot.redroid_width=720 androidboot.redroid_height=1280 androidboot.redroid_dpi=300 androidboot.redroid_gpu_mode=guest >/dev/null
host=$(docker inspect -f '{{(index .NetworkSettings.Networks "qa-lab").IPAddress}}' android)
echo "Device IP assigned"
trap 'docker logs --tail 20 android; docker exec android logcat -t 25 || true' ERR
for i in $(seq 1 110);do
  if [[ "$(docker exec android getprop sys.boot_completed 2>/dev/null || true)" == "1" ]];then break;fi
  docker inspect -f '{{.State.Running}}' android | grep -q true || break
  sleep 1
done
if [[ "$(docker exec android getprop sys.boot_completed 2>/dev/null || true)" == "1" ]];then break;fi
docker inspect -f '{{.State.ExitCode}} {{.State.Error}}' android
docker logs --tail 10 android || true
docker rm -f android || true
sleep 3
done
docker exec android getprop ro.product.cpu.abilist
test "$(docker exec android getprop sys.boot_completed)" = 1
adb connect "$host:5555"
timeout 20 adb wait-for-device
adb shell getprop sys.boot_completed
adb shell input keyevent 82
trap - ERR
curl -fsSL --retry 2 -o audio.jar https://github.com/Genymobile/scrcpy/releases/download/v5.1/scrcpy-server-v5.1
echo "7adb82c9634e015df3b34d7eef44a2a0fde4cd2a5d302a886e438e47f15c1739  audio.jar" | sha256sum --check
adb push audio.jar /data/local/tmp/scrcpy-server.jar
adb shell settings put system screen_off_timeout 3600000
adb shell input keyevent HOME
adb shell svc wifi disable || true
adb shell svc data disable || true
adb shell settings put secure immersive_mode_confirmations confirmed
adb shell settings get secure immersive_mode_confirmations
