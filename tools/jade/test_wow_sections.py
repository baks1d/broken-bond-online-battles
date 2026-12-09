import struct
import unittest

from bf64_catalog import FormatError
from wow_sections import SECTION_MAGIC, SectionDirectory


def section(key, body, magic=SECTION_MAGIC):
    return struct.pack("<III", len(body), magic, key) + body


class SectionDirectoryTests(unittest.TestCase):
    def test_exact_stream_boundaries_and_duplicates(self):
        first = section(1, b".wowROOT")
        second = section(2, b".gaoOBJECT")
        third = section(2, b"XYZ")
        parser = SectionDirectory(1)
        for i in range(0, len(first + second + third), 3):
            parser.feed((first + second + third)[i:i + 3])
        rows = parser.finish()
        self.assertEqual([x["tag"] for x in rows], ["wow", "gao", None])
        self.assertEqual([x["decoded_offset"] for x in rows],
                         [0, len(first), len(first) + len(second)])
        self.assertEqual([x["section_key"] for x in rows],
                         ["00000001", "00000002", "00000002"])

    def test_reject_bad_key(self):
        parser = SectionDirectory(2)
        with self.assertRaisesRegex(FormatError, "expected WOW root"):
            parser.feed(section(1, b".wowROOT"))

    def test_reject_truncated_body(self):
        parser = SectionDirectory(1)
        parser.feed(section(1, b".wowROOT")[:-1])
        with self.assertRaisesRegex(FormatError, "truncated"):
            parser.finish()

    def test_reject_truncated_header(self):
        parser = SectionDirectory(1)
        parser.feed(section(1, b".wow") + section(2, b".gao")[:9])
        with self.assertRaisesRegex(FormatError, "truncated"):
            parser.finish()

    def test_does_not_scan_past_bad_boundary(self):
        parser = SectionDirectory(1)
        with self.assertRaisesRegex(FormatError, "invalid inner section magic"):
            parser.feed(section(1, b".wow") + section(2, b".gao", magic=0) +
                        section(3, b".gao"))

    def test_pending_header_then_zero_length(self):
        parser = SectionDirectory(1)
        parser.feed(section(1, b".wow"))
        parser.feed(section(2, b""))
        self.assertEqual(parser.finish()[-1]["payload_size"], 0)
