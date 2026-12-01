"""Build-time check, run when the runner environment is set up: a real encode
of a tiny clip with every codec the agent uses, through the exact tool paths in
config, then the real variant builder on it. A missing codec fails here, not
in the middle of an upload."""
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config, video


def main():
    for name, path in [("ffmpeg", config.FFMPEG), ("ffprobe", config.FFPROBE),
                       ("openssl", config.OPENSSL), ("git", config.GIT)]:
        r = subprocess.run([path, "-version" if name != "openssl" else "version"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f"FAIL {name} at {path}")
            return 1
        print(f"ok   {name} at {path}: {r.stdout.splitlines()[0][:60]}")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        src = d / "tiny.mp4"
        r = subprocess.run([config.FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=3",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f"FAIL encode libx264/aac: {r.stderr.strip()[:300]}")
            return 1
        info = video.probe(src)
        assert (info["width"], info["height"]) == (360, 640), info
        for rnd in (1, 2, 3):
            out = d / f"r{rnd}.mp4"
            res = video.build_variant(src, rnd, out)
            o = res["output"]
            if (o["width"], o["height"]) != (config.TARGET_W, config.TARGET_H) or o["codec"] != "h264":
                print(f"FAIL round {rnd}: {o}")
                return 1
            print(f"ok   round {rnd}: 360x640 -> {o['width']}x{o['height']} {o['duration']:.2f}s")
    print("selfcheck passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
