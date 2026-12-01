"""Download, inspect and build the per-round variant of a reel.

Round 1: original file (upscaled only if the real file is small).
Round 2: first 0.5 s trimmed.
Round 3: first 1.0 s trimmed + 3% zoom.
Speed is never changed."""
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

from . import config

ROUND_TRIM = {1: 0.0, 2: 0.5, 3: 1.0}
ROUND_ZOOM = {1: 1.0, 2: 1.0, 3: 1.03}


class VideoError(RuntimeError):
    pass


def download(url, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    if dest.stat().st_size < 10_000:
        raise VideoError(f"download too small ({dest.stat().st_size} bytes)")
    return dest


def probe(path: Path):
    """Resolution of the file we actually have. Metadata from the API lies:
    some reels claim 1080x1920 and the delivered file is 720x1280."""
    r = subprocess.run([config.FFPROBE, "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,codec_name:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise VideoError(f"ffprobe failed: {r.stderr.strip()[:300]}")
    d = json.loads(r.stdout)
    s = d["streams"][0]
    return {"width": int(s["width"]), "height": int(s["height"]), "codec": s.get("codec_name"),
            "duration": float(d.get("format", {}).get("duration") or 0)}


def has_audio(path: Path):
    r = subprocess.run([config.FFPROBE, "-v", "error", "-select_streams", "a",
                        "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return bool(r.stdout.strip())


def needs_upscale(info):
    return info["width"] < config.TARGET_W or info["height"] < config.TARGET_H


def _filters(info, round_no):
    f = []
    w, h = info["width"], info["height"]
    if needs_upscale(info):
        # high-quality scale to 1080 wide, keep aspect, pad to 1080x1920 if not 9:16,
        # then a mild sharpen so burned-in captions stay crisp
        f.append(f"scale={config.TARGET_W}:{config.TARGET_H}:force_original_aspect_ratio=decrease:flags=lanczos")
        f.append(f"pad={config.TARGET_W}:{config.TARGET_H}:(ow-iw)/2:(oh-ih)/2:color=black")
        f.append("unsharp=5:5:0.7:5:5:0.0")
        w, h = config.TARGET_W, config.TARGET_H
    z = ROUND_ZOOM[round_no]
    if z != 1.0:
        zw, zh = (int(w * z) // 2) * 2, (int(h * z) // 2) * 2
        f.append(f"scale={zw}:{zh}:flags=lanczos")
        f.append(f"crop={w}:{h}")
    f.append("format=yuv420p")
    return ",".join(f), (w, h)


def build_variant(src: Path, round_no: int, out: Path):
    """Returns a dict describing what was produced."""
    info = probe(src)
    out.parent.mkdir(parents=True, exist_ok=True)
    trim = ROUND_TRIM[round_no]
    if round_no == 1 and not needs_upscale(info):
        shutil.copyfile(src, out)          # round 1: the original file, untouched
        return {"source": info, "upscaled": False, "trim": 0.0, "zoom": 1.0, "reencoded": False,
                "output": probe(out)}
    vf, _ = _filters(info, round_no)
    cmd = [config.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    if trim:
        cmd += ["-ss", f"{trim:.3f}"]       # output-side seek: frame-accurate trim of video+audio
    cmd += ["-map", "0:v:0", "-vf", vf, "-c:v", "libx264", "-preset", config.X264_PRESET,
            "-crf", config.X264_CRF, "-profile:v", "high", "-level", "4.2",
            "-g", "60", "-movflags", "+faststart"]
    if has_audio(src):
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += [str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise VideoError(f"ffmpeg failed: {r.stderr.strip()[:400]}")
    o = probe(out)
    if abs((info["duration"] - trim) - o["duration"]) > 0.6:
        raise VideoError(f"duration check failed: src {info['duration']:.2f}s trim {trim} -> {o['duration']:.2f}s")
    return {"source": info, "upscaled": needs_upscale(info), "trim": trim,
            "zoom": ROUND_ZOOM[round_no], "reencoded": True, "output": o}


def snapshot(path: Path, out_png: Path, at=1.5):
    """A frame for eyeballing burned-in captions after upscaling."""
    subprocess.run([config.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-ss", str(at),
                    "-i", str(path), "-frames:v", "1", str(out_png)], check=True)
    return out_png
