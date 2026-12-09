import io
import struct
import unittest

from bf64_catalog import NO_LINK, FormatError, Span, catalog, from_disc


def archive_bytes():
    raw = bytearray(512)
    struct.pack_into("<4s4I", raw, 0, b"BF64", 1, 0x2A, 1, 1)
    struct.pack_into("<IIQQ", raw, 44, 0x79, 84, 180, 68)
    struct.pack_into("<IQ", raw, 68, 1, NO_LINK)
    raw[100:105] = b"ROOT\x00"
    struct.pack_into("<IQ", raw, 180, 1, NO_LINK)
    struct.pack_into("<IQ4I", raw, 192, 0x1234, 420, 4, 0, 0, 0)
    name = b"Test_wow_00001234.bin\x00"
    raw[224 : 224 + len(name)] = name
    struct.pack_into("<I", raw, 420, 4)
    return raw


def disc_bytes():
    raw = bytearray(37 * 2048)
    raw[32 * 2048 : 32 * 2048 + 20] = b"MICROSOFT*XBOX*MEDIA"
    struct.pack_into("<II", raw, 32 * 2048 + 20, 33, 128)
    struct.pack_into("<HHIIBB", raw, 33 * 2048, 0, 0, 34, 512, 0, 9)
    raw[33 * 2048 + 14 : 33 * 2048 + 23] = b"naruto.bf"
    raw[34 * 2048 : 34 * 2048 + 512] = archive_bytes()
    return raw


def span(data):
    return Span(io.BytesIO(data), 0, len(data))


class CatalogTests(unittest.TestCase):
    def test_bare_archive(self):
        record, = catalog(span(archive_bytes()))
        self.assertEqual(record["id"], "00001234")
        self.assertEqual(record["folder"], "ROOT")
        self.assertEqual(record["archive_payload_offset"], 424)
        self.assertEqual(record["size"], 4)
        self.assertTrue(record["world_key_from_name"])

    def test_disc_archive(self):
        record, = catalog(from_disc(span(disc_bytes())))
        self.assertEqual(record["input_payload_offset"], 34 * 2048 + 424)

    def test_truncated_header(self):
        with self.assertRaises(FormatError):
            catalog(span(archive_bytes()[:64]))

    def test_truncated_table(self):
        with self.assertRaises(FormatError):
            catalog(span(archive_bytes()[:300]))

    def test_out_of_bounds_payload(self):
        with self.assertRaisesRegex(FormatError, "exceeds archive"):
            catalog(span(archive_bytes()[:425]))

    def test_bad_size_prefix(self):
        raw = archive_bytes()
        struct.pack_into("<I", raw, 420, 5)
        with self.assertRaisesRegex(FormatError, "size prefix mismatch"):
            catalog(span(raw))

    def test_cyclic_table(self):
        raw = archive_bytes()
        struct.pack_into("<Q", raw, 184, 180)
        with self.assertRaisesRegex(FormatError, "cyclic"):
            catalog(span(raw))

    def test_cyclic_disc_directory(self):
        raw = disc_bytes()
        struct.pack_into("<H", raw, 33 * 2048, 8)
        struct.pack_into("<HHIIBB", raw, 33 * 2048 + 32, 8, 0, 34, 0, 0, 1)
        raw[33 * 2048 + 46] = 88
        with self.assertRaisesRegex(FormatError, "cyclic"):
            from_disc(span(raw))


if __name__ == "__main__":
    unittest.main()
