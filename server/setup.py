#!/usr/bin/env python3
"""Server side of vps-tunnel. Standard library only; needs a systemd Linux with nftables.

  sudo python3 setup.py install [--dns IP] [--service IP:PORT ...]
  sudo python3 setup.py client-info      # prints SECRETS as JSON; pipe it, don't display it
  sudo python3 setup.py status | rotate-keys | uninstall
  python3 setup.py render --out DIR      # write the files somewhere to look at; changes nothing
"""
import argparse, hashlib, io, ipaddress, json, os, platform, pwd, re, secrets, shutil
import subprocess, sys, time, urllib.request, uuid, zipfile
from pathlib import Path

ETC = Path("/etc/vps-tunnel")
LIB = Path("/usr/local/lib/vps-tunnel")
LOG = Path("/var/log/vps-tunnel/cloudflared.log")
UNITS = Path("/etc/systemd/system")
XUSER, CUSER = "vt-xray", "vt-cloudflared"
SERVICES = ["vps-tunnel-guard", "vps-tunnel-xray", "vps-tunnel-cloudflared"]
PORT = 10000

# Pinned and checksum-verified. To upgrade, change the version AND the official SHA-256 values.
XRAY = ("26.11.9", {
    "x86_64": ("Xray-linux-64.zip", "b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82"),
    "aarch64": ("Xray-linux-arm64-v8a.zip", "64ed6858982a7f5eb85d88b811089063bd4f17561f4c8f44e0f1dc8e6f6430be")})
CLOUDFLARED = ("2026.12.2", {
    "x86_64": ("cloudflared-linux-amd64", "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"),
    "aarch64": ("cloudflared-linux-arm64", "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947")})

PRIVATE4 = ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
            "192.0.0.0/24", "192.168.0.0/16", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4"]
PRIVATE6 = ["::/127", "::ffff:0:0/96", "64:ff9b::/96", "fc00::/7", "fe80::/10", "ff00::/8"]


def is_private(ip):
    return any(ipaddress.ip_address(ip) in ipaddress.ip_network(n) for n in PRIVATE4)


def parse_service(text):
    ip, _, port = text.partition(":")
    ip = str(ipaddress.IPv4Address(ip))
    if ipaddress.ip_address(ip).is_loopback:
        raise SystemExit(f"{text}: loopback can't be routed from the client; use the server's LAN/VPN address")
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise SystemExit(f"{text}: expected IP:PORT")
    return [ip, int(port)]


def new_state(dns, services, public_ip):
    return {"browse_key": str(uuid.uuid4()), "private_key": str(uuid.uuid4()), "path": "/" + secrets.token_hex(16),
            "dns": dns, "services": services, "public_ip": public_ip}


def xray_config(s):
    def only(tag, network, targets):
        rules = [{"action": "allow", "network": network, "ip": [ip + "/32"], "port": str(port)} for ip, port in targets]
        return {"tag": tag, "protocol": "freedom", "settings": {"finalRules": rules + [{"action": "block"}]}}

    outbounds = [{"tag": "direct", "protocol": "freedom",
                  "streamSettings": {"sockopt": {"domainStrategy": "UseIPv4"}}},
                 {"tag": "block", "protocol": "blackhole"}]
    rules = []
    if is_private(s["dns"]):
        outbounds.append(only("dns", "tcp,udp", [(s["dns"], 53)]))
        rules.append({"type": "field", "ip": [s["dns"] + "/32"], "port": "53", "outboundTag": "dns"})
    if s["services"]:
        outbounds.append(only("services", "tcp", s["services"]))
        rules += [{"type": "field", "user": ["private"], "network": "tcp", "ip": [ip + "/32"], "port": str(port),
                   "outboundTag": "services"} for ip, port in s["services"]]
    # Xray treats IPv4-mapped IPv6 as IPv4 and rejects that range, so only nftables lists it.
    blocked = PRIVATE4 + [n for n in PRIVATE6 if not n.startswith("::ffff")] + ([s["public_ip"] + "/32"] if s["public_ip"] else [])
    rules += [{"type": "field", "ip": blocked, "outboundTag": "block"},
              {"type": "field", "network": "tcp", "port": "25", "outboundTag": "block"}]
    return {
        "log": {"loglevel": "warning", "access": "none"},
        "dns": {"servers": [f"tcp+local://{s['dns']}:53"], "queryStrategy": "UseIPv4"},
        "inbounds": [{"listen": "127.0.0.1", "port": PORT, "protocol": "vmess",
                      "settings": {"clients": [{"id": s["browse_key"], "email": "browse"},
                                               {"id": s["private_key"], "email": "private"}]},
                      "streamSettings": {"network": "ws", "wsSettings": {"path": s["path"]}}}],
        "outbounds": outbounds,
        "routing": {"domainStrategy": "IPIfNonMatch", "rules": rules}}


def guard_rules(s, resolvers):
    # "ct original" also matches after Docker has rewritten the destination address.
    allow = lambda ip, proto, port: (f"    ct original ip daddr {ip} meta l4proto {proto} "
                                     f"ct original proto-dst {port} accept")
    xr = [allow(ip, "tcp", port) for ip, port in s["services"]]
    if is_private(s["dns"]):
        xr.insert(0, allow(s["dns"], "{ tcp, udp }", 53))
    cf = [f"    ip daddr 127.0.0.1 tcp dport {PORT} accept"]
    cf += [allow(ip, "{ tcp, udp }", 53) for ip in resolvers if is_private(ip)]
    private4 = PRIVATE4 + ([s["public_ip"]] if s["public_ip"] else [])
    nl = "\n"
    return f"""# Limits what the tunnel's two users may connect to. No other user or rule is touched.
table inet vps_tunnel
delete table inet vps_tunnel
table inet vps_tunnel {{
  set private4 {{ type ipv4_addr; flags interval; elements = {{ {", ".join(private4)} }} }}
  set private6 {{ type ipv6_addr; flags interval; elements = {{ {", ".join(PRIVATE6)} }} }}
  chain output {{
    type filter hook output priority filter - 10; policy accept;
    meta skuid "{XUSER}" goto xray
    meta skuid "{CUSER}" goto cloudflared
  }}
  chain xray {{
{nl.join(xr)}
    goto restricted
  }}
  chain cloudflared {{
{nl.join(cf)}
    goto restricted
  }}
  chain restricted {{
    ct state established,related accept
    ip daddr @private4 counter reject
    ip6 daddr @private6 counter reject
    tcp dport 25 counter reject
  }}
}}
"""


HARDENING = """NoNewPrivileges=true
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=true
PrivateDevices=true
ProtectSystem=strict
ProtectHome=true
ProtectProc=invisible
ProtectClock=true
ProtectHostname=true
ProtectKernelLogs=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK
RestrictNamespaces=true
RestrictRealtime=true
RestrictSUIDSGID=true
LockPersonality=true
MemoryDenyWriteExecute=true
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallFilter=~@privileged @resources
SystemCallErrorNumber=EPERM
UMask=0077
MemoryMax=512M
TasksMax=256"""


def service_unit(description, user, command, extra=""):
    return f"""[Unit]
Description={description}
After=network-online.target vps-tunnel-guard.service
Wants=network-online.target
Requires=vps-tunnel-guard.service

[Service]
User={user}
Group={user}
ExecStart={command}
Restart=on-failure
RestartSec=5
{extra}{HARDENING}

[Install]
WantedBy=multi-user.target
"""


def files(s, resolvers):
    """Everything that gets installed: path -> (content, mode, group)."""
    nft = shutil.which("nft", path="/usr/sbin:/sbin:/usr/bin:/bin") or "/usr/sbin/nft"
    return {
        ETC / "state.json": (json.dumps(s, indent=2), 0o600, "root"),
        ETC / "xray.json": (json.dumps(xray_config(s), indent=2), 0o640, XUSER),
        ETC / "guard.nft": (guard_rules(s, resolvers), 0o644, "root"),
        UNITS / "vps-tunnel-guard.service": (f"""[Unit]
Description=vps-tunnel: outbound limits
Before=vps-tunnel-xray.service vps-tunnel-cloudflared.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={nft} -f {ETC}/guard.nft

[Install]
WantedBy=multi-user.target
""", 0o644, "root"),
        UNITS / "vps-tunnel-xray.service": (service_unit(
            "vps-tunnel: Xray (loopback only)", XUSER, f"{LIB}/xray run -config {ETC}/xray.json"), 0o644, "root"),
        UNITS / "vps-tunnel-cloudflared.service": (service_unit(
            "vps-tunnel: Cloudflare quick tunnel", CUSER,
            f"{LIB}/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:{PORT}",
            f"StandardOutput=truncate:{LOG}\nStandardError=inherit\n"), 0o644, "root")}


def run(*cmd, check=True):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))}: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout


def write(path, content, mode, group="root"):
    import grp
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(content if isinstance(content, bytes) else content.encode())
    os.chown(tmp, 0, grp.getgrnam(group).gr_gid)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def download(url, sha256):
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError(f"checksum mismatch, refusing to install: {url}")
    return data


def install_binaries():
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine(), platform.machine())
    if arch not in XRAY[1]:
        raise SystemExit(f"unsupported CPU: {arch}")
    marker = LIB / "versions"
    want = f"{XRAY[0]} {CLOUDFLARED[0]}"
    if marker.exists() and marker.read_text() == want:
        return
    name, digest = XRAY[1][arch]
    z = download(f"https://github.com/XTLS/Xray-core/releases/download/v{XRAY[0]}/{name}", digest)
    xray = zipfile.ZipFile(io.BytesIO(z)).read("xray")
    name, digest = CLOUDFLARED[1][arch]
    cf = download(f"https://github.com/cloudflare/cloudflared/releases/download/{CLOUDFLARED[0]}/{name}", digest)
    write(LIB / "xray", xray, 0o755)
    write(LIB / "cloudflared", cf, 0o755)
    write(marker, want, 0o644)


def host_resolvers():
    found = re.findall(r"^nameserver\s+([0-9.]+)\s*$", Path("/etc/resolv.conf").read_text(), re.M)
    return found or ["127.0.0.53"]


def detect_public_ip():
    try:
        with urllib.request.urlopen("https://1.1.1.1/cdn-cgi/trace", timeout=10) as r:
            return str(ipaddress.IPv4Address(re.search(r"^ip=(.+)$", r.read().decode(), re.M).group(1)))
    except Exception:
        return ""


def tunnel_host():
    if not LOG.exists():
        return ""
    text = LOG.read_text(errors="replace")
    hosts = re.findall(r"https://([a-z0-9-]+\.trycloudflare\.com)", text)
    hosts = [h for h in hosts if h != "api.trycloudflare.com"]
    return hosts[-1] if hosts and "Registered tunnel connection" in text else ""


def apply(state):
    """Install everything; put the previous files back if anything fails."""
    for user in (XUSER, CUSER):
        try:
            pwd.getpwnam(user)
        except KeyError:
            run("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                "--shell", "/usr/sbin/nologin", user)
    install_binaries()
    write(LIB / "setup.py", Path(__file__).read_bytes(), 0o755)
    LOG.parent.mkdir(mode=0o750, exist_ok=True)
    new = files(state, host_resolvers())
    old = {p: (p.read_bytes(), p.stat().st_mode & 0o777) if p.exists() else None for p in new}
    try:
        for path, (content, mode, group) in new.items():
            write(path, content, mode, group)
        ETC.chmod(0o755)
        run("nft", "-c", "-f", ETC / "guard.nft")
        run(LIB / "xray", "run", "-test", "-config", ETC / "xray.json")
        LOG.unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", *SERVICES)
        run("systemctl", "restart", *SERVICES)
        for _ in range(45):
            if tunnel_host():
                break
            time.sleep(1)
        else:
            raise RuntimeError("cloudflared did not connect within 45 seconds; see " + str(LOG))
        for s in SERVICES:
            run("systemctl", "is-active", s)
    except BaseException:
        print("Install failed; restoring the previous state.", file=sys.stderr)
        run("systemctl", "disable", "--now", *SERVICES, check=False)
        run("nft", "delete", "table", "inet", "vps_tunnel", check=False)
        for path, previous in old.items():
            if previous:
                write(path, previous[0], previous[1], new[path][2])
            else:
                path.unlink(missing_ok=True)
        run("systemctl", "daemon-reload", check=False)
        if all(old.values()):
            run("systemctl", "enable", "--now", *SERVICES, check=False)
        raise


def load():
    p = ETC / "state.json"
    if not p.exists():
        raise SystemExit("not installed")
    return json.loads(p.read_text())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["install", "client-info", "status", "rotate-keys", "uninstall", "render"])
    ap.add_argument("--dns", help="DNS server the tunnel uses (default 1.1.1.1; may be your own, e.g. AdGuard)")
    ap.add_argument("--service", action="append", metavar="IP:PORT",
                    help="private TCP service only the private key may reach (repeatable)")
    ap.add_argument("--no-services", action="store_true", help="remove all private services")
    ap.add_argument("--out", help="directory for render")
    a = ap.parse_args()
    dns = str(ipaddress.IPv4Address(a.dns)) if a.dns else None
    services = [parse_service(x) for x in a.service] if a.service else ([] if a.no_services else None)

    if a.command == "render":
        if not a.out:
            ap.error("render needs --out")
        for path, (content, _, _) in files(new_state(dns or "1.1.1.1", services or [], ""), ["127.0.0.53"]).items():
            target = Path(a.out) / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        return
    if os.geteuid() != 0:
        raise SystemExit("run with sudo")

    if a.command == "install":
        if not shutil.which("nft") or not Path("/run/systemd/system").exists():
            raise SystemExit("needs systemd and nftables (e.g. sudo apt install nftables)")
        if (ETC / "state.json").exists():
            state = load()  # keep the keys; change only what was asked
            state["dns"] = dns or state["dns"]
            state["services"] = state["services"] if services is None else services
        else:
            state = new_state(dns or "1.1.1.1", services or [], detect_public_ip())
        apply(state)
        print("Installed. Tunnel is up. Fetch the client settings with client/client.py fetch.")
    elif a.command == "rotate-keys":
        s = load()
        apply(new_state(s["dns"], s["services"], s["public_ip"]))
        print("New keys are active; the old ones no longer work. Fetch the client settings again.")
    elif a.command == "client-info":
        s = load()
        host = tunnel_host()
        if not host:
            raise SystemExit("the tunnel is not connected")
        print(json.dumps({**s, "host": host}))
    elif a.command == "status":
        s = load()
        for name in SERVICES:
            print(f"{name}: {run('systemctl', 'is-active', name, check=False).strip()}")
        print(f"tunnel connected: {bool(tunnel_host())}\ndns: {s['dns']}\n"
              f"private services: {', '.join(f'{i}:{p}' for i, p in s['services']) or 'none'}")
    elif a.command == "uninstall":
        run("systemctl", "disable", "--now", *SERVICES, check=False)
        run("nft", "delete", "table", "inet", "vps_tunnel", check=False)
        for name in SERVICES:
            (UNITS / f"{name}.service").unlink(missing_ok=True)
        for d in (ETC, LIB, LOG.parent):
            shutil.rmtree(d, ignore_errors=True)
        run("systemctl", "daemon-reload", check=False)
        for user in (XUSER, CUSER):
            run("userdel", user, check=False)
        print("Removed.")


if __name__ == "__main__":
    main()
