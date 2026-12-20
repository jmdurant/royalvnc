"""Check the generated Chrome input pairs without running a live visit."""

import struct
import tempfile
import unittest
import wave
from pathlib import Path

from media.visit_inputs import generate


class VisitInputsTest(unittest.TestCase):
    def test_distinct_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "inputs"
            generate(directory)
            with self.assertRaises(FileExistsError):
                generate(directory)
            for name, frequencies in [("viewer", [440, 540, 620, 510]), ("patient", [810] * 4)]:
                with wave.open(str(directory / f"{name}.wav"), "rb") as wav:
                    self.assertEqual(wav.getparams()[:4], (1, 2, 48_000, 96_000))
                    for hz in frequencies:
                        samples = struct.unpack("<24000h", wav.readframes(24_000))
                        # Count positive crossings during the middle 300 ms of each burst.
                        count = sum(samples[i] <= 0 < samples[i + 1] for i in range(2400, 16800))
                        self.assertAlmostEqual(count, hz * 0.3, delta=1)
                        self.assertEqual(any(samples[-4800:]), name == "patient")
            for name, width, height, luma in [
                ("viewer", 320, 240, [81, 145]),
                ("patient", 640, 480, [41, 210]),
            ]:
                with (directory / f"{name}.y4m").open("rb") as video:
                    self.assertEqual(
                        video.readline(),
                        f"YUV4MPEG2 W{width} H{height} F15:1 Ip A1:1 C420jpeg\n".encode(),
                    )
                    size = width * height * 3 // 2
                    for i in range(30):
                        self.assertEqual(video.readline(), b"FRAME\n")
                        frame = video.read(size)
                        self.assertEqual(len(frame), size)
                        self.assertEqual(frame[0], luma[i // 15])
                    self.assertEqual(video.read(1), b"")
