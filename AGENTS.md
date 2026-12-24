# Instructions for AI agents

You are helping one person route their own devices through **their own server**. The user owns the
server or has permission to use it. Work in this order. Don't skip the checks.

## 1. Ask and inspect
Ask for the SSH host, which devices will use the tunnel, and whether they want:
- their own DNS server (such as AdGuard Home or Pi-hole) instead of `1.1.1.1`
- access to private services on the server, as `IP:PORT`. Use the address the service listens on;
  loopback addresses are refused.

Then look, read-only, before changing anything: OS and CPU (`uname -m`), systemd, `nft`,
whether port 10000 is free, existing VPNs, and whether SSH access depends on something you might
disturb. Tell the user if you find a conflict.

Remind the user to follow the rules of the networks they use. This project does not try to hide that
a tunnel is in use.

## 2. Server (Linux with systemd, x86_64 or arm64)
```sh
scp server/setup.py HOST:/tmp/vps-tunnel-setup.py
ssh HOST 'sudo python3 /tmp/vps-tunnel-setup.py install --dns 1.1.1.1 --service 100.64.0.5:443'
ssh HOST 'sudo python3 /usr/local/lib/vps-tunnel/setup.py status'
```
`--dns` and `--service` are optional. Running `install` again keeps the keys and changes only what you
pass. A failed install restores the previous state. No inbound port needs opening.

Not systemd or not Linux? Use `setup.py render --out DIR` to see the intended result and port it,
keeping every rule in section 5.

## 3. Client (any OS)
Install [sing-box](https://sing-box.sagernet.org/installation/package-manager/) 1.14 or newer, then:
```sh
python3 client/client.py fetch --ssh HOST
python3 client/client.py test
```
Every line must say PASS. `python3 client/client.py proxy` then gives a proxy on `127.0.0.1:1080` with no
admin rights. This may be all the user needs.

## 4. Whole-system tunnel (you write the OS-specific part)
`system.json` is a ready sing-box config with a TUN interface. You supply the launcher:

| OS | What to do |
|---|---|
| macOS | Use `reference/macos/`. Apps there ignore the TUN for DNS unless system DNS points at it. |
| Linux | A root-owned systemd unit running `sing-box run -c /etc/vps-tunnel-client/system.json`. Check that systemd-resolved really uses the tunnel (`resolvectl status`). |
| Windows | An elevated service or scheduled task. Put files in a folder only Administrators and SYSTEM can read or change (check with `icacls`). sing-box needs `wintun`, which its Windows build includes. |
| Android, iOS | Import the config in the official sing-box app. Give each device its own key if you extend the server for it. |

The launcher must:
1. refuse to start if another copy or a conflicting full-tunnel VPN is running
2. save the DNS settings before changing them, and restore them on every exit, including crashes
3. check that the exit IP is the server's and that names resolve, and otherwise stop and say so
4. provide a separate recovery command
5. warn the user that when the tunnel stops, traffic returns to the normal network (there is no kill switch)

Warn the user first if starting or stopping the tunnel could cut your own connection.

## 5. Security rules. Do not weaken these
- **Anything that runs as root/admin must be changeable only by root/admin**: scripts, config and the
  sing-box binary itself. Homebrew and user-folder binaries are not; copy them.
- **Two keys.** `browse` reaches only the internet. `private` also reaches the listed services, so keep
  `system.json` readable only by root/admin and delete the user-readable copy after installing it.
- **Never print, log, commit or paste** `client-info`, `state.json`, `xray.json`, `proxy.json` or
  `system.json`. If a key is exposed, run `rotate-keys` and fetch again.
- Xray listens on loopback only. Don't open an inbound port for it.
- Keep both layers of blocking: Xray's rules and the nftables table. Add single `IP:PORT` entries,
  never ranges. Services with no login of their own rely entirely on the private key; tell the user.
- Keep checksum verification. When upgrading, take the new SHA-256 from the official release.
- Leave `--insecure-outer-tls` off unless the user has read the README's security section and chosen it.

## 6. Finish
Run `client.py test` again, and check the whole-system tunnel yourself if you built one. Tell the user
how to start, stop, recover and uninstall, and state plainly anything you could not test.

## Troubleshooting
- **Stopped working after a server restart:** the quick-tunnel address changed. Run `client.py fetch`
  over a network where SSH works, then reinstall the system config.
- **Certificate error in the sing-box log:** the network is replacing Cloudflare's certificate.
  See "School and other networks that inspect HTTPS" in the README. Explain the cost and let the user choose.
- **Private service fails but the internet works:** check the service listens on that exact address, and
  that another VPN on the client isn't claiming the route.
- **Server logs:** `journalctl -u vps-tunnel-xray` and `/var/log/vps-tunnel/cloudflared.log` (has the address).
