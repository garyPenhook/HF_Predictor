#!/bin/sh
# Install, use and remove the Linux packages in a new container without Python,
# Fortran or, once the .deb is installed, a network.
#     packaging/test_linux_installers.sh [IMAGE]
set -eu
image=${1:-ubuntu:24.04}
cd "$(dirname "$0")/../dist"
deb=$(ls hf-predictor_*_amd64.deb) app=$(ls HF-Predictor-*-x86_64.AppImage)
box=$(docker run -d --rm "$image" sleep 900)
trap 'docker kill "$box" >/dev/null' EXIT
inside() { docker exec -e QT_QPA_PLATFORM=offscreen "$box" sh -euc "$1"; }
user() { docker exec -u tester -w /home/tester -e QT_QPA_PLATFORM=offscreen "$box" sh -euc "$1"; }

docker cp "$deb" "$box:/package.deb"
docker cp "$app" "$box:/hf.AppImage"
inside 'useradd -m tester; chmod 755 /hf.AppImage; chmod 644 /package.deb
    apt-get -qq update; find / -xdev -name "*hf-predictor*" -not -path "/proc/*" >/before
    apt-get -qq install -y --no-install-recommends /package.deb >/dev/null
    ! command -v python3; ! command -v gfortran'
docker network disconnect bridge "$box"
user 'hf-predictor --self-test deb; grep -x passed deb/result.txt; ls deb/*.png'
user '/hf.AppImage --appimage-extract-and-run --self-test app; grep -x passed app/result.txt'
inside 'apt-get -qq purge -y hf-predictor >/dev/null
    find / -xdev -name "*hf-predictor*" -not -path "/proc/*" -not -path "/tmp/*" >/after
    diff /before /after'
echo "Both packages work on $image, and the .deb leaves nothing behind"
