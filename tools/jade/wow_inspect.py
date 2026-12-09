"""Verify original WOW records in memory with explicitly selected miniLZO."""
import argparse
import ctypes
import json
import os
import struct
from pathlib import Path

from bf64_catalog import FormatError, Span, catalog, from_disc
from wow_sections import SectionDirectory

MAX_BLOCK = 131_072
MAX_STORED = MAX_BLOCK + MAX_BLOCK // 16 + 67
MAX_RECORD_BYTES = 64 * 1024 * 1024
LZO_EOF = b"\x11\x00\x00"


class MiniLzo:
    def __init__(self, path):
        # Do not search PATH, load a guessed name or download native code.
        self.library = ctypes.CDLL(str(path.resolve(strict=True)))
        self.library.lzo_version.argtypes = []
        self.library.lzo_version.restype = ctypes.c_uint
        if self.library.lzo_version() != 0x20A0:
            raise FormatError("expected miniLZO 2.10")
        self.library.jade_lzo_init.argtypes = []
        self.library.jade_lzo_init.restype = ctypes.c_int
        if self.library.jade_lzo_init() != 0:
            raise FormatError("miniLZO initialization failed")
        self.decode = self.library.lzo1x_decompress_safe
        self.decode.argtypes = (
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
        )
        self.decode.restype = ctypes.c_int

    def __call__(self, data, expected):
        if not (0 < expected <= MAX_BLOCK and 0 < len(data) <= MAX_STORED):
            raise FormatError("unsafe miniLZO buffer length")
        dest = ctypes.create_string_buffer(expected)
        actual = ctypes.c_size_t(expected)
        status = self.decode(data, len(data), dest, ctypes.byref(actual), None)
        if status != 0 or actual.value != expected:
            raise FormatError(f"miniLZO rejected input or length ({status}, {actual.value})")
        return dest.raw


def inspect_record(image, record, decompress, *, sections=False):
    """Report only metadata; a block is decoded and discarded immediately."""
    payload = record["input_payload_offset"]
    size = record["size"]
    cursor = total = compressed = raw_blocks = 0
    key_and_marker = struct.pack("<I", int(record["id"], 16)) + b".wow"
    directory = SectionDirectory(int(record["id"], 16)) if sections else None
    seen_header = False
    while size - cursor >= 8:
        expected, stored = struct.unpack("<II", image.read(payload + cursor, 8))
        cursor += 8
        if not (0 < expected <= MAX_BLOCK and 0 < stored <= min(MAX_STORED, size - cursor)):
            raise FormatError("invalid WOW block size")
        if total + expected > MAX_RECORD_BYTES:
            raise FormatError("WOW resource exceeds decoded size limit")
        data = image.read(payload + cursor, stored)
        # One observed equal-sized block is uncompressed; compressed blocks
        # on this validated layout have the LZO end marker. Reject ambiguity
        # rather than silently accepting a failing compressed block as raw.
        if stored == expected and not data.endswith(LZO_EOF):
            output = data
            raw_blocks += 1
        else:
            if not data.endswith(LZO_EOF):
                raise FormatError("compressed WOW block is missing the LZO end marker")
            output = decompress(data, expected)
            compressed += 1
        if len(output) != expected:
            raise FormatError("incorrect decoded WOW block length")
        if directory is not None:
            directory.feed(output)
        if cursor == 8:
            seen_header = key_and_marker in output[:128]
        total += expected
        cursor += stored
    if size - cursor != 4 or image.read(payload + cursor, 4) != b"\0" * 4:
        raise FormatError("invalid WOW record terminator")
    if not seen_header:
        raise FormatError("decoded WOW resource key and marker not found")
    report = {"id": record["id"], "name": record["name"], "decoded_bytes": total,
              "compressed_blocks": compressed, "raw_blocks": raw_blocks}
    if directory is not None:
        report["sections"] = directory.finish()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local naruto.bf or Xbox 360 ISO")
    parser.add_argument("--codec", type=Path, required=True, help="Verified local miniLZO DLL")
    select = parser.add_mutually_exclusive_group(required=True)
    select.add_argument("--id", type=lambda x: int(x, 16), help="One WOW resource ID, hexadecimal")
    select.add_argument("--all", action="store_true", help="Validate every key-matched WOW resource")
    parser.add_argument("--sections", action="store_true",
                        help="Include the inner section directory for a single ID")
    args = parser.parse_args()
    if args.sections and args.all:
        parser.error("--sections requires --id")
    try:
        decompress = MiniLzo(args.codec)
        with args.input.open("rb") as stream:
            image = Span(stream, 0, os.fstat(stream.fileno()).st_size)
            source = image if image.read(0, 4) == b"BF64" else from_disc(image)
            records = [rec for rec in catalog(source) if rec["world_key_from_name"] and
                       (args.all or int(rec["id"], 16) == args.id)]
            if not records:
                raise FormatError("no matching key-verified WOW resource")
            result = []
            for record in records:
                try:
                    result.append(inspect_record(image, record, decompress, sections=args.sections))
                except FormatError as error:
                    raise FormatError(f"{record['id']}: {error}") from error
    except (OSError, FormatError, AttributeError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    if args.all:
        print(json.dumps({"records": len(result), **{
            field: sum(row[field] for row in result)
            for field in ("decoded_bytes", "compressed_blocks", "raw_blocks")
        }}, indent=2))
    else:
        print(json.dumps(result[0], indent=2))


if __name__ == "__main__":
    main()
