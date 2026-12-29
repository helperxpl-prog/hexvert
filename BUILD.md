# Building Hexvert

One repository builds **Linux (AppImage)**, **Windows (`.exe` + Setup)**, and **macOS (`.app` / `.dmg`)**.

## Platform Build Commands

### Linux (AppImage / PyInstaller)
```bash
chmod +x build_linux.sh scripts/build_appimage.sh
./build_linux.sh
./scripts/build_appimage.sh
```
Spec: `hexvert-linux.spec`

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
Spec: `hexvert-macos.spec` · CI workflow: `.github/workflows/build-macos.yml`

## Running Tests
```bash
QT_QPA_PLATFORM=offscreen HEXVERT_DISABLE_BG_METRICS=1 python -u -m unittest discover -s tests -v
```
