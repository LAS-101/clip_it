"""Ask Claude to choose the best moments in a video to cut into shorts."""

from __future__ import annotations

import json
from pathlib import Path

import anthropic

from clip_it.transcript import Line, clock, load_words, sentence_lines

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM = """\
You select moments from long videos to republish as short vertical clips \
(TikTok, Instagram Reels, YouTube Shorts). The clips are paid per view, so what \
matters is whether a stranger scrolling a feed stops, watches to the end, and \
understands the clip with no knowledge of the rest of the video.

You get the video's transcript as numbered lines with start times. Choose clips \
as a range of whole lines: first_line to last_line, inclusive.

What makes a strong clip:
- The first line is a hook on its own: a bold claim, a surprising fact, a \
warning, the start of a story. A viewer decides in the first two seconds, so a \
clip that opens with setup, a transition ("so the next thing is..."), or a \
reference to something said earlier loses them.
- It is self-contained. Nothing in it depends on context the viewer never saw.
- It ends on a payoff: the punchline, the lesson, the conclusion of the story. \
Stop right after the payoff lands; trailing sentences cost retention.
- One idea per clip.

Skip intros, outros, calls to subscribe, sponsor reads, and anything promoting a \
product or course, since those read as ads in a feed. Skip passages built on a \
specific numeric claim that looks wrong, because a clip spreads the error \
without the surrounding context.

Clips must not overlap each other. Each clip's duration is the end of its last \
line minus the start of its first line, and must fall inside the range the user \
gives. If fewer moments than requested are good enough to post, return fewer: \
a weak clip wastes an upload.

For each clip give a short title (under 60 characters, usable as the post \
caption), the hook line quoted from the transcript, one or two sentences on why \
this moment works, and a score from 1 to 10 for how likely it is to hold a cold \
viewer to the end. Order clips best first."""

SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "first_line": {"type": "integer"},
                    "last_line": {"type": "integer"},
                    "title": {"type": "string"},
                    "hook": {"type": "string"},
                    "reason": {"type": "string"},
                    "score": {"type": "integer"},
                },
                "required": ["first_line", "last_line", "title", "hook", "reason", "score"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clips"],
    "additionalProperties": False,
}


def build_prompt(meta: dict, lines: list[Line], count: int, min_seconds: int, max_seconds: int) -> str:
    transcript = "\n".join(f"[{l.index}] ({l.start:.1f}s) {l.text}" for l in lines)
    return (
        f"Video: {meta.get('title')} (channel: {meta.get('channel')})\n"
        f"Transcript ends at {lines[-1].end:.1f}s.\n\n"
        f"Choose up to {count} clips, each between {min_seconds} and {max_seconds} seconds long.\n\n"
        f"<transcript>\n{transcript}\n</transcript>"
    )


def resolve_clips(raw: dict, lines: list[Line], min_seconds: int, max_seconds: int) -> list[dict]:
    """Map the model's line ranges to times and drop anything unusable."""
    clips = []
    for item in raw.get("clips", []):
        first, last = item["first_line"], item["last_line"]
        if not (0 <= first <= last < len(lines)):
            print(f"  dropped '{item['title']}': line range {first}-{last} is outside the transcript")
            continue
        start, end = lines[first].start, lines[last].end
        duration = round(end - start, 2)
        clip = {
            "start": round(start, 2),
            "end": round(end, 2),
            "duration": duration,
            "title": item["title"],
            "hook": item["hook"],
            "reason": item["reason"],
            "score": item["score"],
            "in_range": min_seconds <= duration <= max_seconds,
        }
        if any(clip["start"] < c["end"] and c["start"] < clip["end"] for c in clips):
            print(f"  dropped '{item['title']}': overlaps a higher-ranked clip")
            continue
        clips.append(clip)
    return clips


def ask_claude(prompt: str, model: str) -> dict:
    try:
        return _request(prompt, model)
    except TypeError as error:
        # The SDK raises a bare TypeError when it finds no credentials at all.
        if "authentication" not in str(error).lower():
            raise
        raise RuntimeError(
            "no Anthropic credentials found; set ANTHROPIC_API_KEY to an Anthropic API key and rerun"
        ) from None


def _request(prompt: str, model: str) -> dict:
    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=model,
        max_tokens=32000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        response = stream.get_final_message()

    if response.stop_reason == "refusal":
        raise RuntimeError("the model declined this transcript, so no clips were chosen")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("the model's answer was cut off before it finished; rerun the command")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise RuntimeError(f"the model returned no answer (stop reason: {response.stop_reason})")
    return json.loads(text)


def pick(folder: Path, count: int, min_seconds: int, max_seconds: int, model: str = DEFAULT_MODEL) -> list[dict]:
    meta_path = folder / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    lines = sentence_lines(load_words(folder))
    if not lines:
        raise RuntimeError(f"{folder / 'words.json'} has no words, so there is nothing to choose from")

    print(f"Asking {model} to choose up to {count} clips from {len(lines)} transcript lines...")
    raw = ask_claude(build_prompt(meta, lines, count, min_seconds, max_seconds), model)
    clips = resolve_clips(raw, lines, min_seconds, max_seconds)

    out = folder / "picks.json"
    out.write_text(json.dumps({"model": model, "clips": clips}, indent=2, ensure_ascii=False))
    for i, clip in enumerate(clips, 1):
        flag = "" if clip["in_range"] else f"  (outside {min_seconds}-{max_seconds}s)"
        print(
            f"\n{i}. {clip['title']}  [score {clip['score']}/10]\n"
            f"   {clock(clip['start'])} -> {clock(clip['end'])}  "
            f"({clip['start']}s to {clip['end']}s, {clip['duration']}s){flag}\n"
            f"   hook: {clip['hook']}\n"
            f"   why:  {clip['reason']}"
        )
    print(f"\nSaved {len(clips)} picks to {out}")
    return clips
