#!/bin/bash
# krabiki launcher for macOS / Linux (double-click krabiki.command on macOS).
#
# 1. looks for Python >= 3.12 (portable from an earlier run first, then PATH and
#    standard macOS locations);
# 2. if none is found, offers to download a portable CPython
#    (python-build-standalone, pinned version + sha256) into
#    ~/.config/wanikani-ru/python (no admin rights needed), verifies sha256,
#    marks it in the ownership ledger (krabiki-installed.json) so «самоуничтожение»
#    can remove it;
# 3. makes sure httpx is installed (only newly installed distributions are
#    recorded as krabiki-owned);
# 4. starts «krabiki gui» (extra arguments are passed through).
set -u

DIR="$(cd "$(dirname "$0")" && pwd)"
SRC="$DIR/src"

# Self-heal: some unzippers drop the executable bit (then double-clicking
# krabiki.command fails) and macOS adds a quarantine flag to downloaded files.
# Running "bash krabiki.sh" needs no executable bit, so fix both right here.
chmod +x "$DIR/krabiki.sh" "$DIR/krabiki.command" 2>/dev/null || true
if [ "$(uname -s)" = "Darwin" ] && command -v xattr >/dev/null 2>&1; then
  xattr -d com.apple.quarantine "$DIR/krabiki.command" 2>/dev/null || true
  xattr -d com.apple.quarantine "$DIR/krabiki.sh" 2>/dev/null || true
fi

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/wanikani-ru"
PORTABLE_DIR="$CONFIG_DIR/python"
LEDGER="$CONFIG_DIR/krabiki-installed.json"

PBS_TAG="20261215"
PBS_VER="3.12.16"
PBS_BASE="https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG"

if [ ! -d "$SRC/krabiki" ]; then
  echo "ОШИБКА: рядом с лаунчером нет папки src/krabiki (запускайте из папки krabiki)." >&2
  exit 1
fi

python_ok() {
  [ -n "${1:-}" ] && [ -x "$1" ] || return 1
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1
}

find_python() {
  local cand
  if python_ok "$PORTABLE_DIR/bin/python3"; then
    printf '%s\n' "$PORTABLE_DIR/bin/python3"
    return 0
  fi
  if [ -n "${KRABIKI_LAUNCHER_ONLY_PORTABLE:-}" ]; then
    return 0
  fi
  for cand in \
    "$(command -v python3 2>/dev/null || true)" \
    "$(command -v python3.13 2>/dev/null || true)" \
    "$(command -v python3.12 2>/dev/null || true)" \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
    /usr/bin/python3
  do
    if python_ok "$cand"; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 0
}

download_portable() {
  local os arch asset sha url tmp got ans extracted
  os="$(uname -s)"
  arch="$(uname -m)"
  case "$os:$arch" in
    Darwin:arm64)
      asset="cpython-${PBS_VER}+${PBS_TAG}-aarch64-apple-darwin-install_only.tar.gz"
      sha="8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4" ;;
    Darwin:x86_64)
      asset="cpython-${PBS_VER}+${PBS_TAG}-x86_64-apple-darwin-install_only.tar.gz"
      sha="b97d29d167d50b9e266b853edfcf8a2ff7923fb063cdf72c7e8f62e4ea9fc2f6" ;;
    Linux:x86_64)
      asset="cpython-${PBS_VER}+${PBS_TAG}-x86_64-unknown-linux-gnu-install_only.tar.gz"
      sha="bcf13b51a5db1de95ae4e72498c0d46f14dd79a7fee55b58cb7f4166687b9093" ;;
    Linux:aarch64|Linux:arm64)
      asset="cpython-${PBS_VER}+${PBS_TAG}-aarch64-unknown-linux-gnu-install_only.tar.gz"
      sha="71bdb4f0109369e12e46517eaf12b0b665164afa7742845e7bca9344ae66e7ae" ;;
    *)
      echo "Неподдерживаемая система ($os/$arch). Установите Python 3.12+ вручную: https://www.python.org/downloads/"
      return 1 ;;
  esac
  if [ "$os" = "Linux" ] && ldd --version 2>&1 | grep -qi musl; then
    echo "musl-Linux не поддерживается этим лаунчером — установите Python 3.12+ вручную."
    return 1
  fi
  url="$PBS_BASE/$asset"
  echo "Python 3.12+ не найден."
  echo "Можно скачать переносной Python $PBS_VER (python-build-standalone, ~60–80 МБ) с GitHub"
  echo "и распаковать в $PORTABLE_DIR — без прав администратора."
  printf 'Скачать и установить? [y/N] '
  ans=""
  if [ -n "${KRABIKI_LAUNCHER_YES:-}" ]; then
    ans="$KRABIKI_LAUNCHER_YES"
  else
    read -r ans || true
  fi
  case "$ans" in
    y|Y|yes|YES|да|Да) ;;
    *)
      echo "Ок. Без Python krabiki не запустится; установите Python 3.12+ вручную: https://www.python.org/downloads/"
      return 1 ;;
  esac
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/krabiki-py.XXXXXX")" || return 1
  echo "Скачиваю $asset ..."
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --silent --show-error -o "$tmp/$asset" "$url" || { echo "Не удалось скачать."; rm -rf "$tmp"; return 1; }
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$tmp/$asset" "$url" || { echo "Не удалось скачать."; rm -rf "$tmp"; return 1; }
  else
    echo "Нужен curl или wget для скачивания."; rm -rf "$tmp"; return 1
  fi
  echo "Проверяю sha256 ..."
  got=""
  if command -v shasum >/dev/null 2>&1; then
    got="$(shasum -a 256 "$tmp/$asset" | awk '{print $1}')"
  elif command -v sha256sum >/dev/null 2>&1; then
    got="$(sha256sum "$tmp/$asset" | awk '{print $1}')"
  fi
  if [ "$got" != "$sha" ]; then
    echo "ОШИБКА: sha256 не совпал ($got). Файл удалён, установка отменена." >&2
    rm -rf "$tmp"
    return 1
  fi
  echo "Распаковываю ..."
  tar -xzf "$tmp/$asset" -C "$tmp" || { echo "Не удалось распаковать архив."; rm -rf "$tmp"; return 1; }
  extracted="$tmp/python"
  if [ ! -x "$extracted/bin/python3" ] && [ ! -x "$extracted/bin/python3.12" ]; then
    echo "В архиве нет python/bin/python3 — отмена."; rm -rf "$tmp"; return 1
  fi
  mkdir -p "$CONFIG_DIR" || { rm -rf "$tmp"; return 1; }
  rm -rf "$PORTABLE_DIR"
  mv "$extracted" "$PORTABLE_DIR" || { rm -rf "$tmp"; return 1; }
  rm -rf "$tmp"
  return 0
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  download_portable || exit 1
  PY="$PORTABLE_DIR/bin/python3"
  if [ ! -x "$PY" ]; then PY="$PORTABLE_DIR/bin/python3.12"; fi
  if [ ! -x "$PY" ]; then echo "ОШИБКА: переносной Python не найден в $PORTABLE_DIR" >&2; exit 1; fi
  PYVER="$("$PY" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo "$PBS_VER")"
  PYTHONPATH="$SRC" "$PY" -m krabiki.bootstrap record-python "$PORTABLE_DIR" --ledger "$LEDGER" --version "$PYVER" || echo "Предупреждение: не удалось записать учёт владения python." >&2
  PYTHONPATH="$SRC" "$PY" -m krabiki.bootstrap ensure-httpx --ledger "$LEDGER" || {
    echo "Не удалось поставить httpx (нужен для запросов к WaniKani API)." >&2
    exit 1
  }
else
  if ! "$PY" -c 'import httpx' >/dev/null 2>&1; then
    PYTHONPATH="$SRC" "$PY" -m krabiki.bootstrap ensure-httpx --ledger "$LEDGER" || {
      echo "Не удалось поставить httpx (нужен для запросов к WaniKani API)." >&2
      exit 1
    }
  fi
fi

cd "$DIR" || exit 1
export PYTHONPATH="$SRC${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" -m krabiki.cli gui "$@"
