"""Send one online-mode command to a running game client.

Appends a line to that client's command file (the native host polls it
and translates it to the wire protocol); the client's replies land in
its net log file, shown with --log.

Examples:
  python tools/network/net_cmd.py <profile>/net_commands.txt chat hello there
  python tools/network/net_cmd.py <profile>/net_commands.txt trade 2 kunai 2 50
  python tools/network/net_cmd.py <profile>/net_commands.txt buy ration 1
  python tools/network/net_cmd.py <profile>/net_commands.txt accept
  python tools/network/net_cmd.py <profile>/net_commands.txt profile --log <profile>/net_log.txt
"""
import argparse
import sys
import time
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command_file", help="the client's net_commands.txt")
    parser.add_argument("command", nargs="+", help="command words, e.g. chat hello there")
    parser.add_argument("--log", default=None, help="net_log.txt to show after sending")
    parser.add_argument("--wait", type=float, default=1.2,
                        help="seconds to wait for the reply before showing the log")
    args = parser.parse_args(argv)

    path = Path(args.command_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = " ".join(args.command) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
    print(f"sent to {path}: {line.strip()}")
    if args.log:
        time.sleep(args.wait)
        log = Path(args.log)
        if log.exists():
            print(f"--- {log} (last 15 lines) ---")
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
            print("\n".join(tail) if tail else "(empty)")
        else:
            print(f"(no log yet at {log})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
