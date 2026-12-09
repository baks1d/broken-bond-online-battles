"""Read only structural metadata from a dedicated Naruto development profile."""

import argparse
import json
from pathlib import Path
import zlib

SIZE = 163_840
MAGIC = b"UBISG"
VERSION = 3
WORLD_OFFSET = 37
SECONDARY_WORLD_OFFSET = 781
STREAM_OFFSET = 789
CHECKSUM_OFFSET = 9
CHECKSUM_PAYLOAD_OFFSET = 13
MAX_KNOWN_STREAMS = 3
MAX_DECODED = 512 * 1024
TITLE = "55530825"
SLOTS = ("Autosave.ninjasave", "PlayerSave1.ninjasave")
WORLD_NAMES = {
    0x01002E37: "StartMenu",
    0x5100C709: "Hokage epic fight / original opening",
    0x3F00CA5C: "Prologue",
    0x580027BD: "E3 demo Konoha list",
    0xE1000FF4: "KonohaG01 list",
    0x2F00F0C8: "Mission 306 Sasuke fight list",
    0x7C0114BC: "Mission 307 hospital room list",
}


def envelope_checksum(data):
    """Big-endian wrapper checksum value for validated revision 3 saves."""
    return (~zlib.crc32(data[CHECKSUM_PAYLOAD_OFFSET:])) & 0xFFFFFFFF


def compressed_stream_metadata(data):
    """Bounded contiguous zlib blocks observed in populated opening saves."""
    offset = STREAM_OFFSET
    rows = []
    for _ in range(MAX_KNOWN_STREAMS):
        if offset >= len(data) or data[offset] == 0:
            break
        decoder = zlib.decompressobj()
        tail = data[offset:]
        try:
            decoded = decoder.decompress(tail, MAX_DECODED + 1)
        except zlib.error:
            break
        if not decoder.eof or len(decoded) > MAX_DECODED:
            break
        consumed = len(tail) - len(decoder.unused_data)
        if consumed <= 0:
            break
        rows.append({"offset": offset, "compressed_bytes": consumed, "decoded_bytes": len(decoded)})
        offset += consumed
    return rows

def inspect_save(data):
    """Report observed envelope; never assert that completion/unlocks are true."""
    if len(data) != SIZE or data[:5] != MAGIC:
        raise ValueError("not a supported fixed-size UBISG save")
    version = int.from_bytes(data[5:9], "big")
    if version != VERSION:
        raise ValueError("unsupported UBISG version")
    stored = int.from_bytes(data[CHECKSUM_OFFSET:CHECKSUM_PAYLOAD_OFFSET], "big")
    if envelope_checksum(data) != stored:
        raise ValueError("UBISG checksum mismatch")
    world = int.from_bytes(data[WORLD_OFFSET:WORLD_OFFSET + 4], "big")
    secondary_world = int.from_bytes(
        data[SECONDARY_WORLD_OFFSET:SECONDARY_WORLD_OFFSET + 4], "big"
    )
    streams = compressed_stream_metadata(data)
    compressed_bytes = streams[0]["compressed_bytes"] if streams else None
    decoded_bytes = streams[0]["decoded_bytes"] if streams else None
    return {
        "format": "UBISG",
        "version": version,
        "world_key_observed_at_offset_37": f"{world:08x}",
        "world_key_observed_at_offset_781": f"{secondary_world:08x}",
        "world_keys_agree": world == secondary_world,
        "known_world": WORLD_NAMES.get(world),
        "has_world_key": world not in (0, 0xFFFFFFFF),
        "known_zlib_body_bytes": compressed_bytes,
        "known_zlib_decoded_bytes": decoded_bytes,
        "ubisg_checksum_valid": True,
        "observed_contiguous_zlib_streams": streams,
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
