# Jade archive catalog

Run from the repository root with Python 3; no dependencies, installation,
administrator rights, ISO extraction, or game-file writes are required.

    python -B tools/jade/bf64_catalog.py "C:\path\to\game.iso" --worlds
    python -B tools/jade/bf64_catalog.py "C:\path\to\naruto.bf" --json
    python -B -m unittest discover -s tools/jade -v

The tool recognizes the Broken Bond BF64 v1 / 0x2A archive as a standalone
file or directly inside a compatible Xbox 360 XDVDFS ISO. The text columns
are resource ID (hexadecimal), archive-relative payload offset, length, and
folder/name. JSON additionally reports offset within the input file. Both
offsets point after the four-byte stored size prefix. The catalog checks table
bounds, cycles, record uniqueness, payload bounds and every stored size prefix.
It lists metadata only and never exports assets.

Verified against the installed project's compatible local disc: 1,780
unique bounded records, including 1,333 names with a WOW key equal to the
resource ID. The header's nominal 0x79 file-record layout uses physical
137-byte slots in this dump. Other variants fail closed. The WOW labels identify
records, not complete decoded levels: mesh, collision, placement, and
dependency decoding are still unverified.

Primary references: the pinned port's
[world loader](https://github.com/jorjbarbosa/broken-bond-recomp/blob/v0.2.0-beta/src/gpu/host/title_loading.cpp),
[Xenia XDVDFS reader](https://github.com/xenia-project/xenia/blob/master/src/xenia/vfs/devices/disc_image_device.cc),
and the community
[BF64 format research](https://github.com/RetingencyPlan/le_quickbms_script_compendium/blob/master/sally_bf.bms).
The Python code is an independently written, read-only metadata reader.

## On-disc WOW block envelope

A read-only check on all 1,333 key-matched WOW records found the indexed
resource key as a little-endian 32-bit value immediately followed by the
literal .wow marker within the first 96 payload bytes. The record payload
can be walked as a series of two little-endian 32-bit lengths (candidate
decoded length, stored length), followed by that many stored bytes and a
four-byte zero terminator. All 1,333 sampled records end exactly at the
indexed size; decoded-length fields are positive and at most 131,072 bytes.

| Indexed resource | Blocks | Stored bytes (whole record) | Sum of candidate decoded lengths |
|---|---:|---:|---:|
| Human_Player (02000273) | 1 | 1,218 | 2,154 |
| StartMenu (01002e36) | 1 | 6,404 | 12,515 |
| Weapons (01000112) | 3 | 87,654 | 276,126 |
| KonohaG01 (e1000ff3) | 23 | 1,203,863 | 2,982,762 |

Every block in 1,332 records ended with the common LZO1X end-marker
candidate; the sole exception was an equal-length block (1,349 bytes),
which suggests an uncompressed-block path. This is signature evidence, not
a verified decoder. Next: test a pinned LZO1X decoder in memory, require
exact output lengths and complete input consumption, and then inspect the
decoded object table before claiming any mesh or placement support.
