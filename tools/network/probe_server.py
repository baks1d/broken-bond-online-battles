"""UDP probe client for the roam relay (tools/network/roam_server.py).

Joins as one synthetic player (HELLO + STATE at ~20 Hz), optionally asks
NRSTATUS1, and reports who it saw in snapshots. Used by
scripts/test-online-server.ps1 and to verify two players seeing each other
without launching the game.

Examples:
  python tools/network/probe_server.py --host 127.0.0.1 --port 7777
  python tools/network/probe_server.py --name Agent1 --token a1110001 \
      --seconds 5 --timeout 120 --expect-other

Exit code 0: welcomed (id > 0) and, with --expect-other, at least one
other player was seen in a snapshot. Prints one JSON summary line.
"""
import argparse
import json
import socket
import sys
import time


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--bind-host", default="",
                        help="local address to bind (default: auto)")
    parser.add_argument("--port", type=int, default=7777)
    parser.add_argument("--name", default="Probe1")
    parser.add_argument("--token", default="a1110001")
    parser.add_argument("--seconds", type=float, default=4.0,
                        help="minimum seconds to stay connected")
    parser.add_argument("--timeout", type=float, default=30.0,
                        help="maximum seconds to wait for another player")
    parser.add_argument("--expect-other", action="store_true",
                        help="wait until another player is seen (up to --timeout)")
    parser.add_argument("--status", action="store_true",
                        help="also send NRSTATUS1 and include the reply")
    args = parser.parse_args(argv)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.1)
    if args.bind_host:
        sock.bind((args.bind_host, 0))
    sock.connect((args.host, args.port))

    started = time.monotonic()
    deadline = started + (args.timeout if args.expect_other else args.seconds)
    min_until = started + args.seconds
    seq = 0
    welcome_id = None
    status_reply = None
    snapshots = 0
    others = {}  # name -> {"count": n, "last": line}
    hello_next = 0.0
    state_next = 0.0
    status_sent = False

    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= hello_next and welcome_id is None:
            sock.sendto(f"NRHELLO1 {args.token} {args.name}\n".encode(), (args.host, args.port))
            hello_next = now + 0.5
        if args.status and not status_sent and welcome_id is not None:
            sock.sendto(b"NRSTATUS1\n", (args.host, args.port))
            status_sent = True
        if now >= state_next:
            x = seq * 0.5
            msg = (f"NRSTATE1 {args.token} {seq} 580027bc {x:.3f} 0.000 0.000 "
                   f"0.5000 7.000 1\n")
            sock.sendto(msg.encode(), (args.host, args.port))
            seq += 1
            state_next = now + 0.05
        try:
            data = sock.recv(65536)
        except (socket.timeout, OSError):
            # Windows: ConnectionResetError when the peer port is gone.
            data = b""
        if not data:
            if (args.expect_other and others and now >= min_until) or \
                    (not args.expect_other and now >= min_until):
                break
            continue
        text = data.decode("ascii", "replace")
        for line in text.splitlines():
            if line.startswith("NRWELCOME1 "):
                try:
                    welcome_id = int(line.split()[1])
                except (ValueError, IndexError):
                    pass
            elif line.startswith("NRSTATUSOK1 "):
                status_reply = line.strip()
            elif line.startswith("NRP1 "):
                snapshots += 1
                parts = line.split()
                if len(parts) >= 4:
                    entry = others.setdefault(parts[3], {"count": 0, "last": ""})
                    entry["count"] += 1
                    entry["last"] = line.strip()
        if now >= min_until and (not args.expect_other or others):
            if not args.status or status_reply:
                break

    summary = {
        "host": args.host,
        "port": args.port,
        "name": args.name,
        "welcome_id": welcome_id,
        "status": status_reply,
        "other_player_lines": snapshots,
        "others_seen": others,
        "seconds_connected": round(time.monotonic() - started, 2),
    }
    print(json.dumps(summary, ensure_ascii=False))
    ok = welcome_id not in (None, 0)
    if args.expect_other:
        ok = ok and bool(others)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
