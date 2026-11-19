#!/usr/bin/env bash
# Швидка Linux-збірка в WSL: робота в ~/ (ext4), результат у Windows downloads/.
set -euo pipefail

WIN_ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD_ROOT="${HOME}/.cache/uartlistener_linux_build"
ICON_SRC="$WIN_ROOT/uart_listener_icon.ico"
SRC_PY="$WIN_ROOT/UartListener_V2.py"
OUT_WIN="$WIN_ROOT/downloads/UartListener_V2_Linux"

echo "==> Source: $WIN_ROOT"
echo "==> Build dir (WSL fs): $BUILD_ROOT"

need_apt=0
for pkg in python3 python3-pip python3-venv python3-tk binutils; do
  if ! dpkg -s "$pkg" >/dev/null 2>&1; then
    need_apt=1
    break
  fi
done
if [[ "$need_apt" -eq 1 ]]; then
  echo "==> Installing apt packages..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    python3 python3-pip python3-venv python3-tk binutils
else
  echo "==> apt packages already present"
fi

mkdir -p "$BUILD_ROOT/src" "$BUILD_ROOT/venv" "$WIN_ROOT/downloads"
cp -f "$SRC_PY" "$BUILD_ROOT/src/UartListener_V2.py"
cp -f "$ICON_SRC" "$BUILD_ROOT/src/uart_listener_icon.ico"
cd "$BUILD_ROOT/src"

if [[ ! -x "$BUILD_ROOT/venv/bin/pyinstaller" ]]; then
  echo "==> Creating venv + installing PyInstaller (one-time)..."
  python3 -m venv "$BUILD_ROOT/venv"
  # shellcheck disable=SC1091
  source "$BUILD_ROOT/venv/bin/activate"
  python -m pip install -q --upgrade pip
  python -m pip install -q pyserial "pyinstaller==6.17.0"
else
  # shellcheck disable=SC1091
  source "$BUILD_ROOT/venv/bin/activate"
  echo "==> Reusing venv"
fi

echo "==> PyInstaller..."
rm -rf "$BUILD_ROOT/src/dist" "$BUILD_ROOT/src/build"
pyinstaller --noconfirm --clean --onefile --windowed \
  --name UartListener_V2_Linux \
  --distpath "$BUILD_ROOT/src/dist" \
  --workpath "$BUILD_ROOT/src/build" \
  --specpath "$BUILD_ROOT/src" \
  --add-data "$BUILD_ROOT/src/uart_listener_icon.ico:." \
  "$BUILD_ROOT/src/UartListener_V2.py"

cp -f "$BUILD_ROOT/src/dist/UartListener_V2_Linux" "$OUT_WIN"
chmod +x "$OUT_WIN"
ls -lh "$OUT_WIN"
echo "==> Done: downloads/UartListener_V2_Linux"
echo "    (повторні збірки будуть швидші — venv уже готовий)"
