"""Generate distinct Chrome capture files for both sides of a synthetic visit."""

import argparse
import math
import struct
import wave
from pathlib import Path

RATE = 48_000


def viewer_pulse(i):
    # Four 400 ms bursts with 15 ms ramps and 100 ms gaps in a two-second loop.
    step, offset = divmod(i, RATE // 2)
    gain = min(1, offset / 720, max(0, 19_200 - offset) / 720)
    hz = (440, 540, 620, 510)[step]
    return int(10_000 * gain * math.sin(2 * math.pi * hz * i / RATE))


def audio(path, sample):
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        out.writeframes(b"".join(struct.pack("<h", sample(i)) for i in range(2 * RATE)))


def video(path, width, height, colors):
    size = width * height
    with path.open("wb") as out:
        out.write(f"YUV4MPEG2 W{width} H{height} F15:1 Ip A1:1 C420jpeg\n".encode())
        for y, u, v in colors:
            frame = bytes([y]) * size + bytes([u]) * (size // 4) + bytes([v]) * (size // 4)
            for _ in range(15):
                out.write(b"FRAME\n" + frame)


def generate(directory):
    directory.mkdir(mode=0o700)
    audio(directory / "viewer.wav", viewer_pulse)
    video(directory / "viewer.y4m", 320, 240, [(81, 90, 240), (145, 54, 34)])
    audio(directory / "patient.wav", lambda i: int(9900 * math.sin(2 * math.pi * 810 * i / RATE)))
    video(directory / "patient.y4m", 640, 480, [(41, 240, 110), (210, 16, 146)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A new directory outside the checkout")
    generate(parser.parse_args().directory)
