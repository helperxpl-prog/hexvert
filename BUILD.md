# BT-7274 Unified Repository (`bt-7274-main`)

One single source of truth for **Linux (AppImage)**, **Windows (`.exe` + Setup)**, and **macOS (`.app` / `.dmg`)**.

## Platform Build Commands

### Linux (AppImage / PyInstaller)
```bash
chmod +x build_linux.sh scripts/build_appimage.sh
./build_linux.sh
./scripts/build_appimage.sh
```
Spec: `bt-7274-linux.spec`

### Windows (`.exe` + Inno Setup)
```powershell
python build_windows.py
```
CI workflow: `.github/workflows/build-windows.yml` (keeps portable & Setup `.exe` separate)

### macOS (`.app` / `.dmg`)
```bash
chmod +x build_macos.sh
./build_macos.sh
```
Spec: `bt-7274-macos.spec` · CI workflow: `.github/workflows/build-macos.yml`

## Running Tests
```bash
QT_QPA_PLATFORM=offscreen BT_DISABLE_BG_METRICS=1 python -u -m unittest discover -s tests -v
```
