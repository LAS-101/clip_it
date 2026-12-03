# clip_it

Turns long YouTube videos into captioned vertical shorts for paid clipping
campaigns (TikTok, Instagram Reels, YouTube Shorts). Clips earn per view, so the
goal is clips that follow the campaign's rules and hold a cold viewer to the end.

## Pipeline

Run the steps in this order. Two steps need judgment and are agents; the rest
are commands that give the same result every run, so run them directly.

| Step | What | How | Output |
|---|---|---|---|
| 1 | Download video and word-timed captions | `uv run clip-it download <url>` or `--channel @handle --nth N` | `videos/<id>/video.mp4`, `words.json`, `meta.json` |
| 2 | Read the campaign's rules | `rules-reader` agent | `campaigns/<name>/rules.json` |
| 3 | Choose the clips | `clip-chooser` agent | `videos/<id>/picks.json` |
| 4 | Render each pick | `uv run clip-it render <id> --pick N --campaign <name>` | `clips/<id>/NN_title.mp4` and a `.json` record beside it |
| 5 | Check each clip against the rules | `uv run clip-it check clips/<id>` | PASS, FAIL or CHECK YOURSELF per rule |

Show the user the picks from step 3 before rendering. They decide which ones
get rendered.

## Starting a campaign

This project serves many campaigns. A session usually starts with the user
giving a campaign link. Do this before anything else:

1. Fetch the link and read what is public: campaign name, payout, platforms,
   source channels, budget, status.
2. Campaign pages usually hide the detailed rules behind a login ("Join to
   unlock"). When they do, say what was visible and what was not, and ask the
   user for screenshots of the rules (or the pasted text). The user has agreed
   to provide these on request. Do not start choosing or rendering clips for a
   campaign whose rules have not been seen.
3. Save what the user provides in `campaigns/<name>/` (screenshots as they are,
   pasted text as `rules.md`), then run the `rules-reader` agent to produce
   `campaigns/<name>/rules.json`.
4. Report the rules that constrain clips and the open questions, then continue
   with the pipeline.

Use a short lowercase name for the campaign folder, e.g. `creator-50k`. `campaigns/_template/` holds blank `rules.md` and `rules.json` to start from.

## Campaign rules

Never guess a rule that is not in the material the user provided: a clip that
breaks a rule earns nothing, so an unknown rule is recorded as unknown and
raised with the user.

`rules.json` is read by both the clip chooser (length limits, banned content)
and the render step (format, captions, watermark, hashtags).

## Commands

- `uv run clip-it download <url>`: `--channel @handle --nth 2` takes the second
  latest upload. Reruns skip files that already exist; `--force` re-downloads.
- `uv run clip-it transcript <id>`: timestamped text, one line per 10 seconds.
  `--sentences` prints numbered sentences with start and end times, which is
  what the clip chooser works from. `--start` and `--end` limit the range.
- `uv run clip-it pick <id>`: chooses clips through the Anthropic API. Needs
  `ANTHROPIC_API_KEY`. Inside a Claude Code session use the `clip-chooser`
  agent instead; it does the same job with no key.

- `uv run clip-it render <id>`: `--pick N` (repeatable) or `--all` renders
  from `picks.json`; `--start S --end E --title "..."` renders a manual range.
  `--cut A-B` removes a stretch (source seconds, repeatable). `--wide A-B`
  shows the whole frame over a blurred background for a stretch (source
  seconds, repeatable); use it where the vertical crop would chop on-screen
  text or a wide shot. `--center` is
  where the subject sits horizontally, 0 to 1, default 0.5; look at a frame of
  the source before choosing it. `--campaign` applies that campaign's format
  and builds the post caption with its required hashtags and mentions.
- `uv run clip-it check <clip or folder>`: checks codec, resolution, length,
  captions and post caption against the campaign the clip was rendered for
  (`--campaign` overrides). Exits 1 if any check fails. Rules a program cannot
  verify (watermark, banned content, audio) are listed as CHECK YOURSELF; pass
  those on to the user, do not report them as passed.

## Conventions

- Python project managed with `uv`. Run everything with `uv run`; add
  dependencies with `uv add`.
- ffmpeg comes from the `imageio-ffmpeg` package
  (`imageio_ffmpeg.get_ffmpeg_exe()`). The system ffmpeg has no H.264 encoder,
  so do not call it for rendering.
- Shorts are 1080x1920, H.264 video, AAC audio, unless `rules.json` says
  otherwise.
- `videos/` and `clips/` are not committed. `campaigns/` is.
- Code lives in `src/clip_it/`, one module per pipeline step, wired into the
  CLI in `src/clip_it/__init__.py`.
