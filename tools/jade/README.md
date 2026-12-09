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
