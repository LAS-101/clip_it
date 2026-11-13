"""Check rendered clips against the technical defaults and a campaign's rules."""

from __future__ import annotations

import json
from pathlib import Path

from clip_it.media import DEFAULT_SIZE, load_rules, parse_ratio, probe, rules_size

PASS, FAIL, MANUAL = "PASS", "FAIL", "CHECK YOURSELF"
DURATION_TOLERANCE = 0.3  # seconds; encoders round clip length to whole frames


def check_clip(path: Path, rules: dict | None) -> list[tuple[str, str, str]]:
    """Return (status, what, detail) rows for one clip."""
    info = probe(path)
    sidecar_path = path.with_suffix(".json")
    sidecar = json.loads(sidecar_path.read_text()) if sidecar_path.exists() else {}
    rows: list[tuple[str, str, str]] = []

    def row(ok: bool, what: str, detail: str) -> None:
        rows.append((PASS if ok else FAIL, what, detail))

    row(info["vcodec"] == "h264", "video codec", f"{info['vcodec']} (platforms expect h264)")
    row(info["acodec"] == "aac", "audio codec", f"{info['acodec']} (platforms expect aac)")

    width, height = info["width"], info["height"]
    wanted = rules_size(rules)
    stated_resolution = bool(rules and rules.get("resolution"))
    ratio = parse_ratio(rules.get("aspect_ratio")) if rules else None
    if stated_resolution or not ratio:
        source = "campaign rules" if stated_resolution else "default"
        row((width, height) == wanted, "resolution", f"{width}x{height}, expected {wanted[0]}x{wanted[1]} ({source})")
    if ratio:
        row(abs(width / height - ratio) < 0.01, "aspect ratio", f"{width}x{height}, rules say {rules['aspect_ratio']}")

    duration = info["duration"]
    low = rules.get("min_seconds") if rules else None
    high = rules.get("max_seconds") if rules else None
    if low is None and high is None:
        rows.append((MANUAL, "length", f"{duration:.1f}s; no length limit is recorded"))
    else:
        ok = (low is None or duration >= low - DURATION_TOLERANCE) and (
            high is None or duration <= high + DURATION_TOLERANCE
        )
        limits = f"{'no minimum' if low is None else f'min {low}s'}, {'no maximum' if high is None else f'max {high}s'}"
        row(ok, "length", f"{duration:.1f}s ({limits})")

    if not rules:
        return rows

    if rules.get("captions_required"):
        if "captions" in sidecar:
            row(bool(sidecar["captions"]), "captions", "burned in" if sidecar["captions"] else "rendered without captions")
        else:
            rows.append((MANUAL, "captions", "required by the rules; no render record to confirm them"))

    required = [*(rules.get("required_hashtags") or []), *(rules.get("required_mentions") or [])]
    if rules.get("required_caption_text"):
        required.append(str(rules["required_caption_text"]))
    if required:
        text = (sidecar.get("post_caption") or "").lower()
        missing = [item for item in required if item.lower() not in text]
        row(not missing, "post caption", f"missing {', '.join(missing)}" if missing else "has every required tag and text")

    channels = rules.get("source_channels") or []
    if channels and sidecar.get("source_channel"):
        rows.append((MANUAL, "source", f"clip is from '{sidecar['source_channel']}'; allowed: {', '.join(channels)}"))

    for key, label in (("watermark", "watermark"), ("audio_rules", "audio")):
        if rules.get(key):
            rows.append((MANUAL, label, str(rules[key])))
    for key, label in (("banned_content", "banned content"), ("posting_rules", "posting"), ("other_rules", "other rule")):
        for item in rules.get(key) or []:
            rows.append((MANUAL, label, str(item)))
    for item in rules.get("unknown") or []:
        rows.append((MANUAL, "open question", str(item)))
    return rows


def check(target: Path, campaign: str | None, campaigns_root: Path = Path("campaigns")) -> bool:
    """Check one clip or every clip in a folder. Returns True when nothing failed."""
    if target.is_dir():
        clips = sorted(target.rglob("*.mp4"))
        if not clips:
            raise FileNotFoundError(f"no .mp4 clips found under {target}")
    elif target.exists():
        clips = [target]
    else:
        raise FileNotFoundError(f"{target} not found")

    all_ok = True
    for clip in clips:
        clip_campaign = campaign
        sidecar_path = clip.with_suffix(".json")
        if clip_campaign is None and sidecar_path.exists():
            clip_campaign = json.loads(sidecar_path.read_text()).get("campaign")
        rules = load_rules(clip_campaign, campaigns_root)
        rows = check_clip(clip, rules)
        failed = sum(1 for status, _, _ in rows if status == FAIL)
        manual = sum(1 for status, _, _ in rows if status == MANUAL)
        all_ok = all_ok and not failed
        against = f"campaign '{clip_campaign}'" if rules else f"defaults only ({DEFAULT_SIZE[0]}x{DEFAULT_SIZE[1]}, no campaign)"
        print(f"\n{clip}\n  checked against {against}")
        for status, what, detail in rows:
            print(f"  {status:<14} {what}: {detail}")
        verdict = f"FAILED {failed} check(s)" if failed else "passed every automatic check"
        print(f"  => {verdict}" + (f"; {manual} item(s) to check yourself" if manual else ""))
    return all_ok
