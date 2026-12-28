#!/usr/bin/env bash
set -euo pipefail

# BT-7274 Linux User Installer
# Installs the standalone bundle to ~/.local/share/bt-7274/, creates a CLI
# symlink at ~/.local/bin/bt-7274, and registers a desktop launcher entry.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${HOME}/.local/share/bt-7274"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
CONFIG_DIR="${HOME}/.config/bt-7274"

echo "============================================================"
echo "  Installing BT-7274 for Linux (x86_64)"
echo "============================================================"

if [[ ! -f "${SCRIPT_DIR}/bt-7274" ]]; then
    echo "[ERROR] Expected binary '${SCRIPT_DIR}/bt-7274' not found."
    echo "        Run this script from inside the extracted bt-7274-linux-x86_64 directory."
    exit 1
fi

mkdir -p "${INSTALL_DIR}" "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}" "${CONFIG_DIR}"

echo "[1/4] Copying application bundle to ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR:?}"/*
cp -a "${SCRIPT_DIR}/." "${INSTALL_DIR}/"
chmod +x "${INSTALL_DIR}/bt-7274"

echo "[2/4] Creating launcher symlink at ${BIN_DIR}/bt-7274..."
ln -sf "${INSTALL_DIR}/bt-7274" "${BIN_DIR}/bt-7274"

echo "[3/4] Installing application icon..."
ICON_SRC=""
for candidate in \
    "${INSTALL_DIR}/_internal/config/bt-7274.png" \
    "${INSTALL_DIR}/config/bt-7274.png"; do
    if [[ -f "${candidate}" ]]; then
        ICON_SRC="${candidate}"
        break
    fi
done

ICON_NAME="bt-7274"
if [[ -n "${ICON_SRC}" ]]; then
    cp -f "${ICON_SRC}" "${ICON_DIR}/bt-7274.png"
    ICON_NAME="${ICON_DIR}/bt-7274.png"
fi

echo "[4/4] Creating desktop entry at ${APP_DIR}/BT-7274.desktop..."
cat > "${APP_DIR}/BT-7274.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=BT-7274
Comment=Vanguard-class Tactical AI Assistant
Exec=${BIN_DIR}/bt-7274
Icon=${ICON_NAME}
Terminal=false
Categories=Utility;
StartupWMClass=bt-7274
EOF
chmod +x "${APP_DIR}/BT-7274.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi

echo ""
echo "Installation complete!"
echo "  - App files : ${INSTALL_DIR}"
echo "  - Binary    : ${BIN_DIR}/bt-7274"
echo "  - Desktop   : ${APP_DIR}/BT-7274.desktop"
echo "  - User data : ${CONFIG_DIR}"
echo ""
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo "[NOTE] ${BIN_DIR} is not in your PATH."
    echo "       Add this line to ~/.bashrc or ~/.zshrc:"
    echo "         export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo ""
fi
echo "Launch BT-7274 from your application menu or run: bt-7274"
