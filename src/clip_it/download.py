"""Download a YouTube video and its word-timed captions into videos/<id>/."""

from __future__ import annotations

import json
import time
from pathlib import Path

import imageio_ffmpeg
import yt_dlp

VIDEO_FORMAT = "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b"
CAPTION_RETRY_DELAYS = (0, 5, 15, 30)  # seconds before each attempt


def _ydl(**opts) -> yt_dlp.YoutubeDL:
    base = {"quiet": True, "no_warnings": True}
    return yt_dlp.YoutubeDL({**base, **opts})


def resolve_channel_video(channel: str, nth: int) -> str:
    """Return the watch URL of the nth latest upload (1 = latest) on a channel."""
    if nth < 1:
        raise ValueError("nth must be 1 or greater")
    handle = channel if channel.startswith(("http://", "https://")) else (
        f"https://www.youtube.com/{channel if channel.startswith('@') else '@' + channel}"
    )
    url = handle.rstrip("/") + "/videos"
    with _ydl(extract_flat=True, playlistend=nth) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = [e for e in (info.get("entries") or []) if e]
    if len(entries) < nth:
        raise RuntimeError(f"{url} lists only {len(entries)} videos, cannot take number {nth}")
    return f"https://www.youtube.com/watch?v={entries[nth - 1]['id']}"


def _pick_caption_track(info: dict, lang: str) -> tuple[str, str] | None:
    """Return (source, json3_url). Manual subtitles win over auto-captions."""
    candidates = (
        ("manual", info.get("subtitles") or {}, (lang,)),
        ("auto", info.get("automatic_captions") or {}, (f"{lang}-orig", lang)),
    )
    for source, tracks, keys in candidates:
        for key in keys:
            for fmt in tracks.get(key) or []:
                if fmt.get("ext") == "json3" and fmt.get("url"):
                    return source, fmt["url"]
    return None


def _fetch_with_retry(ydl: yt_dlp.YoutubeDL, url: str) -> bytes:
    last_error: Exception | None = None
    for delay in CAPTION_RETRY_DELAYS:
        if delay:
            print(f"  captions request failed ({last_error}); retrying in {delay}s")
            time.sleep(delay)
        try:
            return ydl.urlopen(url).read()
        except Exception as error:  # yt-dlp raises several network error types
            last_error = error
    raise RuntimeError(f"captions request failed after {len(CAPTION_RETRY_DELAYS)} attempts: {last_error}")


def json3_to_words(raw: dict) -> list[list]:
    """Flatten YouTube json3 captions into [[start_seconds, word], ...]."""
    words = []
    for event in raw.get("events", []):
        start_ms = event.get("tStartMs", 0)
        for seg in event.get("segs") or []:
            text = seg.get("utf8", "").strip()
            if text:
                words.append([round((start_ms + seg.get("tOffsetMs", 0)) / 1000, 3), text])
    return words


def download(url: str, root: Path = Path("videos"), lang: str = "en", force: bool = False) -> Path:
    """Download video + captions for one URL. Returns the video's folder."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    with _ydl() as ydl:
        info = ydl.extract_info(url, download=False)
    folder = root / info["id"]
    folder.mkdir(parents=True, exist_ok=True)

    meta = {
        "id": info["id"],
        "title": info.get("title"),
        "channel": info.get("channel"),
        "duration": info.get("duration"),
        "upload_date": info.get("upload_date"),
        "url": info.get("webpage_url") or url,
    }
    (folder / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(f"{meta['title']}  ({meta['channel']}, {meta['duration']}s)")

    video_path = folder / "video.mp4"
    if video_path.exists() and not force:
        print(f"  video: already downloaded, skipping ({video_path})")
    else:
        opts = {
            "format": VIDEO_FORMAT,
            "merge_output_format": "mp4",
            "outtmpl": str(folder / "video.%(ext)s"),
            "ffmpeg_location": ffmpeg,
            "overwrites": True,
        }
        with _ydl(**opts) as ydl:
            ydl.download([url])
        print(f"  video: {video_path}")

    words_path = folder / "words.json"
    if words_path.exists() and not force:
        print(f"  captions: already downloaded, skipping ({words_path})")
        return folder

    track = _pick_caption_track(info, lang)
    if track is None:
        print(f"  captions: none available in '{lang}' (video saved without them)")
        return folder
    source, caption_url = track
    try:
        with _ydl() as ydl:
            raw = json.loads(_fetch_with_retry(ydl, caption_url))
    except RuntimeError as error:
        print(f"  captions: {error} (video saved; rerun later to fetch captions)")
        return folder

    (folder / "captions.json3").write_text(json.dumps(raw, ensure_ascii=False))
    words = json3_to_words(raw)
    words_path.write_text(json.dumps(words, ensure_ascii=False))
    print(f"  captions: {len(words)} words from {source} track ({words_path})")
    return folder
