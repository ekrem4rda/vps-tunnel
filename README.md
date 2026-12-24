# vps-tunnel

[Türkçe](README.tr.md)

Route your devices through your own server, and reach the server's private services, without opening any
inbound port. Made to be set up by an AI agent: point yours at this repository and it will follow
[AGENTS.md](AGENTS.md).

```
your apps → sing-box → Cloudflare quick tunnel → cloudflared → Xray → internet
            (device)                              (your server)      ↘ your private services
```

## Set it up
You need a Linux server with systemd that you can reach over SSH. Tell your agent:

> Set up https://github.com/ekrem4rda/vps-tunnel with my server. SSH host: `my-server`.

Or do it yourself:

```sh
scp server/setup.py my-server:/tmp/vps-tunnel-setup.py
ssh my-server 'sudo python3 /tmp/vps-tunnel-setup.py install'
python3 client/client.py fetch --ssh my-server     # needs sing-box 1.14+ on your device
python3 client/client.py test
python3 client/client.py proxy                     # SOCKS5/HTTP proxy on 127.0.0.1:1080
```

On Windows, use `python` instead of `python3`.

## What works where
| Part | Status |
|---|---|
| Server install | Tested automatically on Ubuntu 24.04. Written for x86_64 and arm64 with systemd. |
| Local proxy | The connection test runs automatically on Linux; config generation also on macOS and Windows. |
| Whole-system tunnel, macOS | [Reference scripts](reference/macos), simplified from a working setup. Not tested automatically. |
| Whole-system tunnel, Linux and Windows | Your agent writes the launcher, following AGENTS.md. |

## Security
- `cloudflared` and Xray run as separate users with no admin rights, in a systemd sandbox.
- Xray's rules and an nftables table both stop the tunnel from reaching the server's own network. Only the
  `IP:PORT` pairs you list are open, and only to the private key.
- Downloads are version-pinned and checksum-verified.

Know the limits:
- **Anyone with your keys can use your server.** If one leaks, run
  `sudo python3 /usr/local/lib/vps-tunnel/setup.py rotate-keys`.
- **No forward secrecy.** VMess traffic someone recorded could be decrypted if the key leaked later. The outer
  TLS connection normally protects against this. `--insecure-outer-tls` turns that certificate check
  off, so whoever intercepts the connection could record the inner traffic. It is off by default.
- **The tunnel is visible.** The network can see that you use a Cloudflare tunnel, when, and how much. Cloudflare
  sees your IP address and traffic volume. Follow your network's rules.
- **No kill switch**, and the tunnel is IPv4 only. IPv6 is refused while the whole-system tunnel is on.
- **Updates are manual**: change the pinned versions and checksums in `server/setup.py` and install again.
- Cloudflare quick tunnels have no uptime guarantee, and their address changes when they restart.
  Run `fetch` again when that happens.

## Uninstall
```sh
ssh my-server 'sudo python3 /usr/local/lib/vps-tunnel/setup.py uninstall'
```
Then delete `~/.config/vps-tunnel` on your device. On macOS with the whole-system tunnel, also delete
`/usr/local/libexec/vps-tunnel` and `/var/db/vps-tunnel`.

## License
[MIT](LICENSE). Xray, cloudflared and sing-box are separate projects with their own licenses.
