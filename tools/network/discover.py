"""Discover battle servers and their open battles (Hamachi-style scan).

Sends NRDISCOVER1 to broadcast addresses of the local interfaces, to any
--host given, and optionally unicast-sweeps a VPN subnet prefix (e.g.
--scan 192.168.100 for a Nebula network - broadcast often does not cross
VPNs, unicast does). Prints one JSON document: every answering server
with its battle sessions (id, name, host player, size, state).

Examples:
  python tools/network/discover.py
  python tools/network/discover.py --scan 192.168.100
  python tools/network/discover.py --host 192.168.100.1 --port 7777
"""
import argparse
import json
import socket
import sys
import time


def local_broadcasts():
    out = set()
    try:
        _, _, ips = socket.gethostbyname_ex(socket.gethostname())
    except socket.error:
        ips = []
    for ip in ips:
        parts = ip.split(".")
        if len(parts) == 4 and parts[0] != "127":
            out.add(".".join(parts[:3] + ["255"]))
    out.add("255.255.255.255")
    return sorted(out)


def parse_reply(addr, text):
    lines = text.splitlines()
    if not lines or not lines[0].startswith("NRDISCOVEROK1"):
        return None
    fields = {}
    for tok in lines[0].split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            fields[k] = v
    battles = []
    for line in lines[1:]:
        parts = line.split()
        if len(parts) == 6 and parts[0] == "NRBAT1":
            battles.append({
                "id": int(parts[1]), "name": parts[2], "host": parts[3],
                "players": int(parts[4]), "state": parts[5],
            })
    return {
        "addr": f"{addr[0]}:{addr[1]}",
        "name": fields.get("name", "?"),
        "players": int(fields.get("players", "0")),
        "battles_open": int(fields.get("battles", "0")),
        "battles": battles,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=7777)
    parser.add_argument("--timeout", type=float, default=2.5)
    parser.add_argument("--host", action="append", default=[],
                        help="explicit host/IP to probe (repeatable)")
    parser.add_argument("--scan", action="append", default=[],
                        help="unicast sweep a /24 prefix, e.g. 192.168.100 (repeatable)")
    parser.add_argument("--no-broadcast", action="store_true",
                        help="skip interface broadcast probes")
    args = parser.parse_args(argv)

    targets = []
    seen_targets = set()

    def add(ip):
        if ip not in seen_targets:
            seen_targets.add(ip)
            targets.append(ip)

    for h in args.host:
        add(h)
    if not args.no_broadcast:
        for b in local_broadcasts():
            add(b)
    for prefix in args.scan:
        for i in range(1, 255):
            add(f"{prefix}.{i}")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.2)
    for ip in targets:
        try:
            sock.sendto(b"NRDISCOVER1\n", (ip, args.port))
        except OSError:
            pass

    servers = {}
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            data, addr = sock.recvfrom(65536)
        except socket.timeout:
            continue
        except OSError:
            continue
        parsed = parse_reply(addr, data.decode("ascii", "replace"))
        if parsed:
            servers[addr] = parsed

    out = {"servers": sorted(servers.values(), key=lambda s: s["addr"]),
           "probed": len(targets)}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
