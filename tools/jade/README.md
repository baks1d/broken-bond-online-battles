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
which suggests an uncompressed-block path. The envelope survey alone was signature evidence, not
a verified decoder. See the validation below for a pinned in-memory decoder,
exact output lengths, and complete input consumption. Still to inspect: the
decoded object table before claiming any mesh or placement support.

## Verified optional WOW codec

On Windows x64, with Visual Studio 2022 x64 C++ Build Tools already
installed, build the local optional codec and validate a single record
or the entire catalog:

    powershell -NoProfile -File tools/jade/build-local-minilzo.ps1
    python -B tools/jade/wow_inspect.py "C:\path\to\game.iso" --codec tools/jade/.lzo-local/minilzo.dll --id e1000ff3
    python -B tools/jade/wow_inspect.py "C:\path\to\game.iso" --codec tools/jade/.lzo-local/minilzo.dll --all

The script checks the upstream LZO 2.10 archive against the
[Debian source SHA-256](https://tracker.debian.org/news/956416/accepted-lzo2-210-01-source-into-unstable/)
before building the official safe decoder. Build products and third-party
source remain under ignored .lzo-local; never load another party's DLL.
No assets or decoded bytes are written or printed. Validation checks the
outer block envelope, safe decoder return code (which also rejects unconsumed
input), exact output length, and decoded WOW key/marker.

The actual compatible disc passed all 1,333 records: 12,854 compressed blocks,
one raw block, and 1,581,764,696 logical bytes streamed and discarded.
KonohaG01 passed with 23 compressed blocks and 2,982,762 logical bytes.
This verifies decoding only, not the inner object table or scene geometry.

## Decoded section directory

Add --sections to a single --id command to list section locations and
sizes within the decoded WOW without exporting its original data:

    python -B tools/jade/wow_inspect.py "C:\path\to\game.iso" --codec tools/jade/.lzo-local/minilzo.dll --id e1000ff3 --sections

Decoded sections are consecutive. Each begins with three little-endian
32-bit words: byte size of payload, marker 0xEEFFC099, and section key.
The next section begins immediately after the declared payload. The first
section keys to the requested BF64 ID and starts with .wow; other known
section tags are reported only on an explicit .gao prefix. Unknown section
prefixes are not interpreted. Repeated keys occur and are not collapsed.
Offsets are decoded-stream offsets, not ISO offsets.

Observed full byte coverage for 22 records spanning the actual catalog:

| WOW | Total sections | Explicit .gao sections |
|---|---:|---:|
| Human_Player (02000273) | 10 | 2 |
| StartMenu (01002e36) | 11 | 2 |
| Weapons (01000112) | 103 | 20 |
| SE_EP_Sanin010 (3f00966d) | 75 | 29 |
| KonohaG01 (e1000ff3) | 897 | 412 |

This directory validates payload boundaries but does not yet identify local
object transforms, vertex/index data or collision. The next verification
is correlating fields from a few .gao payloads with the corresponding
original objects in the native scene, not assuming all sections share one
schema. The layout here was derived from the compatible on-disc records,
not from any original engine source.
