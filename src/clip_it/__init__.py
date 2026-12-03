"""clip_it: turn long YouTube videos into captioned vertical shorts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _video_folder(args: argparse.Namespace) -> Path:
    """Accept a video id (looked up under --out) or a path to a video folder."""
    direct = Path(args.video)
    return direct if direct.is_dir() else Path(args.out) / args.video


def _cmd_download(args: argparse.Namespace) -> int:
    from clip_it.download import download, resolve_channel_video

    if bool(args.url) == bool(args.channel):
        print("error: give either a video URL or --channel, not both", file=sys.stderr)
        return 2
    url = args.url or resolve_channel_video(args.channel, args.nth)
    download(url, root=Path(args.out), lang=args.lang, force=args.force)
    return 0


def _cmd_transcript(args: argparse.Namespace) -> int:
    from clip_it.transcript import print_transcript

    try:
        print_transcript(_video_folder(args), args.every, args.start, args.end, args.sentences)
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _cmd_pick(args: argparse.Namespace) -> int:
    import anthropic

    from clip_it.pick import pick

    if args.min >= args.max:
        print("error: --min must be smaller than --max", file=sys.stderr)
        return 2
    try:
        pick(_video_folder(args), args.count, args.min, args.max, args.model)
    except (FileNotFoundError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except anthropic.AuthenticationError:
        print("error: the Anthropic API rejected the credentials; check ANTHROPIC_API_KEY", file=sys.stderr)
        return 1
    except anthropic.RateLimitError:
        print("error: rate limited by the Anthropic API; wait a minute and rerun", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as error:
        print(f"error: Anthropic API returned {error.status_code}: {error.message}", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("error: could not reach the Anthropic API; check the network connection", file=sys.stderr)
        return 1
    except anthropic.AnthropicError as error:
        print(f"error: {error}\nSet ANTHROPIC_API_KEY to an Anthropic API key and rerun.", file=sys.stderr)
        return 1
    return 0


def _parse_cut(text: str) -> tuple[float, float]:
    try:
        a, b = text.split("-")
        return float(a), float(b)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not START-END in seconds, e.g. 562.1-569.0") from None


def _cmd_render(args: argparse.Namespace) -> int:
    from clip_it.render import load_picks, render, slugify

    folder = _video_folder(args)
    manual = args.start is not None or args.end is not None
    if manual and (args.start is None or args.end is None):
        print("error: --start and --end must be given together", file=sys.stderr)
        return 2
    if manual and (args.pick or args.all):
        print("error: use either --start/--end or --pick/--all, not both", file=sys.stderr)
        return 2
    if not manual and not args.pick and not args.all:
        print("error: say what to render: --pick N, --all, or --start S --end E", file=sys.stderr)
        return 2
    out_dir = Path(args.clips) / folder.name
    common = dict(center=args.center, captions=not args.no_captions, campaign=args.campaign,
                  campaigns_root=Path(args.campaigns), cuts=args.cut, wide=args.wide)
    try:
        if manual:
            title = args.title or ""
            name = slugify(title) if title else f"{args.start:.0f}s_{args.end:.0f}s"
            render(folder, args.start, args.end, out_dir / f"{name}.mp4", title=title, **common)
            return 0
        picks = load_picks(folder)
        numbers = list(range(1, len(picks) + 1)) if args.all else args.pick
        for n in numbers:
            if not 1 <= n <= len(picks):
                print(f"error: pick {n} does not exist; picks.json has {len(picks)}", file=sys.stderr)
                return 1
            pick = picks[n - 1]
            out = out_dir / f"{n:02d}_{slugify(pick.get('title', ''))}.mp4"
            render(folder, pick["start"], pick["end"], out, title=pick.get("title", ""), **common)
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    from clip_it.check import check

    try:
        ok = check(Path(args.target), args.campaign, Path(args.campaigns))
    except (FileNotFoundError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="clip-it", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    dl = sub.add_parser("download", help="download a video and its word-timed captions")
    dl.add_argument("url", nargs="?", help="video URL")
    dl.add_argument("--channel", help="channel handle or URL, e.g. @handle")
    dl.add_argument("--nth", type=int, default=1, help="with --channel: 1 = latest, 2 = second latest (default 1)")
    dl.add_argument("--out", default="videos", help="output root folder (default: videos)")
    dl.add_argument("--lang", default="en", help="caption language (default: en)")
    dl.add_argument("--force", action="store_true", help="re-download even if files exist")
    dl.set_defaults(func=_cmd_download)

    tr = sub.add_parser("transcript", help="print the timestamped transcript of a downloaded video")
    tr.add_argument("video", help="video id, or path to its folder")
    tr.add_argument("--every", type=float, default=10.0, help="seconds per line (default 10)")
    tr.add_argument("--sentences", action="store_true", help="one numbered sentence per line with start and end times")
    tr.add_argument("--start", type=float, help="only show from this second")
    tr.add_argument("--end", type=float, help="only show up to this second")
    tr.add_argument("--out", default="videos", help="root folder of downloaded videos (default: videos)")
    tr.set_defaults(func=_cmd_transcript)

    pk = sub.add_parser("pick", help="have Claude choose the best moments to clip")
    pk.add_argument("video", help="video id, or path to its folder")
    pk.add_argument("--count", type=int, default=3, help="how many clips to choose (default 3)")
    pk.add_argument("--min", type=int, default=20, help="shortest clip in seconds (default 20)")
    pk.add_argument("--max", type=int, default=60, help="longest clip in seconds (default 60)")
    pk.add_argument("--model", default="claude-opus-5-5", help="Claude model id (default claude-opus-5-5)")
    pk.add_argument("--out", default="videos", help="root folder of downloaded videos (default: videos)")
    pk.set_defaults(func=_cmd_pick)

    rd = sub.add_parser("render", help="render picks (or a manual time range) as captioned vertical shorts")
    rd.add_argument("video", help="video id, or path to its folder")
    rd.add_argument("--pick", type=int, action="append", help="number of a pick in picks.json (repeatable)")
    rd.add_argument("--all", action="store_true", help="render every pick in picks.json")
    rd.add_argument("--start", type=float, help="manual clip: start second")
    rd.add_argument("--end", type=float, help="manual clip: end second")
    rd.add_argument("--title", help="manual clip: title, used for the file name and post caption")
    rd.add_argument("--cut", type=_parse_cut, action="append", default=[], metavar="START-END",
                    help="remove this stretch from the clip, in source seconds (repeatable)")
    rd.add_argument("--wide", type=_parse_cut, action="append", default=[], metavar="START-END",
                    help="show the whole frame over a blurred background for this stretch, in source seconds "
                         "(repeatable); for on-screen text or wide shots the vertical crop would chop")
    rd.add_argument("--center", type=float, default=0.5,
                    help="horizontal position of the subject, 0 = left edge, 1 = right edge (default 0.5)")
    rd.add_argument("--no-captions", action="store_true", help="render without burned-in captions")
    rd.add_argument("--campaign", help="campaign whose rules.json sets the format and post caption")
    rd.add_argument("--campaigns", default="campaigns", help="root folder of campaigns (default: campaigns)")
    rd.add_argument("--clips", default="clips", help="output root folder (default: clips)")
    rd.add_argument("--out", default="videos", help="root folder of downloaded videos (default: videos)")
    rd.set_defaults(func=_cmd_render)

    ck = sub.add_parser("check", help="check rendered clips against a campaign's rules")
    ck.add_argument("target", help="a clip .mp4, or a folder of clips")
    ck.add_argument("--campaign", help="campaign to check against (default: the one the clip was rendered for)")
    ck.add_argument("--campaigns", default="campaigns", help="root folder of campaigns (default: campaigns)")
    ck.set_defaults(func=_cmd_check)

    args = parser.parse_args()
    sys.exit(args.func(args))
