"""Render a clip: cut, crop to vertical, burn in captions, normalise audio."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from clip_it.media import ffmpeg_exe, load_rules, probe, rules_size
from clip_it.transcript import load_words

CAPTION_FONT = "Montserrat Black"
WORDS_PER_GROUP = 3
CHARS_PER_GROUP = 15
MAX_WORD_SECONDS = 0.9
HIGHLIGHT = "&H00FFFF&"  # yellow, in ASS blue-green-red order
WHITE = "&HFFFFFF&"
TARGET_LUFS = -14.0  # loudness the platforms normalise to
PEAK_LIMIT_DB = -1.5
MAX_GAIN_DB = 20.0


def keep_segments(start: float, end: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The parts of [start, end] left after removing each cut."""
    if end <= start:
        raise ValueError(f"end ({end}) must be after start ({start})")
    segments = [(start, end)]
    for cut_a, cut_b in sorted(cuts):
        if cut_b <= cut_a:
            raise ValueError(f"cut {cut_a}-{cut_b} ends before it starts")
        next_segments = []
        for a, b in segments:
            if cut_b <= a or cut_a >= b:
                next_segments.append((a, b))
                continue
            if cut_a > a:
                next_segments.append((a, cut_a))
            if cut_b < b:
                next_segments.append((cut_b, b))
        segments = next_segments
    if not segments:
        raise ValueError("the cuts remove the whole clip")
    return segments


def _ass_time(t: float) -> str:
    hours, rest = divmod(t, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{seconds:05.2f}"


def caption_text(raw: str) -> str:
    """A caption word as it is shown: speaker markers and sound notes removed, bleeps masked."""
    text = raw.replace(">>", " ")  # YouTube marks a change of speaker with >>
    text = re.sub(r"\[\s*_+\s*\]", "F***", text)  # and writes bleeped words as [ __ ]
    text = re.sub(r"\[[^\]]*\]", " ", text)  # [music], [laughter] and other sound notes
    return " ".join(text.split())


def build_captions(words: list[tuple[float, str]], segments: list[tuple[float, float]], size: tuple[int, int]) -> str:
    """ASS subtitles: three-word groups, the spoken word highlighted, on the output timeline."""
    width, height = size
    events = []
    offset = 0.0
    spoken = [(t, text) for t, w in words if (text := caption_text(w))]
    for a, b in segments:
        inside = [(t, w) for t, w in spoken if a - 0.05 <= t < b - 0.05]
        timed = []
        for i, (t, w) in enumerate(inside):
            following = inside[i + 1][0] if i + 1 < len(inside) else b
            timed.append((max(t, a) - a + offset, min(following, t + MAX_WORD_SECONDS, b) - a + offset, w))
        offset += b - a

        groups, group = [], []
        for word_start, word_end, text in timed:
            ends_phrase = text[-1:] in ".,?!"
            group.append((word_start, word_end, text.rstrip(".,!").upper()))
            if ends_phrase or len(group) == WORDS_PER_GROUP or sum(len(g[2]) for g in group) >= CHARS_PER_GROUP:
                groups.append(group)
                group = []
        if group:
            groups.append(group)

        for group in groups:
            for i, (word_start, word_end, _) in enumerate(group):
                shown_until = group[i + 1][0] if i + 1 < len(group) else word_end
                line = " ".join(
                    f"{{\\c{HIGHLIGHT}}}{text}{{\\c{WHITE}}}" if j == i else text
                    for j, (_, _, text) in enumerate(group)
                )
                events.append(f"Dialogue: 0,{_ass_time(word_start)},{_ass_time(shown_until)},C,,0,0,0,,{line}")

    font_size = round(width * 84 / 1080)
    outline = max(2, round(width * 7 / 1080))
    margin_v = round(height * 560 / 1920)
    return (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: C,{CAPTION_FONT},{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
        f"0,0,0,0,100,100,0,0,1,{outline},3,2,60,60,{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events)
        + "\n"
    )


def _font_dir(family: str) -> str | None:
    """Folder holding the caption font, found through fontconfig when it is installed."""
    try:
        out = subprocess.run(["fc-list", f":family={family.split()[0]}", "file"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return None
    files = [line.split(":")[0].strip() for line in out.splitlines() if line.strip()]
    return str(Path(files[0]).parent) if files else None


def _crop(source: dict, size: tuple[int, int], center: float) -> str:
    sw, sh = source["width"], source["height"]
    ratio = size[0] / size[1]
    if sw / sh > ratio:  # source is wider than the target: trim the sides
        cw, ch = int(sh * ratio / 2) * 2, sh
        x = min(max(int(center * sw - cw / 2), 0), sw - cw)
        return f"crop={cw}:{ch}:{x}:0"
    cw, ch = sw, int(sw / ratio / 2) * 2
    return f"crop={cw}:{ch}:0:{(sh - ch) // 2}"


def output_ranges(ranges: list[tuple[float, float]], segments: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Source-time ranges as times in the rendered clip, which has the cuts removed."""
    out = []
    offset = 0.0
    for a, b in segments:
        for range_a, range_b in ranges:
            lo, hi = max(a, range_a), min(b, range_b)
            if hi > lo:
                out.append((lo - a + offset, hi - a + offset))
        offset += b - a
    return sorted(out)


def _framing(source: dict, size: tuple[int, int], center: float, wide: list[tuple[float, float]]) -> list[str]:
    """Filter graph steps from [v] to [framed]: the vertical crop, with the whole frame shown during `wide`."""
    crop = f"{_crop(source, size, center)},scale={size[0]}:{size[1]}:flags=lanczos"
    if not wide:
        return [f"[v]{crop}[framed]"]
    width, height = size
    shown = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in wide)
    return [
        "[v]split=3[v_crop][v_back][v_whole]",
        f"[v_crop]{crop}[cropped]",
        # the whole frame at full width, over a blurred copy of itself that fills the rest
        f"[v_back]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
        "gblur=sigma=40,eq=brightness=-0.12[back]",
        f"[v_whole]scale={width}:-2:flags=lanczos[whole]",
        "[back][whole]overlay=(W-w)/2:(H-h)/2[fitted]",
        f"[cropped][fitted]overlay=enable='{shown}'[framed]",
    ]


def _loudness_gain(inputs: list[str], audio_graph: list[str]) -> float:
    """Decibels to add so the cut audio plays at TARGET_LUFS, measured in a pass that writes nothing.

    The gain is one fixed number for the whole clip. A normaliser that adapts as it goes (ffmpeg's
    one-pass loudnorm) turns the volume up and down during the first seconds and in every pause,
    which lifts the room sound between words and is heard as an echo.
    """
    command = [
        ffmpeg_exe(), "-hide_banner", "-nostats", "-v", "info", *inputs,
        "-filter_complex", ";".join([*audio_graph, "[a]loudnorm=print_format=json[measured]"]),
        "-map", "[measured]", "-f", "null", "-",
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, text=True)
    found = re.search(r'"input_i"\s*:\s*"(-?\d+(?:\.\d+)?)"', result.stderr)
    if result.returncode != 0 or not found:  # silent audio reports "-inf"
        return 0.0
    return max(min(TARGET_LUFS - float(found[1]), MAX_GAIN_DB), -MAX_GAIN_DB)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:50] or "clip"


def post_caption(title: str, rules: dict | None) -> str:
    parts = [title]
    if rules:
        if rules.get("required_caption_text"):
            parts.append(str(rules["required_caption_text"]))
        tags = [*(rules.get("required_mentions") or []), *(rules.get("required_hashtags") or [])]
        if tags:
            parts.append(" ".join(tags))
    return "\n".join(p for p in parts if p)


def render(
    folder: Path,
    start: float,
    end: float,
    out_path: Path,
    title: str = "",
    cuts: list[tuple[float, float]] | None = None,
    center: float = 0.5,
    captions: bool = True,
    campaign: str | None = None,
    campaigns_root: Path = Path("campaigns"),
    wide: list[tuple[float, float]] | None = None,
) -> Path:
    video = folder / "video.mp4"
    source = probe(video)
    rules = load_rules(campaign, campaigns_root)
    size = rules_size(rules)
    segments = keep_segments(start, end, cuts or [])
    if segments[-1][1] > source["duration"] + 0.5:
        raise ValueError(f"end ({end}s) is past the end of the video ({source['duration']:.1f}s)")
    duration = sum(b - a for a, b in segments)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ass_name = f".{out_path.stem}.ass"
    video_filters = ["null"]
    if captions:
        (out_path.parent / ass_name).write_text(build_captions(load_words(folder), segments, size))
        font_dir = _font_dir(CAPTION_FONT)
        video_filters.append(f"ass={ass_name}" + (f":fontsdir={font_dir}" if font_dir else ""))

    inputs: list[str] = []
    graph: list[str] = []
    audio_graph: list[str] = []
    for i, (a, b) in enumerate(segments):
        length = b - a
        inputs += ["-ss", f"{a:.3f}", "-t", f"{length:.3f}", "-i", str(video.resolve())]
        fade_out = 0.15 if i == len(segments) - 1 else 0.03
        graph.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}]")
        audio_graph.append(
            f"[{i}:a]asetpts=PTS-STARTPTS,afade=t=in:d=0.03,"
            f"afade=t=out:st={max(length - fade_out, 0):.3f}:d={fade_out}[a{i}]"
        )
    count = len(segments)
    graph.append("".join(f"[v{i}]" for i in range(count)) + f"concat=n={count}:v=1:a=0[v]")
    audio_graph.append("".join(f"[a{i}]" for i in range(count)) + f"concat=n={count}:v=0:a=1[a]")
    graph += _framing(source, size, center, output_ranges(wide or [], segments))
    graph.append(f"[framed]{','.join(video_filters)}[vo]")
    gain = _loudness_gain(inputs, audio_graph)
    peak = 10 ** (PEAK_LIMIT_DB / 20)
    graph += audio_graph
    # one fixed gain, then a limiter that only acts on the few peaks the gain pushes over the ceiling
    graph.append(f"[a]volume={gain:.2f}dB,alimiter=limit={peak:.3f}:attack=5:release=50:level=0:latency=1[ao]")

    command = [
        ffmpeg_exe(), "-v", "error", "-y", *inputs,
        "-filter_complex", ";".join(graph), "-map", "[vo]", "-map", "[ao]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        out_path.name,
    ]  # fmt: skip
    try:
        result = subprocess.run(command, cwd=out_path.parent, capture_output=True, text=True)
    finally:
        (out_path.parent / ass_name).unlink(missing_ok=True)
    if result.returncode != 0:
        out_path.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed:\n{result.stderr.strip()[-1500:]}")

    meta_path = folder / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    sidecar = {
        "source_id": meta.get("id") or folder.name,
        "source_url": meta.get("url"),
        "source_channel": meta.get("channel"),
        "start": start,
        "end": end,
        "cuts": [list(c) for c in (cuts or [])],
        "wide": [list(w) for w in (wide or [])],
        "duration": round(duration, 2),
        "size": list(size),
        "captions": captions,
        "campaign": campaign,
        "title": title,
        "post_caption": post_caption(title, rules),
    }
    out_path.with_suffix(".json").write_text(json.dumps(sidecar, indent=2, ensure_ascii=False))
    print(f"  rendered {out_path}  ({duration:.1f}s, {size[0]}x{size[1]})")
    return out_path


def load_picks(folder: Path) -> list[dict]:
    path = folder / "picks.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run the clip-chooser agent (or `clip-it pick`) first")
    return json.loads(path.read_text()).get("clips", [])
