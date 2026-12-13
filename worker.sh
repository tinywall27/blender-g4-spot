#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
if [[ "$DEVICE" == G4 ]]; then
    export PATH="/usr/sbin:/sbin:$PATH"
    . /etc/os-release
    [[ "$ID" == debian && "$VERSION_ID" == 12 ]] || { echo "Expected Debian 12"; exit 1; }
    curl -fsSL --retry 3 https://developer.download.nvidia.com/compute/cuda/repos/debian12/x86_64/cuda-keyring_1.1-1_all.deb -o /tmp/work/keyring.deb
    echo 'e7f219eab6fe4819cdb5c15b98233dc3420302d9c00883219cd3d896857cf48d  /tmp/work/keyring.deb' | sha256sum -c -
    dpkg -i /tmp/work/keyring.deb
    apt-get -o Acquire::Retries=3 update -qq
    apt-get install -y --no-install-recommends nvidia-driver-pinning-580
    apt-get install -y --no-install-recommends build-essential dkms "linux-headers-$(uname -r)" nvidia-open nvidia-modprobe libnvoptix1
    dkms status
    depmod -a
    modprobe nvidia
    modprobe nvidia_uvm
    nvidia-modprobe -u -c=0
    ldconfig
    ldconfig -p | grep 'libnvoptix.so.1'
    card=$(nvidia-smi --query-gpu=name --format=csv,noheader)
    driver=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader)
    [[ "$card" == *"RTX PRO 6000"* && "${driver%%.*}" -ge 580 ]] || { echo "Unexpected G4 device or driver: $card $driver"; exit 1; }
fi
if [[ "$DEVICE" != CPU ]]; then nvidia-smi; fi
apt-get -o Acquire::Retries=3 update -qq
apt-get install -y -qq --no-install-recommends ffmpeg xz-utils libxrender1 libxi6 libxkbcommon0 libgl1 libsm6 libxxf86vm1 libxfixes3 libegl1 libxinerama1 libxrandr2 libxcursor1 libxkbcommon-x11-0 libxss1
cd /tmp/work
curl -fsSL --retry 3 https://download.blender.org/release/Blender4.5/blender-4.5.9-linux-x64.tar.xz -o blender.txz
echo 'dcdc3eca6c9825bb35a8033b689c053f3cb5a9b0cd2a61b2eac2a49436b4ad3d  blender.txz' | sha256sum -c -
tar xf blender.txz
mkdir -p /tmp/frames
python3 io_gcs.py restore
cd input
export SCENE_START=$(date +%s.%N)
flag=()
if [[ "$ENTRY" == *.py ]]; then flag=(-P); fi
../blender-4.5.9-linux-x64/blender -b --factory-startup --disable-autoexec --python-exit-code 1 "${flag[@]}" "./$ENTRY" -P ../render.py
cd ..
echo "ENCODE_START $SECONDS"
ffmpeg -v error -y -framerate 30 -start_number "$FIRST" -i /tmp/frames/%06d.png -frames:v "$((LAST-FIRST+1))" -c:v libx264 -preset veryfast -crf 17 -pix_fmt yuv420p -movflags +faststart result.mp4
test "$(ffprobe -v error -select_streams v:0 -show_entries stream=nb_frames -of csv=p=0 result.mp4)" = "$((LAST-FIRST+1))"
echo "ENCODE_END $SECONDS"
python3 io_gcs.py put result.mp4 result.mp4
