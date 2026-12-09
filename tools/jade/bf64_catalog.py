"""Read-only Jade BF64 metadata catalog for the verified Broken Bond layout."""
import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path

SECTOR = 2048
NO_LINK = 0xFFFFFFFFFFFFFFFF
MAX_TABLE_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 100_000


class FormatError(ValueError):
    """The input does not match the supported layout or has invalid bounds."""


class Span:
    def __init__(self, stream, start, size):
        self.stream, self.start, self.size = stream, start, size

    def read(self, offset, count):
        if not (0 <= offset <= self.size and 0 <= count <= self.size - offset):
            raise FormatError(f"range outside input: {offset:#x}+{count:#x}")
        self.stream.seek(self.start + offset)
        data = self.stream.read(count)
        if len(data) != count:
            raise FormatError("unexpected end of input")
        return data


def from_disc(image):
    """Locate the archive at the XDVDFS root without extracting any files."""
    for base in (0, 0xFB20, 0x20600, 0x2080000, 0xFD90000):
        pos = base + 32 * SECTOR
        if pos + 28 > image.size:
            continue
        header = image.read(pos, 28)
        if header[:20] == b"MICROSOFT*XBOX*MEDIA":
            break
    else:
        raise FormatError("no supported XDVDFS game partition found")
    sector, count = struct.unpack_from("<II", header, 20)
    if not 14 <= count <= MAX_TABLE_BYTES:
        raise FormatError("invalid disc root table size")
    root = image.read(base + sector * SECTOR, count)
    pending, seen, archive = [0], set(), None
    while pending:
        slot = pending.pop()
        offset = 4 * slot
        if slot in seen or offset + 14 > len(root):
            raise FormatError("invalid or cyclic disc directory link")
        seen.add(slot)
        left, right, sector, size, attributes, length = struct.unpack_from(
            "<HHIIBB", root, offset
        )
        if not length or offset + 14 + length > len(root):
            raise FormatError("invalid disc directory name")
        name = root[offset + 14 : offset + 14 + length].lower()
        if name == b"naruto.bf" and not attributes & 16:
            if archive is not None:
                raise FormatError("duplicate naruto.bf on disc")
            position = base + sector * SECTOR
            if position + size > image.size:
                raise FormatError("archive extent exceeds disc image")
            archive = Span(image.stream, image.start + position, size)
        pending.extend(link for link in (left, right) if link)
    if archive is None:
        raise FormatError("naruto.bf not present in the disc root")
    return archive


def table(archive, offset, stride):
    seen = set()
    yielded = 0
    while offset != NO_LINK:
        if offset < 68 or offset in seen:
            raise FormatError("invalid or cyclic BF64 table link")
        seen.add(offset)
        count, next_offset = struct.unpack("<IQ", archive.read(offset, 12))
        if not count or count * stride > MAX_TABLE_BYTES or yielded + count > MAX_RECORDS:
            raise FormatError("unreasonable BF64 table length")
        data = archive.read(offset + 12, count * stride)
        for pos in range(0, len(data), stride):
            yield data[pos : pos + stride]
        yielded += count
        offset = next_offset


def read_name(field):
    value, separator, _ = field.partition(b"\x00")
    if not value or not separator or any(c < 32 or c > 126 for c in value):
        raise FormatError("invalid BF64 record name")
    return value.decode("ascii")


def catalog(archive):
    header = archive.read(0, 68)
    magic, version, layout, files, folders = struct.unpack_from("<4s4I", header)
    file_stride_id, folder_stride, file_table, folder_table = struct.unpack_from(
        "<IIQQ", header, 44
    )
    if (magic, version, layout, file_stride_id, folder_stride) != (
        b"BF64", 1, 0x2A, 0x79, 84
    ):
        raise FormatError("unsupported BF64 layout (expected Broken Bond v1 / 0x2A)")
    if not 0 < files <= MAX_RECORDS or not 0 < folders <= MAX_RECORDS:
        raise FormatError("invalid BF64 entry counts")
    folder_rows = list(table(archive, folder_table, folder_stride))
    if len(folder_rows) < folders:
        raise FormatError("too few BF64 folder records")
    folder_names = [read_name(row[20:84]) for row in folder_rows[:folders]]
    records, ids = [], set()
    # The 0x79 layout's physical rows are 137 bytes. Treat table capacity as
    # distinct from the populated count; the observed padding slots use all-ones IDs.
    for row in table(archive, file_table, 137):
        key, offset, size, _, _, folder = struct.unpack_from("<IQ4I", row)
        if key == 0xFFFFFFFF:
            if offset != NO_LINK or size or folder != 0xFFFFFFFF:
                raise FormatError("invalid unused BF64 record")
            continue
        if key in ids or len(records) >= files or folder >= folders:
            raise FormatError("invalid count, duplicate ID, or invalid folder")
        if offset < 68 or offset + 4 + size > archive.size:
            raise FormatError(f"resource {key:08x} exceeds archive bounds")
        if struct.unpack("<I", archive.read(offset, 4))[0] != size:
            raise FormatError(f"size prefix mismatch for resource {key:08x}")
        ids.add(key)
        name = read_name(row[32:96])
        marker = re.search(r"_wow_([0-9a-f]{8})\.bin$", name, re.IGNORECASE)
        records.append({
            "id": f"{key:08x}",
            "folder": folder_names[folder],
            "name": name,
            "archive_payload_offset": offset + 4,
            "input_payload_offset": archive.start + offset + 4,
            "size": size,
            "world_key_from_name": bool(marker and int(marker.group(1), 16) == key),
        })
    if len(records) != files:
        raise FormatError("populated BF64 record count differs from header")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local naruto.bf or Xbox 360 ISO")
    parser.add_argument("--worlds", action="store_true", help="Only key-matched WOW names")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable metadata")
    args = parser.parse_args()
    try:
        with args.input.open("rb") as stream:
            image = Span(stream, 0, os.fstat(stream.fileno()).st_size)
            source = image if image.read(0, 4) == b"BF64" else from_disc(image)
            records = catalog(source)
    except (OSError, FormatError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    selected = [rec for rec in records if not args.worlds or rec["world_key_from_name"]]
    if args.json:
        print(json.dumps({"archive_offset": source.start, "record_count": len(records),
                          "selected_count": len(selected), "records": selected}, indent=2))
    else:
        for record in selected:
            print(f"{record['id']}  {record['archive_payload_offset']:>10}  "
                  f"{record['size']:>9}  {record['folder']}/{record['name']}")
        print(f"{len(selected)} selected / {len(records)} verified records")


if __name__ == "__main__":
    main()
