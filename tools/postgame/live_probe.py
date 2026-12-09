"""Publish one bounded game-controller state or copy the latest own game frame."""
import argparse
import os
from pathlib import Path
import re
import struct
import tempfile
import zlib

PROFILE = re.compile(r"roam-live-[0-9]{8}-[0-9]{9}(-[0-9]+)?\Z")
FRAME = re.compile(r"transition-([0-9]{5,})-([0-9]+)x([0-9]+)\.rgba\Z")


def profile_path(workspace, path):
    workspace = workspace.resolve(strict=True)
    if path.is_symlink() or path.is_junction():
        raise ValueError("redirected profile")
    profile = path.resolve(strict=True)
    if profile.parent != workspace or not PROFILE.fullmatch(profile.name) or not profile.is_dir():
        raise ValueError("not a dedicated live test profile")
    return profile


def plain_file(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError("redirected test file")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("test file is not a private regular file")
    return path


def command(seq, ttl_ms, buttons, lt, rt, lx, ly, rx, ry):
    if not 1 <= seq <= 1_000_000_000 or not 10 <= ttl_ms <= 1500:
        raise ValueError("sequence or duration out of range")
    if not 0 <= buttons <= 0xFFFF or buttons & ~0xF3FF:
        raise ValueError("invalid XInput button mask")
    if not all(0 <= v <= 255 for v in (lt, rt)) or not all(-32768 <= v <= 32767 for v in (lx, ly, rx, ry)):
        raise ValueError("trigger or stick out of range")
    return f"NRLIVE1 {seq} {ttl_ms} {buttons} {lt} {rt} {lx} {ly} {rx} {ry}\n".encode("ascii")


def publish(profile, data):
    mailbox = plain_file(profile / "controller.txt")
    if mailbox.exists():
        with mailbox.open("rb") as stream:
            old = stream.read(129)
        if len(old) > 128:
            raise ValueError("unexpected oversized existing controller publication")
        before = old.split()
        if len(before) > 1 and before[0] == b"NRLIVE1" and int(data.split()[1]) <= int(before[1]):
            raise ValueError("sequence must increase")
    descriptor, temp = tempfile.mkstemp(prefix=".controller-", suffix=".tmp", dir=profile)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temp, mailbox)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def png_chunk(tag, body):
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))


def latest_frame(profile):
    frames = profile / "frames"
    if frames.is_symlink() or frames.is_junction() or frames.resolve(strict=True).parent != profile:
        raise ValueError("redirected capture directory")
    valid = []
    for path in frames.iterdir():
        match = FRAME.fullmatch(path.name)
        if match:
            valid.append((int(match[1]), int(match[2]), int(match[3]), path))
    for number, width, height, path in sorted(valid, reverse=True):
        if not (1 <= width <= 1280 and 1 <= height <= 720):
            continue
        plain_file(path)
        size = width * height * 4
        if path.stat().st_size != size:
            continue
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        if len(raw) != size:
            continue
        pitch = width * 4
        rows = b"".join(b"\0" + raw[start:start + pitch] for start in range(0, size, pitch))
        result = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        result += png_chunk(b"IDAT", zlib.compress(rows)) + png_chunk(b"IEND", b"")
        target = plain_file(profile / f"capture-{number:05}.png")
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(result)
        return target
    raise ValueError("no complete own game frame yet")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    send = sub.add_parser("send")
    send.add_argument("seq", type=int)
    send.add_argument("--ttl", type=int, default=180)
    send.add_argument("--buttons", type=lambda x: int(x, 0), default=0)
    for name in ("lt", "rt", "lx", "ly", "rx", "ry"):
        send.add_argument("--" + name, type=int, default=0)
    sub.add_parser("frame")
    args = parser.parse_args()
    try:
        profile = profile_path(Path(__file__).resolve().parents[3], args.profile)
        if args.action == "send":
            publish(profile, command(args.seq, args.ttl, args.buttons, args.lt, args.rt,
                                     args.lx, args.ly, args.rx, args.ry))
        else:
            print(latest_frame(profile))
    except (OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
