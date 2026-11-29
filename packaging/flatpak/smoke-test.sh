#!/usr/bin/env bash
set -euo pipefail
id=io.github.trollingmemz_jpg.SakuraDashboard
flatpak install --user --assumeyes --bundle "$1"
flatpak run --branch=beta --command=sh "$id" -euc '
    export PYTHONPATH=/app/lib/python3.13/site-packages
    export LD_LIBRARY_PATH=/app/lib
    playerctl --version
    command -v pactl parec openssl
    python3 -c "import cv2, discord, numpy, openrgb, psutil, qrcode, smbus2; from PIL import Image; from PySide6 import QtMultimedia, QtWebSockets; import gi; gi.require_version(\"Gst\", \"1.0\"); from gi.repository import Gst; Gst.init(None); assert Gst.ElementFactory.find(\"pipewiresrc\")"
    # Isolate smoke-test state from any existing tester installation.
    export XDG_DATA_HOME="$(mktemp -d)"
    export XDG_CONFIG_HOME="$XDG_DATA_HOME/config"
    sakura-dashboard &
    pid=$!
    for attempt in $(seq 1 30); do
        kill -0 "$pid"
        if [ -s "$XDG_DATA_HOME/sakura-home/.config/sakura-game-sync/dashboard-status.json" ]; then
            sleep 2
            kill -0 "$pid"
            exit 0
        fi
        sleep 1
    done
    echo "Bundled Game Sync failed to report startup" >&2
    exit 1
'
