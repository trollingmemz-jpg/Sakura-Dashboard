#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(realpath "$1")"
id=io.github.trollingmemz_jpg.SakuraDashboard
runtime=25.08
branch=beta
mkdir -p "$work"
cd "$work"
git clone --no-checkout https://github.com/trollingmemz-jpg/Sakura-Game-Sync.git game-sync
git -C game-sync checkout --detach df497eb668bc452d3fa4e6e997d57afe705c612c
git clone --no-checkout https://github.com/altdesktop/playerctl.git playerctl
git -C playerctl checkout --detach e5304e9dc9a0c0c32b3689c3f141cf266d27f59c
cp "$root/packaging/flatpak/requirements.txt" requirements.txt
mkdir -p deps
flatpak run --share=network --filesystem="$work" --command=sh org.freedesktop.Sdk//$runtime -c '
    cd "$1"
    python3 -m pip download --require-hashes --no-deps -r requirements.txt -d deps
' sh "$work"
flatpak build-init app "$id" org.freedesktop.Sdk org.freedesktop.Platform "$runtime"
flatpak build --filesystem="$work" app sh -euc '
    cd "$1"
    export PYTHONPATH=/app/lib/python3.13/site-packages
    pip="python3 -m pip"
    $pip install --ignore-installed --no-index --find-links=deps --no-deps --prefix=/app meson-python==0.18.0 packaging==25.0 pyproject-metadata==0.9.1
    $pip install --ignore-installed --no-index --find-links=deps --no-build-isolation --no-deps --prefix=/app pycairo==1.28.0
    $pip install --ignore-installed --no-index --find-links=deps --no-build-isolation --no-deps --prefix=/app --require-hashes -r requirements.txt
    meson setup playerctl-build playerctl --prefix=/app --libdir=lib -Dgtk-doc=false -Dintrospection=false
    meson install -C playerctl-build
' sh "$work"
install -d app/files/share/sakura app/files/bin app/files/share/applications
git -C "$root" archive HEAD -- '*.py' browser-connector sounds optional Sakura-RGB-Engine | tar -x -C app/files/share/sakura
install -d app/files/share/sakura/game-sync
git -C game-sync archive HEAD | tar -x -C app/files/share/sakura/game-sync
python3 "$root/packaging/flatpak/adapt-game-sync.py" app/files/share/sakura/game-sync
install -m755 "$root/packaging/flatpak/sakura-dashboard" app/files/bin/
install -m644 "$root/packaging/flatpak/$id.desktop" app/files/share/applications/
flatpak build-finish app --command=sakura-dashboard \
    --share=ipc --share=network --socket=wayland --socket=fallback-x11 \
    --socket=pulseaudio --device=dri \
    --talk-name='org.mpris.MediaPlayer2.*' \
    --talk-name=org.kde.KWin --talk-name=org.kde.StatusNotifierWatcher
flatpak build-export repo app "$branch"
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
    repo Sakura-Dashboard-x86_64.flatpak "$id" "$branch"
