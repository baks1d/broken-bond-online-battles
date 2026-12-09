from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

from save_metadata import SIZE, STREAM_OFFSET, WORLD_OFFSET, inspect_profile, inspect_save


def sample(key=0xE1000FF4, body=b""):
    data = bytearray(SIZE)
    data[:9] = b"UBISG\x00\x00\x00\x03"
    data[WORLD_OFFSET:WORLD_OFFSET + 4] = key.to_bytes(4, "big")
    if body:
        encoded = zlib.compress(body)
        data[STREAM_OFFSET:STREAM_OFFSET + len(encoded)] = encoded
    return bytes(data)


class SaveMetadataTests(unittest.TestCase):
    def test_world_and_compression_not_completion(self):
        row = inspect_save(sample(body=b"sample decoded content" * 100))
        self.assertEqual(row["known_world"], "KonohaG01 list")
        self.assertEqual(row["known_zlib_decoded_bytes"], 2200)
        self.assertEqual(row["completed_story_and_unlocks"], "unverified")

    def test_blank_save_is_not_a_seed(self):
        row = inspect_save(sample(key=0xFFFFFFFF))
        self.assertFalse(row["has_world_key"])
        self.assertIsNone(row["known_zlib_decoded_bytes"])

    def test_fail_closed_on_wrong_shape_or_version(self):
        with self.assertRaises(ValueError):
            inspect_save(sample() + b"\0")
        with self.assertRaises(ValueError):
            inspect_save(sample()[:8] + b"\x04" + sample()[9:])

    def test_scratch_scope_and_required_xam_metadata(self):
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ordinary = workspace / "normal-profile"
            ordinary.mkdir()
            with self.assertRaises(ValueError):
                inspect_profile(workspace, ordinary)
            profile = workspace / "roam-test"
            account = profile / "user" / "0000000000000001" / "55530825"
            payload = account / "00000001" / "Autosave.ninjasave" / "Save.dat"
            payload.parent.mkdir(parents=True)
            payload.write_bytes(sample())
            self.assertEqual(inspect_profile(workspace, profile), [])
            header = account / "Headers" / "00000001" / "Autosave.ninjasave.header"
            header.parent.mkdir(parents=True)
            header.write_bytes(b"fixture")
            self.assertEqual(len(inspect_profile(workspace, profile)), 1)


if __name__ == "__main__":
    unittest.main()
