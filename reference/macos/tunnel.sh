#!/bin/bash
# Whole-system tunnel for macOS. Installed root-owned by install.sh; run with sudo.
# Everything is restored on Ctrl+C or if the tunnel stops.
set -u
export PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME=/var/root
umask 077
[ "$(id -u)" -eq 0 ] || { echo "Run this with sudo."; exit 1; }

LIB=/usr/local/libexec/vps-tunnel
DB=/var/db/vps-tunnel
CONFIG="$DB/system.json"
STATE="$DB/dns-state"          # line 1: network service, then its DNS servers (none = automatic)
SB_PID=""; DNS_PID=""

flush_dns() { dscacheutil -flushcache; killall -HUP mDNSResponder 2>/dev/null; }

restore_dns() {
  [ -f "$STATE" ] || return 0
  local service servers
  service=$(head -1 "$STATE"); servers=$(tail -n +2 "$STATE")
  # shellcheck disable=SC2086  # one argument per DNS server
  networksetup -setdnsservers "$service" ${servers:-Empty} && rm -f "$STATE"
  flush_dns
}

cleanup() {
  trap - EXIT INT TERM HUP
  restore_dns
  [ -n "$DNS_PID" ] && kill "$DNS_PID" 2>/dev/null
  [ -n "$SB_PID" ] && kill "$SB_PID" 2>/dev/null
  wait 2>/dev/null
  echo "Tunnel is OFF. Normal network settings restored."
}
fail() { echo "ERROR: $*"; tail -15 "$DB/sing-box.log" 2>/dev/null; exit 1; }

if [ "${1:-}" = stop ]; then   # recovery, if the window was force-closed
  pkill -f "$LIB/sing-box run -c $CONFIG"; pkill -f "$LIB/dns-forward.py"
  restore_dns; echo "Stopped."; exit 0
fi

pgrep -f "$LIB/sing-box run -c $CONFIG" >/dev/null && { echo "Already running."; exit 1; }
restore_dns
trap cleanup EXIT
trap 'exit 1' INT TERM HUP

iface=$(route -n get default 2>/dev/null | awk '/interface:/{print $2}')
service=$(networksetup -listnetworkserviceorder | grep -B1 "Device: $iface)" | sed -nE '1s/^\([0-9*]+\) //p')
[ -n "$service" ] || fail "no network service for '$iface'. Turn other VPNs off first."

"$LIB/sing-box" run -c "$CONFIG" >"$DB/sing-box.log" 2>&1 & SB_PID=$!
for _ in $(seq 40); do
  kill -0 "$SB_PID" 2>/dev/null || fail "sing-box did not start"
  ifconfig | grep -q 'inet 172.19.0.1 ' && break
  sleep 0.5
done

/usr/bin/python3 -I "$LIB/dns-forward.py" >"$DB/dns.log" 2>&1 & DNS_PID=$!
sleep 1
kill -0 "$DNS_PID" 2>/dev/null || fail "DNS forwarder did not start (is port 53 in use?)"

{ echo "$service"; networksetup -getdnsservers "$service" | grep -E '^[0-9a-fA-F.:]+$'; } >"$STATE"
networksetup -setdnsservers "$service" 127.0.0.1 || fail "could not set DNS"
flush_dns; sleep 2

want=$(/usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["public_ip"])' "$DB/meta.json")
got=$(curl -q -4 -s -m 20 https://1.1.1.1/cdn-cgi/trace | sed -n 's/^ip=//p')
[ -n "$got" ] || fail "no internet through the tunnel"
[ -z "$want" ] || [ "$got" = "$want" ] || fail "exit IP is $got, expected $want"
curl -q -4 -s -m 20 -o /dev/null https://example.com || fail "names don't resolve through the tunnel"

echo "Tunnel is ON ($got). Keep this window open; press Ctrl+C to stop."
wait "$SB_PID"
echo "The tunnel stopped by itself."
