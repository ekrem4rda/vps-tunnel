#!/bin/bash
# Usage: sudo bash reference/macos/install.sh     (after client.py fetch)
# Copies everything that runs as root to places only root can change, then removes the
# user-readable copy of system.json, which holds the private key.
set -euo pipefail
if [ "$(id -u)" -ne 0 ] || [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ]; then
  echo "Run with sudo from your normal account."; exit 1
fi
SRC="$(cd "$(dirname "$0")" && pwd)"
USER_HOME=$(dscl . -read "/Users/$SUDO_USER" NFSHomeDirectory | awk '{print $2}')
CFG="$USER_HOME/.config/vps-tunnel"
SB=$(PATH="$PATH:/opt/homebrew/bin:/usr/local/bin" command -v sing-box) || { echo "Install sing-box first."; exit 1; }
LIB=/usr/local/libexec/vps-tunnel; DB=/var/db/vps-tunnel
if pgrep -f "$LIB/sing-box run" >/dev/null; then echo "Stop the tunnel first."; exit 1; fi
[ -f "$CFG/system.json" ] || { echo "Run client.py fetch first."; exit 1; }
install -d -o root -g wheel -m 755 /usr/local/libexec "$LIB"
install -d -o root -g wheel -m 700 "$DB"
install -o root -g wheel -m 755 "$SRC/tunnel.sh" "$SRC/dns-forward.py" "$SB" "$LIB/"
install -o root -g wheel -m 600 "$CFG/system.json" "$CFG/meta.json" "$DB/"
"$LIB/sing-box" check -c "$DB/system.json"
rm -f "$CFG/system.json"
echo "Installed. Start: sudo $LIB/tunnel.sh    Recover: sudo $LIB/tunnel.sh stop"
