import io
import struct
import unittest

from bf64_catalog import FormatError, Span
from wow_inspect import MAX_BLOCK, inspect_record


class WowTests(unittest.TestCase):
    key = 0x1234
    first = struct.pack("<I", key) + b".wowHELLO"

    def record(self, payload, identifier="00001234"):
        image = Span(io.BytesIO(payload), 0, len(payload))
        return image, {"input_payload_offset": 0, "size": len(payload),
                       "id": identifier, "name": "sample"}

    @staticmethod
    def block(length, payload):
        return struct.pack("<II", length, len(payload)) + payload

    def test_raw_block(self):
        image, record = self.record(self.block(len(self.first), self.first) + b"\0" * 4)
        result = inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))
        self.assertEqual(result["decoded_bytes"], len(self.first))
        self.assertEqual(result["raw_blocks"], 1)

    def test_codec_result_size_and_counts(self):
        image, record = self.record(self.block(len(self.first), b"X\x11\0\0") + b"\0" * 4)
        result = inspect_record(image, record, lambda _data, expected: self.first)
        self.assertEqual(result["compressed_blocks"], 1)
        with self.assertRaisesRegex(FormatError, "incorrect decoded"):
            inspect_record(image, record, lambda *_: b"x")

    def test_reject_oversized_block(self):
        image, record = self.record(self.block(MAX_BLOCK + 1, b"x") + b"\0" * 4)
        with self.assertRaisesRegex(FormatError, "invalid WOW block size"):
            inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))

    def test_reject_truncated_payload(self):
        data = struct.pack("<II", len(self.first), len(self.first) + 32) + self.first
        image, record = self.record(data)
        with self.assertRaisesRegex(FormatError, "invalid WOW block size"):
            inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))

    def test_reject_missing_lzo_end_marker(self):
        image, record = self.record(self.block(len(self.first), b"ABCD") + b"\0" * 4)
        with self.assertRaisesRegex(FormatError, "missing the LZO end marker"):
            inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))

    def test_reject_bad_record_end(self):
        image, record = self.record(self.block(len(self.first), self.first) + b"\1" * 4)
        with self.assertRaisesRegex(FormatError, "invalid WOW record terminator"):
            inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))

    def test_reject_wrong_inner_key(self):
        image, record = self.record(self.block(len(self.first), self.first) + b"\0" * 4, "00001235")
        with self.assertRaisesRegex(FormatError, "resource key and marker not found"):
            inspect_record(image, record, lambda *_: self.fail("unexpected codec call"))
