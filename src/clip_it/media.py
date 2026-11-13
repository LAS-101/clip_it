"""Shared helpers: the bundled ffmpeg, media probing, campaign rules."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg

DEFAULT_SIZE = (1080, 1920)


def ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe(path: Path) -> dict:
    """Read duration, resolution and codecs by parsing `ffmpeg -i` (no ffprobe is bundled)."""
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    out = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True
    ).stderr
    info: dict = {"duration": None, "width": None, "height": None, "vcodec": None, "acodec": None}
    if m := re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", out):
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    if m := re.search(r"Stream #.*Video: (\w+).*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]", out):
        info["vcodec"], info["width"], info["height"] = m[1], int(m[2]), int(m[3])
    if m := re.search(r"Stream #.*Audio: (\w+)", out):
        info["acodec"] = m[1]
    if info["width"] is None or info["duration"] is None:
        raise RuntimeError(f"could not read video information from {path}")
    return info


def load_rules(campaign: str | None, root: Path = Path("campaigns")) -> dict | None:
    if not campaign:
        return None
    path = root / campaign / "rules.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run the rules-reader agent for this campaign first")
    return json.loads(path.read_text())


def rules_size(rules: dict | None) -> tuple[int, int]:
    """Output resolution from the rules, else from their aspect ratio, else 1080x1920."""
    if rules:
        if m := re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", str(rules.get("resolution") or "")):
            return int(m[1]), int(m[2])
        if ratio := parse_ratio(rules.get("aspect_ratio")):
            width = DEFAULT_SIZE[0]
            return width, int(round(width / ratio / 2) * 2)
    return DEFAULT_SIZE


def parse_ratio(text) -> float | None:
    if m := re.search(r"(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)", str(text or "")):
        return float(m[1]) / float(m[2])
    return None
