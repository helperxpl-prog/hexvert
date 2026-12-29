#!/usr/bin/env bash
set -euo pipefail

# Build a Linux AppImage from dist/hexvert-linux-x86_64.
# Runs build_linux.sh first if the PyInstaller bundle is not yet present.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

BUNDLE_DIR="${ROOT_DIR}/dist/hexvert-linux-x86_64"
APPDIR="${ROOT_DIR}/build/Hexvert.AppDir"
OUT_APPIMAGE="${ROOT_DIR}/dist/Hexvert-x86_64.AppImage"

if [[ ! -x "${BUNDLE_DIR}/hexvert" ]]; then
    echo "[AppImage] Bundle missing — running ./build_linux.sh first..."
    bash "${ROOT_DIR}/build_linux.sh"
fi

rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr/lib/hexvert" \
         "${APPDIR}/usr/bin" \
         "${APPDIR}/usr/share/applications" \
         "${APPDIR}/usr/share/icons/hicolor/256x256/apps"

cp -a "${BUNDLE_DIR}/." "${APPDIR}/usr/lib/hexvert/"

cat > "${APPDIR}/usr/bin/hexvert" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib/hexvert" && pwd)"
exec "${HERE}/hexvert" "$@"
EOF
chmod +x "${APPDIR}/usr/bin/hexvert"

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
SELF="$(readlink -f "$0")"
HERE="${SELF%/*}"
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/lib/hexvert/hexvert" "$@"
EOF
chmod +x "${APPDIR}/AppRun"

cp -f "${ROOT_DIR}/packaging/linux/hexvert.desktop" "${APPDIR}/hexvert.desktop"
cp -f "${ROOT_DIR}/packaging/linux/hexvert.desktop" "${APPDIR}/usr/share/applications/hexvert.desktop"

ICON_SRC=""
for cand in \
    "${BUNDLE_DIR}/_internal/config/hexvert.png" \
    "${BUNDLE_DIR}/config/hexvert.png" \
    "${ROOT_DIR}/config/hexvert.png"; do
    if [[ -f "${cand}" ]]; then
        ICON_SRC="${cand}"
        break
    fi
done

if [[ -n "${ICON_SRC}" ]]; then
    cp -f "${ICON_SRC}" "${APPDIR}/hexvert.png"
    cp -f "${ICON_SRC}" "${APPDIR}/.DirIcon"
    cp -f "${ICON_SRC}" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/hexvert.png"
fi

echo "[AppImage] Staged AppDir at ${APPDIR}"
if command -v appimagetool >/dev/null 2>&1; then
    ARCH=x86_64 appimagetool "${APPDIR}" "${OUT_APPIMAGE}"
    echo "[AppImage] Created ${OUT_APPIMAGE}"
else
    echo "[AppImage] appimagetool not found in PATH — AppDir is ready."
    echo "           Run: ARCH=x86_64 appimagetool \"${APPDIR}\" \"${OUT_APPIMAGE}\""
fi
