#!/usr/bin/python3 -I
"""DNS forwarder: 127.0.0.1:53 -> 1.1.1.1:53, through the tunnel.
Binds port 53 as root, then permanently becomes the powerless "nobody" user."""
import os, pwd, socket, threading

UPSTREAM = ("1.1.1.1", 53)
SLOTS = threading.BoundedSemaphore(200)


def run(fn, *args):
    if not SLOTS.acquire(blocking=False):
        return False
    def job():
        try:
            fn(*args)
        except OSError:
            pass
        finally:
            SLOTS.release()
    threading.Thread(target=job, daemon=True).start()
    return True


def udp_handle(sock, data, addr):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        u.settimeout(5)
        u.connect(UPSTREAM)  # only accept replies from the upstream
        u.send(data)
        sock.sendto(u.recv(65535), addr)


def read_msg(s):
    buf = b""
    while len(buf) < 2 or len(buf) < 2 + int.from_bytes(buf[:2], "big"):
        chunk = s.recv(65535)
        if not chunk:
            return None
        buf += chunk
    return buf


def tcp_handle(client):
    with client:
        client.settimeout(5)
        q = read_msg(client)
        if q:
            with socket.create_connection(UPSTREAM, timeout=5) as up:
                up.sendall(q)
                r = read_msg(up)
                if r:
                    client.sendall(r)


def tcp_server(s):
    while True:
        try:
            client, _ = s.accept()
        except OSError:
            continue
        if not run(tcp_handle, client):
            client.close()


def main():
    port = int(os.environ.get("DNS_TEST_PORT", "53"))
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", port))
    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp.bind(("127.0.0.1", port))
    tcp.listen(50)
    if os.geteuid() == 0:
        n = pwd.getpwnam("nobody")
        os.setgroups([])
        os.setgid(n.pw_gid)
        os.setuid(n.pw_uid)
    print("listening", flush=True)
    threading.Thread(target=tcp_server, args=(tcp,), daemon=True).start()
    while True:
        try:
            data, addr = udp.recvfrom(65535)
        except OSError:
            continue
        run(udp_handle, udp, data, addr)


if __name__ == "__main__":
    main()
