# video-maker

A Claude skill that renders MP4 videos from a JSON storyboard: animated text cards,
images with a Ken Burns zoom, video clips with captions, transitions between scenes
and optional background music.

Under the hood it uses **Pillow + numpy** to draw frames and **ffmpeg** to encode and
join them, so there are no heavy dependencies.

## Features

- Three scene types: `text`, `image`, `clip`
- Text animations: `fade`, `slide_up`, `typewriter`, `none`
- Ken Burns zoom/pan for still images
- Clip trimming, speed change (`speed`), cover/contain fitting
- Captions over images and clips
- Any ffmpeg `xfade` transition between scenes (`fade`, `wipeleft`, `circleopen`, ...)
- Background music from your own file and/or the built-in generator, plus global video fade in/out
- **Procedural sound generator** (no TTS, no samples): 4 music styles (`ambient`, `upbeat`,
  `cinematic`, `chiptune`) and 12 effects (`whoosh`, `impact`, `typing`, `chime`, ...)
- Auto transition sounds and per-scene sound effects; standalone `.wav` export
- Text scenes can use a `background_image` with slow zoom and dimming
- Latin and Cyrillic text out of the box (default font: Inter)
- `--preview` mode: half resolution, 15 fps, fast render for iteration

## Requirements

- Python 3 with `Pillow` and `numpy`
- `ffmpeg` and `ffprobe` in `PATH`
- `fontconfig` (`fc-match`) for font lookup; falls back to DejaVu Sans

## Installation

### In Claude (claude.ai / Claude apps)

1. **Download** `video-maker.skill`.
2. **Upload it** in the part of Claude's settings where you manage skills. The exact
   location depends on your app version and plan; if your organization restricts custom
   skills, an admin may have to allow it.
3. **Turn the skill on** and make sure **Code Execution and File Creation** is enabled,
   because the skill renders videos by running Python and ffmpeg in Claude's sandbox.
4. Start a new chat. You don't need to name the skill; describe the video you want and
   Claude picks it up (you can also say "use the video-maker skill").

### In Claude Code

Copy the skill folder (the unpacked `.skill` is a zip archive) into your skills directory:

```bash
unzip video-maker.skill -d ~/.claude/skills/
# or, from a clone of this repository:
cp -r video-maker ~/.claude/skills/
```

`ffmpeg`, `ffprobe`, Python 3, `Pillow` and `numpy` must be installed on your machine
(`pip install pillow numpy`; `ffmpeg` from your package manager).

### Without Claude (plain command line)

The scripts are standalone, so you can write a storyboard by hand and run them directly;
see [Usage](#usage).

## Creating a video with Claude

Just describe the video in a normal message. The more concrete you are about **format,
length, language, style and sound**, the closer the first result will be.

**Example prompts**

```text
Make a vertical 9:16 video, about 30 seconds, about 5 facts about space.
Dark cosmic background, English captions, cinematic music, whoosh on transitions.
```

```text
Turn these 6 photos into a 40-second slideshow with a slow zoom, a caption under each
photo, an intro title "Summer 2026" and calm ambient music.
```

```text
Here is my clip. Speed it up 2x, add the caption "Timelapse" and an upbeat soundtrack.
```

**What happens next**

1. Claude writes a `storyboard.json` (scenes, text, timings, transitions, sounds).
2. It renders a quick low-res preview, checks a few frames, and fixes layout problems.
3. It renders the final MP4 and sends you the file.

**Iterating:** ask for changes in plain language ("make the title bigger", "use `chiptune`
music", "remove the whoosh on the last transition", "make scene 3 two seconds longer").
Claude edits the storyboard and re-renders.

**Tips**

- Say the **aspect ratio** explicitly: 16:9 (default), 9:16 for Shorts, TikTok and Reels,
  1:1 for squares.
- Keep on-screen text short; roughly one second per three words.
- Upload your own images/clips in the same message. Without assets, text scenes with
  gradients and generated backgrounds still look good.
- For music, either upload a file or ask for a generated style (`ambient`, `upbeat`,
  `cinematic`, `chiptune`). Generated sound is a synthesizer: clean, no vocals.
- Want to keep a good result? Ask Claude for the `storyboard.json` and reuse it next time.

## Troubleshooting

| Problem | Fix |
|---|---|
| Claude doesn't use the skill | Check that the skill is enabled and code execution is on; mention "video-maker" in the prompt. |
| Empty boxes instead of letters | The font lacks those glyphs. Ask for another `font` (the default, Inter, covers Latin and Cyrillic). |
| Render takes very long | Use `--preview` first; 1080x1920 renders at roughly 3x real time. |
| No sound from my clip | Clip audio is dropped by design; add a music file or generated music instead. |
| `ffmpeg: command not found` (local use) | Install ffmpeg and make sure it is in `PATH`. |

## Usage

```bash
# quick preview
python scripts/make_video.py storyboard.json preview.mp4 --preview

# final render
python scripts/make_video.py storyboard.json output.mp4
```

A complete working sample lives in `assets/example_storyboard.json`.

### Minimal storyboard

```json
{
  "width": 1280, "height": 720, "fps": 30,
  "scenes": [
    {"type": "text", "title": "Hello, world!", "subtitle": "Made with video-maker", "duration": 3},
    {"type": "image", "path": "photo.jpg", "caption": "A caption", "duration": 4, "zoom": 1.2},
    {"type": "clip", "path": "clip.mp4", "speed": 2.0, "transition": {"type": "wipeleft", "duration": 0.5}}
  ]
}
```

### Sound generator

```bash
python scripts/make_audio.py list
python scripts/make_audio.py music -s cinematic -d 30 -k D --scale minor --bpm 72 -o music.wav
python scripts/make_audio.py sfx whoosh -o whoosh.wav
```

In a storyboard:

```json
{
  "audio": {"generate": {"style": "cinematic", "key": "D", "scale": "minor"}, "volume": 0.5},
  "transition_sfx": "whoosh",
  "scenes": [{"type": "text", "title": "Hi", "sfx": [{"type": "impact", "at": 0.2}]}]
}
```

Full field reference: see [`SKILL.md`](SKILL.md).

## Project layout

```
video-maker/
├── SKILL.md                         # instructions Claude reads (format reference + workflow)
├── README.md                        # this file
├── scripts/make_video.py            # the video renderer
├── scripts/make_audio.py            # procedural music + sfx synthesizer (numpy)
└── assets/
    ├── example_storyboard.json        # every scene type
    └── example_sound_storyboard.json  # + generated music and sound effects
```

## Limitations

- Audio of input clips is dropped; only the top-level `audio` track is used.
- Fonts must contain the glyphs you need (CJK, Arabic, etc. require a suitable font).
- Generated audio is synthesizer-quality (clean, generic); no vocals or real instruments.
- Rendering is CPU-only and roughly real-time at 720p for text and image scenes.
- Transitions overlap scenes, so total length = sum of durations - sum of transitions.
