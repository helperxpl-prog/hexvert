#!/usr/bin/env bash
set -euo pipefail

# Hexvert Linux User Installer
# Installs the standalone bundle to ~/.local/lib/hexvert/, creates a CLI
# symlink at ~/.local/bin/hexvert, and registers a desktop launcher entry.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Not ~/.local/share/hexvert: chats, memory and tasks live there.
INSTALL_DIR="${HOME}/.local/lib/hexvert"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
CONFIG_DIR="${HOME}/.config/hexvert"

echo "============================================================"
echo "  Installing Hexvert for Linux (x86_64)"
echo "============================================================"

if [[ ! -f "${SCRIPT_DIR}/hexvert" ]]; then
    echo "[ERROR] Expected binary '${SCRIPT_DIR}/hexvert' not found."
    echo "        Run this script from inside the extracted hexvert-linux-x86_64 directory."
    exit 1
fi

mkdir -p "${INSTALL_DIR}" "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}" "${CONFIG_DIR}"

echo "[1/4] Copying application bundle to ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR:?}"/*
cp -a "${SCRIPT_DIR}/." "${INSTALL_DIR}/"
chmod +x "${INSTALL_DIR}/hexvert"

echo "[2/4] Creating launcher symlink at ${BIN_DIR}/hexvert..."
ln -sf "${INSTALL_DIR}/hexvert" "${BIN_DIR}/hexvert"

echo "[3/4] Installing application icon..."
ICON_SRC=""
for candidate in \
    "${INSTALL_DIR}/_internal/config/hexvert.png" \
    "${INSTALL_DIR}/config/hexvert.png"; do
    if [[ -f "${candidate}" ]]; then
        ICON_SRC="${candidate}"
        break
    fi
done

ICON_NAME="hexvert"
if [[ -n "${ICON_SRC}" ]]; then
    cp -f "${ICON_SRC}" "${ICON_DIR}/hexvert.png"
    ICON_NAME="${ICON_DIR}/hexvert.png"
fi

echo "[4/4] Creating desktop entry at ${APP_DIR}/Hexvert.desktop..."
cat > "${APP_DIR}/Hexvert.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Hexvert
Comment=Desktop voice assistant
Exec=${BIN_DIR}/hexvert
Icon=${ICON_NAME}
Terminal=false
Categories=Utility;
StartupWMClass=hexvert
EOF
chmod +x "${APP_DIR}/Hexvert.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi

echo ""
echo "Installation complete!"
echo "  - App files : ${INSTALL_DIR}"
echo "  - Binary    : ${BIN_DIR}/hexvert"
echo "  - Desktop   : ${APP_DIR}/Hexvert.desktop"
echo "  - User data : ${CONFIG_DIR}"
echo ""
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo "[NOTE] ${BIN_DIR} is not in your PATH."
    echo "       Add this line to ~/.bashrc or ~/.zshrc:"
    echo "         export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo ""
fi
echo "Launch Hexvert from your application menu or run: hexvert"
