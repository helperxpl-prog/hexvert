#!/usr/bin/env bash
set -euo pipefail

# One-command Linux x86_64 release builder for BT-7274.
# Produces:
#   dist/bt-7274-linux-x86_64/
#   dist/bt-7274-linux-x86_64.tar.xz
#   dist/SHA256SUMS.txt

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

if [[ -x "${ROOT_DIR}/venv/bin/python" ]]; then
    PYTHON_BIN="${ROOT_DIR}/venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
else
    echo "[ERROR] python3 not found."
    exit 1
fi

echo "[Build] Using Python: ${PYTHON_BIN}"

if ! "${PYTHON_BIN}" -m PyInstaller --version >/dev/null 2>&1; then
    echo "[ERROR] PyInstaller is not installed in ${PYTHON_BIN}."
    echo "        Install it with: ${PYTHON_BIN} -m pip install pyinstaller"
    exit 1
fi

DIST_DIR="${ROOT_DIR}/dist"
BUILD_DIR="${ROOT_DIR}/build"
BUNDLE_NAME="bt-7274-linux-x86_64"
BUNDLE_DIR="${DIST_DIR}/${BUNDLE_NAME}"
ARCHIVE_PATH="${DIST_DIR}/${BUNDLE_NAME}.tar.xz"
CHECKSUM_PATH="${DIST_DIR}/SHA256SUMS.txt"

echo "[Build] Cleaning previous Linux build artifacts..."
rm -rf "${BUILD_DIR}" "${BUNDLE_DIR}" "${ARCHIVE_PATH}" "${CHECKSUM_PATH}"

echo "[Build] Running PyInstaller with bt-7274-linux.spec..."
"${PYTHON_BIN}" -m PyInstaller \
    --noconfirm \
    --clean \
    --distpath "${DIST_DIR}" \
    --workpath "${BUILD_DIR}" \
    "${ROOT_DIR}/bt-7274-linux.spec"

if [[ ! -x "${BUNDLE_DIR}/bt-7274" ]]; then
    echo "[ERROR] Expected executable ${BUNDLE_DIR}/bt-7274 was not produced."
    exit 1
fi

echo "[Build] Verifying no secrets or personal memory files leaked into bundle..."
for forbidden in "api_keys.json" "secrets.enc" ".keystore" "long_term.json"; do
    leaked="$(find "${BUNDLE_DIR}" -name "${forbidden}" 2>/dev/null || true)"
    if [[ -n "${leaked}" ]]; then
        echo "[ERROR] Forbidden file leaked into bundle: ${leaked}"
        rm -rf "${BUNDLE_DIR}"
        exit 1
    fi
done

echo "[Build] Staging install.sh and README into release bundle..."
cp -f "${ROOT_DIR}/scripts/install_linux.sh" "${BUNDLE_DIR}/install.sh"
chmod +x "${BUNDLE_DIR}/install.sh"
if [[ -f "${ROOT_DIR}/README.md" ]]; then
    cp -f "${ROOT_DIR}/README.md" "${BUNDLE_DIR}/README.md"
elif [[ -f "${ROOT_DIR}/readme.md" ]]; then
    cp -f "${ROOT_DIR}/readme.md" "${BUNDLE_DIR}/README.md"
fi
if [[ -f "${ROOT_DIR}/LICENSE" ]]; then
    cp -f "${ROOT_DIR}/LICENSE" "${BUNDLE_DIR}/LICENSE"
fi

echo "[Build] Creating ${ARCHIVE_PATH}..."
# xz: about a quarter smaller to download than gzip.
XZ_OPT="-6 -T0" tar -C "${DIST_DIR}" -cJf "${ARCHIVE_PATH}" "${BUNDLE_NAME}"

echo "[Build] Generating ${CHECKSUM_PATH}..."
(
    cd "${DIST_DIR}"
    sha256sum "${BUNDLE_NAME}.tar.xz" > "${CHECKSUM_PATH}"
)

echo ""
echo "[Build] Release build complete!"
echo "  - Bundle   : ${BUNDLE_DIR}"
echo "  - Archive  : ${ARCHIVE_PATH}"
echo "  - Checksum : ${CHECKSUM_PATH}"
cat "${CHECKSUM_PATH}"
