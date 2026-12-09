"""Read only structural metadata from a dedicated Naruto development profile."""

import argparse
import json
from pathlib import Path
import zlib

SIZE = 163_840
MAGIC = b"UBISG"
VERSION = 3
WORLD_OFFSET = 37
STREAM_OFFSET = 789
MAX_DECODED = 512 * 1024
TITLE = "55530825"
SLOTS = ("Autosave.ninjasave", "PlayerSave1.ninjasave")
WORLD_NAMES = {
    0x01002E37: "StartMenu",
    0x5100C709: "Hokage epic fight / original opening",
    0x3F00CA5C: "Prologue",
    0x580027BD: "E3 demo Konoha list",
    0xE1000FF4: "KonohaG01 list",
}


def inspect_save(data):
    """Report observed envelope; never assert that completion/unlocks are true."""
    if len(data) != SIZE or data[:5] != MAGIC:
        raise ValueError("not a supported fixed-size UBISG save")
    version = int.from_bytes(data[5:9], "big")
    if version != VERSION:
        raise ValueError("unsupported UBISG version")
    world = int.from_bytes(data[WORLD_OFFSET:WORLD_OFFSET + 4], "big")
    compressed_bytes = decoded_bytes = None
    if data[STREAM_OFFSET] != 0:
        decoder = zlib.decompressobj()
        try:
            decoded = decoder.decompress(data[STREAM_OFFSET:], MAX_DECODED + 1)
        except zlib.error:
            # Unknown or malformed body; report only the known envelope.
            decoded = None
        if decoded is not None and len(decoded) <= MAX_DECODED and decoder.eof:
            compressed_bytes = len(data) - STREAM_OFFSET - len(decoder.unused_data)
            decoded_bytes = len(decoded)
    return {
        "format": "UBISG",
        "version": version,
        "world_key_observed_at_offset_37": f"{world:08x}",
        "known_world": WORLD_NAMES.get(world),
        "has_world_key": world not in (0, 0xFFFFFFFF),
        "known_zlib_body_bytes": compressed_bytes,
        "known_zlib_decoded_bytes": decoded_bytes,
        "completed_story_and_unlocks": "unverified",
    }


def dedicated_profile(workspace, path):
    workspace = workspace.resolve(strict=True)
    if path.is_symlink() or path.is_junction():
        raise ValueError("a redirected profile is not allowed")
    profile = path.resolve(strict=True)
    if profile.parent != workspace or not profile.name.startswith("roam-") or not profile.is_dir():
        raise ValueError("profile must be a dedicated roam-* child of the local project workspace")
    return profile


def inside_profile(path, profile):
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(profile):
        raise ValueError("profile file points outside the dedicated directory")
    return resolved


def inspect_profile(workspace, path):
    profile = dedicated_profile(workspace, path)
    user = profile / "user"
    if not user.exists():
        return []
    user = inside_profile(user, profile)
    rows = []
    for account in sorted(user.iterdir()):
        if len(account.name) != 16 or any(c not in "0123456789ABCDEFabcdef" for c in account.name):
            continue
        for slot in SLOTS:
            payload = account / TITLE / "00000001" / slot / "Save.dat"
            header = account / TITLE / "Headers" / "00000001" / f"{slot}.header"
            if not payload.is_file() or not header.is_file():
                continue
            payload = inside_profile(payload, profile)
            inside_profile(header, profile)
            with payload.open("rb") as stream:
                data = stream.read(SIZE + 1)
            rows.append({"slot": slot, **inspect_save(data)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parents[3]
    try:
        rows = inspect_profile(workspace, args.profile)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps({"packages": rows}, indent=2))


if __name__ == "__main__":
    main()
