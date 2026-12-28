#!/usr/bin/env bash
set -euo pipefail

# Build a Linux AppImage from dist/bt-7274-linux-x86_64.
# Runs build_linux.sh first if the PyInstaller bundle is not yet present.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

BUNDLE_DIR="${ROOT_DIR}/dist/bt-7274-linux-x86_64"
APPDIR="${ROOT_DIR}/build/BT-7274.AppDir"
OUT_APPIMAGE="${ROOT_DIR}/dist/BT-7274-x86_64.AppImage"

if [[ ! -x "${BUNDLE_DIR}/bt-7274" ]]; then
    echo "[AppImage] Bundle missing — running ./build_linux.sh first..."
    bash "${ROOT_DIR}/build_linux.sh"
fi

rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr/lib/bt-7274" \
         "${APPDIR}/usr/bin" \
         "${APPDIR}/usr/share/applications" \
         "${APPDIR}/usr/share/icons/hicolor/256x256/apps"

cp -a "${BUNDLE_DIR}/." "${APPDIR}/usr/lib/bt-7274/"

cat > "${APPDIR}/usr/bin/bt-7274" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib/bt-7274" && pwd)"
exec "${HERE}/bt-7274" "$@"
EOF
chmod +x "${APPDIR}/usr/bin/bt-7274"

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
SELF="$(readlink -f "$0")"
HERE="${SELF%/*}"
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/lib/bt-7274/bt-7274" "$@"
EOF
chmod +x "${APPDIR}/AppRun"

cp -f "${ROOT_DIR}/packaging/linux/bt-7274.desktop" "${APPDIR}/bt-7274.desktop"
cp -f "${ROOT_DIR}/packaging/linux/bt-7274.desktop" "${APPDIR}/usr/share/applications/bt-7274.desktop"

ICON_SRC=""
for cand in \
    "${BUNDLE_DIR}/_internal/config/bt-7274.png" \
    "${BUNDLE_DIR}/config/bt-7274.png" \
    "${ROOT_DIR}/config/bt-7274.png"; do
    if [[ -f "${cand}" ]]; then
        ICON_SRC="${cand}"
        break
    fi
done

if [[ -n "${ICON_SRC}" ]]; then
    cp -f "${ICON_SRC}" "${APPDIR}/bt-7274.png"
    cp -f "${ICON_SRC}" "${APPDIR}/.DirIcon"
    cp -f "${ICON_SRC}" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/bt-7274.png"
fi

echo "[AppImage] Staged AppDir at ${APPDIR}"
if command -v appimagetool >/dev/null 2>&1; then
    ARCH=x86_64 appimagetool "${APPDIR}" "${OUT_APPIMAGE}"
    echo "[AppImage] Created ${OUT_APPIMAGE}"
else
    echo "[AppImage] appimagetool not found in PATH — AppDir is ready."
    echo "           Run: ARCH=x86_64 appimagetool \"${APPDIR}\" \"${OUT_APPIMAGE}\""
fi
