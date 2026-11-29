# Sakura Dashboard prototype
Bazzite KDE / Wayland. Install CAVA and playerctl if missing (rpm-ostree install cava playerctl; reboot or apply-live as appropriate). Run ./run.sh. Drag the window using KDE's window move shortcut (Meta + left drag), F11 fullscreen, Escape quit. No autostart or automatic monitor selection yet. GPU data uses nvidia-smi; music metadata uses playerctl; audio uses CAVA PulseAudio compatibility. No simulated audio when CAVA is unavailable. Python virtual environment installs Qt/PySide6 and psutil. Not tested on target hardware. Album art and mode switching are not implemented yet.

### Sakura Support on Windows

Open **System → Sakura Support**. Review the preview and tick consent before
submitting. **Review and add Windows diagnostics** adds the reviewed diagnostic
text to the draft. Use **System → Help & Diagnostics** to generate, copy or save it locally. The installation UUID and submitted conversations persist
under `%LOCALAPPDATA%\Sakura\state\support`.

Replies are available in **Messages**. Manage reply notifications under **Privacy**. Sakura uses the same Cloudflare
support service as Linux and only registers the installation when you submit
your first report. Automatic crash reporting remains disabled.
