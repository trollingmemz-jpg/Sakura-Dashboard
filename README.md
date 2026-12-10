****🌸 SAKURA DEVELOPMENT IS ON HIATUS**
Sakura development is currently on hiatus while I work on the next stage of the project privately.
The public release remains available, and I will continue providing patches for bugs or issues affecting existing users. New features and major updates will not be pushed to the public build for the foreseeable future.
Thanks for sticking with Sakura 💗
**

# Sakura Dashboard prototype
Bazzite KDE / Wayland. Install CAVA and playerctl if missing (rpm-ostree install cava playerctl; reboot or apply-live as appropriate). Run ./run.sh. Drag the window using KDE's window move shortcut (Meta + left drag), F11 fullscreen, Escape quit. No autostart or automatic monitor selection yet. GPU data uses nvidia-smi; music metadata uses playerctl; audio uses CAVA PulseAudio compatibility. No simulated audio when CAVA is unavailable. Python virtual environment installs Qt/PySide6 and psutil. Not tested on target hardware. Album art and mode switching are not implemented yet.

## Flatpak beta for SteamOS and Bazzite

Use Desktop Mode on SteamOS or the desktop session on Bazzite. Download
`Sakura-Dashboard-x86_64.flatpak` from the latest **Sakura Dashboard Flatpak Beta**
on the [Releases page](https://github.com/trollingmemz-jpg/Sakura-Dashboard/releases).
In a terminal opened in your Downloads folder, run:

```sh
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user --bundle ./Sakura-Dashboard-x86_64.flatpak
flatpak run io.github.trollingmemz_jpg.SakuraDashboard//beta
```

Sakura appears in the desktop application menu. The first install downloads the
Freedesktop runtime, which supplies Python. The bundle supplies PySide6, Game Sync
and the other app dependencies. Install a newer beta bundle with the same
`flatpak install --user --bundle` command. The app keeps its settings in its own
Flatpak data directory and does not run Git updates. The source installation
keeps its own settings and updater. Close the source instance before launching
the Flatpak to avoid conflicts over local ports.

- Spotify account integration and support use the network. Local MPRIS detection
  needs a player that exposes MPRIS, and the visualiser uses the desktop PulseAudio
  service. In Media settings, save the Firefox connector ZIP and load it from
  Firefox's `about:debugging#/runtime/this-firefox`.
- For mobile pairing, scan the QR code while both devices are on the same private
  network. Automatic mDNS discovery and host suspend are unavailable in this bundle.
- Game Sync is bundled, but the sandbox cannot scan host game processes. Keep the
  desktop session open and approve any screen-sharing prompt if using Game Sync
  capture. KWin-based same-monitor auto-hide is unavailable in the sandbox. Desktop-wide notification mirroring and MPRIS traffic
  monitoring are limited by D-Bus filtering.
- RGB devices reachable through a running local OpenRGB SDK server can be configured
  in Game Sync. Direct HID, I²C, keyboard input devices and host lighting sockets are
  unavailable by default. If you already run Lightctl and want Room Sync to access
  its socket, you can opt in with
  `flatpak override --user --filesystem=~/.local/run/lightctl:ro io.github.trollingmemz_jpg.SakuraDashboard`.
