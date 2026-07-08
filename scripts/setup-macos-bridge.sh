#!/usr/bin/env bash
# Sets up the MT5 Python bridge on macOS (Apple Silicon or Intel) against the
# official "MetaTrader 5.app", which bundles its own Wine.
#
# What this does:
#   1. Locates the MT5 app's bundled Wine + prefix
#   2. Installs Windows Python 3.9 (amd64) inside that prefix
#   3. Installs the MetaTrader5 + mt5linux packages in that Windows Python
#   4. Prints the command that starts the RPyC bridge on port 8001
#
# Prereqs: MetaTrader 5.app installed and ALREADY RUNNING + logged into your broker.
# Run this on the Mac itself (e.g. Saturn), not remotely.

set -euo pipefail

PYTHON_WIN_VERSION="3.9.13"
BRIDGE_PORT="${BRIDGE_PORT:-8001}"

APP="/Applications/MetaTrader 5.app"
[ -d "$APP" ] || { echo "ERROR: $APP not found. Install MT5 for Mac first."; exit 1; }

# The bundled Wine lives somewhere under Contents/SharedSupport; exact layout
# varies by MT5 build, so find it rather than hardcode it.
WINE="$(find "$APP/Contents" -name wine -type f -perm +111 2>/dev/null | head -1 || true)"
[ -n "$WINE" ] || { echo "ERROR: bundled wine binary not found under $APP/Contents."; exit 1; }
echo "Found wine: $WINE"

# Same story for the prefix: look for the drive_c that contains the terminal.
PREFIX_CANDIDATES=(
  "$HOME/Library/Application Support/net.metaquotes.wine.metatrader5"
  "$HOME/Library/Application Support/MetaTrader 5"
)
WINEPREFIX=""
for p in "${PREFIX_CANDIDATES[@]}"; do
  [ -d "$p/drive_c" ] && WINEPREFIX="$p" && break
done
[ -n "$WINEPREFIX" ] || {
  echo "ERROR: could not find the MT5 Wine prefix. Look for a drive_c dir under:"
  printf '  %s\n' "${PREFIX_CANDIDATES[@]}"
  echo "then re-run with: WINEPREFIX=<path> $0"
  exit 1
}
export WINEPREFIX
echo "Using prefix: $WINEPREFIX"

# 2. Windows Python
INSTALLER="/tmp/python-${PYTHON_WIN_VERSION}-amd64.exe"
if ! "$WINE" python.exe --version >/dev/null 2>&1; then
  echo "Downloading Windows Python ${PYTHON_WIN_VERSION}..."
  curl -fL "https://www.python.org/ftp/python/${PYTHON_WIN_VERSION}/python-${PYTHON_WIN_VERSION}-amd64.exe" -o "$INSTALLER"
  echo "Installing into Wine prefix (takes a few minutes)..."
  "$WINE" "$INSTALLER" /quiet InstallAllUsers=1 PrependPath=1 Include_test=0
fi
"$WINE" python.exe --version

# 3. Packages
echo "Installing MetaTrader5 + mt5linux inside Windows Python..."
"$WINE" python.exe -m pip install --upgrade pip
"$WINE" python.exe -m pip install MetaTrader5 mt5linux

# 4. Done — print the run command
cat <<EOF

============================================================
Bridge installed. Start it with (MT5 app must be running):

  WINEPREFIX="$WINEPREFIX" "$WINE" python.exe -m mt5linux --host 0.0.0.0 -p $BRIDGE_PORT python.exe

Keep it alive with pm2 (see ecosystem.config.cjs) and keep
port $BRIDGE_PORT OFF the public internet — tailnet/LAN only.
It is unauthenticated control of your trading account.
============================================================
EOF
