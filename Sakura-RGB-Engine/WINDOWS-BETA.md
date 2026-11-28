# Sakura RGB Engine — Windows beta

This branch is an isolated development snapshot, not a production Windows release. The native Corsair and Logitech lighting implementations are Linux-only at present. Windows HID enumeration and memory inventory are available for testing; lighting control for Razer, Lemokey and Gigabyte hardware is not yet implemented or verified.

## Run from PowerShell

Install Python 3.12 (64-bit) if needed. From the repository root:

```powershell
cd Sakura-RGB-Engine
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install PySide6 hidapi
.\.venv\Scripts\python.exe app.py --scan
.\.venv\Scripts\python.exe app.py
```

For the first test, use discovery only. Do not start OpenRGB compatibility mode or stop existing vendor services just to collect inventory. Save a support report and share it privately with the project maintainer, after reviewing its contents. Include exact mouse model, keyboard model, GPU variant and Windows version. Do not share device serial numbers publicly.

No Windows native lighting writes are expected in this build. No installer or executable has been validated yet.
