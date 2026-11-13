"""Turn words.json into timestamped transcript lines."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

SENTENCE_END = (".", "?", "!")
TRAILING_PAUSE = 0.8  # max seconds kept after a line's last word


@dataclass
class Line:
    index: int
    start: float
    end: float
    text: str


def load_words(folder: Path) -> list[tuple[float, str]]:
    path = folder / "words.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run `clip-it download` for this video first")
    return [(float(t), w) for t, w in json.loads(path.read_text())]


def clock(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}:{secs:02d}"


def _build(groups: list[list[tuple[float, str]]], words: list[tuple[float, str]]) -> list[Line]:
    lines = []
    for i, group in enumerate(groups):
        next_start = groups[i + 1][0][0] if i + 1 < len(groups) else group[-1][0] + TRAILING_PAUSE
        end = min(next_start, group[-1][0] + TRAILING_PAUSE)
        lines.append(Line(i, group[0][0], round(end, 3), " ".join(w for _, w in group)))
    return lines


def sentence_lines(words: list[tuple[float, str]], max_seconds: float = 12.0) -> list[Line]:
    """Split into sentences. Falls back to time chunks when captions lack punctuation."""
    if not words:
        return []
    punctuated = sum(1 for _, w in words if w.endswith(SENTENCE_END))
    use_punctuation = punctuated * 40 >= len(words)
    groups: list[list[tuple[float, str]]] = []
    current: list[tuple[float, str]] = []
    for t, w in words:
        current.append((t, w))
        too_long = t - current[0][0] >= max_seconds
        if (use_punctuation and w.endswith(SENTENCE_END)) or too_long:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return _build(groups, words)


def timed_lines(words: list[tuple[float, str]], every: float = 10.0) -> list[Line]:
    """Split into fixed-length chunks of roughly `every` seconds."""
    groups: list[list[tuple[float, str]]] = []
    current: list[tuple[float, str]] = []
    for t, w in words:
        if current and t - current[0][0] >= every:
            groups.append(current)
            current = []
        current.append((t, w))
    if current:
        groups.append(current)
    return _build(groups, words)


def print_transcript(
    folder: Path, every: float, start: float | None, end: float | None, sentences: bool = False
) -> None:
    words = load_words(folder)
    for line in sentence_lines(words) if sentences else timed_lines(words, every):
        if start is not None and line.end < start:
            continue
        if end is not None and line.start > end:
            break
        if sentences:
            print(f"[{line.index}] ({line.start:.2f}s-{line.end:.2f}s) {line.text}")
        else:
            print(f"[{line.start:7.1f}s {clock(line.start):>6}] {line.text}")
