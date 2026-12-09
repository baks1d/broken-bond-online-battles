from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from live_probe import command, latest_frame, profile_path, publish


class LiveProbeTests(unittest.TestCase):
    def test_numeric_bounds(self):
        self.assertEqual(command(1, 150, 0x1000, 0, 255, -10, 0, 0, 32767),
                         b"NRLIVE1 1 150 4096 0 255 -10 0 0 32767\n")
        for values in ((0, 150, 0, 0, 0, 0, 0, 0, 0),
                       (1, 1501, 0, 0, 0, 0, 0, 0, 0),
                       (1, 150, 0x800, 0, 0, 0, 0, 0, 0),
                       (1, 150, 0, 0, 0, 32768, 0, 0, 0)):
            with self.assertRaises(ValueError):
                command(*values)

    def test_isolation_publication_and_capture(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            profile = root / "roam-live-20261209-195208897"
            profile.mkdir()
            self.assertEqual(profile_path(root, profile), profile.resolve())
            with self.assertRaises(ValueError):
                profile_path(root, root)
            state = command(1, 150, 0, 0, 0, 0, 0, 0, 0)
            publish(profile, state)
            self.assertEqual((profile / "controller.txt").read_bytes(), state)
            with self.assertRaises(ValueError):
                publish(profile, state)
            frames = profile / "frames"
            frames.mkdir()
            (frames / "transition-00100-2x1.rgba").write_bytes(b"partial")
            (frames / "transition-00050-2x1.rgba").write_bytes(bytes(range(8)))
            png = latest_frame(profile)
            self.assertEqual(png.name, "capture-00050.png")
            self.assertTrue(png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
