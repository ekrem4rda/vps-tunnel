#!/usr/bin/env python3
"""Client side of vps-tunnel. Standard library only; works on Linux, macOS and Windows.

  python3 client.py fetch --ssh HOST     # get settings from the server, write the sing-box configs
  python3 client.py proxy                # local proxy on 127.0.0.1:1080, no admin rights needed
  python3 client.py test                 # check the connection end to end

proxy.json   uses the "browse" key:  internet only.
system.json  uses the "private" key: whole-system tunnel plus your private services.
             Running it needs admin rights; see AGENTS.md for what that requires on each OS.
"""
import argparse, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

DEFAULT_DIR = Path.home() / ".config" / "vps-tunnel"
REMOTE = "/usr/local/lib/vps-tunnel/setup.py"


def outbound(info, key, address, insecure=False):
    return {"type": "vmess", "tag": "vps", "server": address, "server_port": 443, "uuid": info[key],
            "security": "aes-128-gcm", "alter_id": 0,
            "transport": {"type": "ws", "path": info["path"], "headers": {"Host": info["host"]}},
            "tls": {"enabled": True, "server_name": info["host"], "insecure": insecure}}


def proxy_config(info, address, insecure=False, port=1080):
    return {"log": {"level": "warn", "timestamp": True},
            "inbounds": [{"type": "mixed", "tag": "in", "listen": "127.0.0.1", "listen_port": port}],
            "outbounds": [outbound(info, "browse_key", address, insecure)]}


def system_config(info, address, insecure=False):
    # Order matters: DNS first, then your own services, then the local network, then everything else.
    rules = [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"}]
    if info["services"]:
        rules += [{"ip_cidr": [f"{ip}/32"], "port": [port], "network": ["tcp"], "outbound": "vps"}
                  for ip, port in info["services"]]
    rules += [{"ip_is_private": True, "outbound": "direct"}, {"ip_cidr": ["100.64.0.0/10"], "outbound": "direct"}]
    if info["public_ip"]:
        rules.append({"ip_cidr": [info["public_ip"] + "/32"], "outbound": "direct"})  # keeps plain SSH working
    rules.append({"ip_version": 6, "action": "reject"})  # the tunnel is IPv4 only: refuse IPv6, don't leak it
    return {"log": {"level": "warn", "timestamp": True},
            "dns": {"servers": [{"type": "udp", "tag": "dns", "server": info["dns"], "detour": "vps"}],
                    "final": "dns", "strategy": "ipv4_only"},
            "inbounds": [{"type": "tun", "tag": "tun", "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                          "mtu": 1400, "auto_route": True, "strict_route": True, "stack": "gvisor"}],
            "outbounds": [outbound(info, "private_key", address, insecure), {"type": "direct", "tag": "direct"}],
            "route": {"rules": rules, "final": "vps", "auto_detect_interface": True,
                      "default_domain_resolver": "dns"}}


def write_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o600)  # on Windows the user-profile ACL protects the file instead


def write_configs(info, directory, insecure=False):
    # A fixed IP avoids needing DNS (which goes through the tunnel) to start the tunnel.
    address = socket.getaddrinfo(info["host"], 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    write_private(directory / "proxy.json", proxy_config(info, address, insecure))
    write_private(directory / "system.json", system_config(info, address, insecure))
    write_private(directory / "meta.json", {"public_ip": info["public_ip"], "services": info["services"]})


def sing_box():
    path = shutil.which("sing-box")
    if not path:
        sys.exit("sing-box is not installed: https://sing-box.sagernet.org/installation/package-manager/")
    return path


def curl(port, url, *extra):
    r = subprocess.run(["curl", "-q", "-sS", "-m", "15", "--socks5-hostname", f"127.0.0.1:{port}", *extra, url],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def test(directory):
    meta = json.loads((directory / "meta.json").read_text())
    results = []
    # Both keys are tried through temporary local proxies, so no admin rights are needed.
    for name, file in (("browse", "proxy.json"), ("private", "system.json")):
        config = json.loads((directory / file).read_text())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        config = {"log": {"level": "warn"}, "outbounds": config["outbounds"][:1],
                  "inbounds": [{"type": "mixed", "listen": "127.0.0.1", "listen_port": port}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            write_private(path, config)
            with open(Path(tmp) / "log", "w+") as log:
                p = subprocess.Popen([sing_box(), "run", "-c", str(path)], stdout=log, stderr=log)
                try:
                    trace = None
                    for _ in range(4):
                        time.sleep(2)
                        trace = curl(port, "https://1.1.1.1/cdn-cgi/trace")
                        if trace:
                            break
                    exit_ip = dict(l.split("=", 1) for l in (trace or "").splitlines() if "=" in l).get("ip")
                    ok = bool(exit_ip) and (not meta["public_ip"] or exit_ip == meta["public_ip"])
                    results.append((f"{name}: internet exits from the server", ok))
                    results.append((f"{name}: names resolve", curl(port, "https://example.com", "-o", os.devnull) is not None))
                    for target in ("127.0.0.1:22", "169.254.169.254:80", "10.0.0.1:80"):
                        blocked = curl(port, f"http://{target}/", "--http0.9", "-o", os.devnull) is None
                        results.append((f"{name}: {target} on the server is blocked", blocked))
                    for ip, sport in meta["services"]:
                        reached = curl(port, f"http://{ip}:{sport}/", "--http0.9", "-o", os.devnull) is not None
                        want = name == "private"
                        results.append((f"{name}: {ip}:{sport} is {'reachable' if want else 'blocked'}", reached == want))
                    if not ok:
                        log.seek(0)
                        print(log.read()[-1500:], file=sys.stderr)
                finally:
                    p.terminate()
                    p.wait(10)
    for label, ok in results:
        print(("PASS  " if ok else "FAIL  ") + label)
    return all(ok for _, ok in results)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["fetch", "proxy", "test"])
    ap.add_argument("--ssh", metavar="HOST", help="SSH host (needs passwordless sudo on the server)")
    ap.add_argument("--info", metavar="FILE", help="client-info JSON file, instead of --ssh")
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--insecure-outer-tls", action="store_true",
                    help="don't verify Cloudflare's certificate; read SECURITY in README.md first")
    a = ap.parse_args()
    if a.command == "fetch":
        if a.info:
            raw = Path(a.info).read_text()
        elif a.ssh and not a.ssh.startswith("-"):
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", a.ssh, f"sudo -n python3 {REMOTE} client-info"],
                               capture_output=True, text=True)
            if r.returncode:
                sys.exit("could not fetch settings: " + r.stderr.strip())
            raw = r.stdout
        else:
            ap.error("fetch needs --ssh HOST or --info FILE")
        write_configs(json.loads(raw), a.dir, a.insecure_outer_tls)
        for f in ("proxy.json", "system.json"):
            subprocess.run([sing_box(), "check", "-c", str(a.dir / f)], check=True)
        print(f"Wrote proxy.json and system.json to {a.dir}. They contain keys: don't share or commit them.")
    elif a.command == "proxy":
        print("Proxy on 127.0.0.1:1080 (SOCKS5 and HTTP). Press Ctrl+C to stop.", flush=True)
        try:
            sys.exit(subprocess.run([sing_box(), "run", "-c", str(a.dir / "proxy.json")]).returncode)
        except KeyboardInterrupt:
            pass
    else:
        sys.exit(0 if test(a.dir) else 1)


if __name__ == "__main__":
    main()
