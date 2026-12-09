"""Read the length-delimited section directory of a decoded Jade WOW."""
import struct

from bf64_catalog import FormatError

SECTION_MAGIC = 0xEEFFC099
MAX_SECTIONS = 100_000
TAGS = {b".wow": "wow", b".gao": "gao"}


class SectionDirectory:
    """Incremental parser retaining headers and metadata, not asset bytes."""
    def __init__(self, expected_world_key):
        self.expected_world_key = expected_world_key
        self.entries = []
        self._position = 0
        self._skip = 0
        self._header = bytearray()

    def feed(self, chunk):
        cursor = 0
        while cursor < len(chunk):
            if self._skip:
                step = min(self._skip, len(chunk) - cursor)
                self._skip -= step
                cursor += step
                self._position += step
                continue
            if len(self._header) < 12:
                step = min(12 - len(self._header), len(chunk) - cursor)
                self._header.extend(chunk[cursor:cursor + step])
                cursor += step
                if len(self._header) < 12:
                    break
            size, marker, key = struct.unpack_from("<III", self._header)
            if marker != SECTION_MAGIC:
                raise FormatError(f"invalid inner section magic at {self._position:#x}")
            prefix_size = min(size, 4)
            step = min(12 + prefix_size - len(self._header), len(chunk) - cursor)
            self._header.extend(chunk[cursor:cursor + step])
            cursor += step
            if len(self._header) < 12 + prefix_size:
                break
            tag = TAGS.get(bytes(self._header[12:]))
            if not self.entries and (key != self.expected_world_key or tag != "wow"):
                raise FormatError("first section is not the expected WOW root")
            if len(self.entries) >= MAX_SECTIONS:
                raise FormatError("too many inner WOW sections")
            self.entries.append({"section_key": f"{key:08x}",
                                 "decoded_offset": self._position,
                                 "payload_offset": self._position + 12,
                                 "payload_size": size,
                                 "tag": tag})
            self._position += len(self._header)
            self._skip = size - prefix_size
            self._header.clear()

    def finish(self):
        if self._skip or self._header:
            raise FormatError("truncated inner WOW section")
        if not self.entries:
            raise FormatError("empty WOW section directory")
        return self.entries
