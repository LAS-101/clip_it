# clip_it

Turns long YouTube videos into captioned vertical shorts (1080x1920) for
TikTok, Instagram Reels and YouTube Shorts, following the rules of a paid
clipping campaign.

## Setup

You need [uv](https://docs.astral.sh/uv/). Everything else (Python packages,
ffmpeg) is installed by uv on the first run.

```bash
uv sync
```

Run every command with `uv run clip-it ...`.

## Folders

| Folder | What goes there | Committed to git |
|---|---|---|
| `videos/<id>/` | Source videos: `video.mp4`, `words.json` (word-timed captions), `meta.json`, and `picks.json` once clips are chosen | no |
| `campaigns/<name>/` | One folder per campaign: its rules as `rules.md` and `rules.json`, plus any screenshots of the rules | yes |
| `campaigns/_template/` | Blank `rules.md` and `rules.json` to copy for a new campaign | yes |
| `clips/<id>/` | Rendered shorts: `NN_title.mp4` and a `.json` record beside each one | no |

## 1. Add a video

### From YouTube (recommended)

```bash
uv run clip-it download https://www.youtube.com/watch?v=VIDEO_ID
uv run clip-it download --channel @handle --nth 2   # second latest upload of a channel
```

This creates `videos/<id>/` with the video, its captions and its metadata.
Running it again skips files that already exist; add `--force` to download
again.

### Your own video file

Make a folder in `videos/` and put the files in it:

```
videos/my-video/
├── video.mp4     the video
├── words.json    word-timed captions (required for captions and choosing clips)
└── meta.json     optional: {"id": "my-video", "title": "...", "channel": "..."}
```

`words.json` is a list of `[start_seconds, "word"]` pairs:

```json
[[0.0, "So"], [0.24, "today"], [0.51, "we're"], [0.7, "talking"]]
```

clip_it does not transcribe audio itself, so a local video needs a
`words.json` made by another tool. Without one you can still render a clip by
time range with `--no-captions`. Use the folder name (`my-video`) wherever the
commands below say `<id>`.

## 2. Set up a campaign's rules

1. Copy the template to a new folder with a short lowercase name:

   ```bash
   cp -r campaigns/_template campaigns/creator-50k
   ```

2. Fill in `campaigns/creator-50k/rules.md` with the campaign's rules, in the
   campaign page's own words. You can also save screenshots of the rules in
   the same folder.

3. Fill in `campaigns/creator-50k/rules.json`. In Claude Code, ask for the
   `rules-reader` agent and it writes this file from `rules.md` and the
   screenshots. To write it by hand, replace each `<...>` placeholder and
   keep `null` (or `[]`) for anything the rules do not state. Never guess a
   rule: a clip that breaks one earns nothing.

The fields that change the output:

| Field | Used by | Effect |
|---|---|---|
| `min_seconds`, `max_seconds` | clip chooser | Clip length limits (20 to 60 s if not set) |
| `banned_content` | clip chooser | Moments that must not be clipped |
| `aspect_ratio`, `resolution` | render | Output size (1080x1920 if not set) |
| `captions_required`, `watermark` | render, check | Burned-in captions, watermark rules |
| `required_hashtags`, `required_mentions`, `required_caption_text` | render, check | Added to the post caption |
| `unknown` | you | Open questions to ask the campaign about |

A campaign is optional. Without one, clips use the defaults above.

## 3. Choose the clips

Read the transcript:

```bash
uv run clip-it transcript <id>               # one line per 10 seconds
uv run clip-it transcript <id> --sentences   # numbered sentences with times
```

Then let Claude choose the best moments. This writes `videos/<id>/picks.json`:

- In Claude Code: ask for the `clip-chooser` agent, giving the video id, the
  campaign name and how many clips you want. No API key needed.
- From the terminal: `uv run clip-it pick <id> --count 3` (needs
  `ANTHROPIC_API_KEY`).

Read the picks and decide which ones to render.

## 4. Render

```bash
uv run clip-it render <id> --pick 1 --pick 3 --campaign creator-50k
uv run clip-it render <id> --all --campaign creator-50k
uv run clip-it render <id> --start 120 --end 165 --title "My clip"   # manual range
```

Options:

- `--center 0.3`: where the speaker sits horizontally (0 = left, 1 = right,
  default 0.5). Look at a frame of the video before choosing.
- `--cut 130-134`: remove a stretch, in seconds of the source video
  (repeatable).
- `--wide 140-150`: show the whole frame over a blurred background for a
  stretch, for on-screen text or wide shots (repeatable).
- `--no-captions`: no burned-in captions.

Clips are saved in `clips/<id>/`.

## 5. Check

```bash
uv run clip-it check clips/<id>
```

Each rule gets PASS, FAIL or CHECK YOURSELF. The command checks the codec,
resolution, length, captions and post caption. Rules a program cannot verify
(watermark, banned content, audio) are listed as CHECK YOURSELF: check those
by watching the clip before you post it.

## Using it with Claude Code

Open the project in Claude Code and give it a campaign link or a YouTube link.
[CLAUDE.md](CLAUDE.md) tells it to run the steps above in order, ask you for
the campaign's rules when they are behind a login, and show you the picks
before rendering anything.
