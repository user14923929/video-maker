---
name: video-maker
description: Create videos (.mp4) from text, images and video clips using a JSON storyboard rendered with Python (Pillow) + ffmpeg, with a built-in procedural sound generator (synthesized music and sound effects, no TTS, no samples). Use this skill whenever the user asks to make, generate, render or assemble a video — slideshow, title cards, animated text, intro/outro, photo montage with Ken Burns zoom, captions over clips, speed-up/trim of clips, crossfades/wipes between scenes — or to generate background music, whooshes, clicks, chimes, impacts and other sound effects (even as standalone .wav files), even if they don't say "storyboard" or "ffmpeg". Also use for "turn these photos into a video" or "add text over my video".
compatibility: Requires ffmpeg, ffprobe, Python 3 with Pillow and numpy (all present in the Claude.ai sandbox).
---

# Video Maker

Builds an MP4 from a **storyboard**: an ordered list of scenes (animated text cards,
images with zoom, video clips with captions) joined by transitions, with optional
background music. Everything is rendered by `scripts/make_video.py`.

## Workflow

1. **Clarify briefly** (only what's missing): topic/message, rough length, aspect ratio
   (16:9 default; 9:16 for vertical = `width 720, height 1280`), language, music or not.
   If the user gave enough, don't ask — make reasonable choices and state them.
2. **Gather assets.** User uploads live in `/mnt/user-data/uploads`. If there are no
   images/clips, text-only scenes with gradients already make a good video.
3. **Write `storyboard.json`** (format below) in `/home/claude/`.
4. **Quick preview first:** `python /mnt/skills/user/video-maker/scripts/make_video.py storyboard.json preview.mp4 --preview`
   (half size, 15 fps — several times faster). Extract 2–3 frames to check layout:
   `ffmpeg -y -v error -ss 2 -i preview.mp4 -frames:v 1 frame.png` and `view` them.
5. **Final render** without `--preview` straight into `/mnt/user-data/outputs/<name>.mp4`,
   then `present_files`.

Adjust the script path to wherever this skill is installed.

## Storyboard format

```json
{
  "width": 1280, "height": 720, "fps": 30,
  "font": "Inter",
  "background": ["#12121f", "#1f1b3a"],
  "color": "#ffffff",
  "transition": {"type": "fade", "duration": 0.6},
  "fade_in": 0.5, "fade_out": 1.0,
  "audio": {"file": "music.mp3", "volume": 0.4, "loop": true, "fade_out": 1.5,
            "generate": {"style": "cinematic", "key": "D", "scale": "minor", "bpm": 72}},
  "transition_sfx": {"type": "whoosh", "volume": 0.55},
  "scenes": [ ... ]
}
```

All top-level keys except `scenes` are optional. `background` is a hex colour or a
two-colour list (vertical gradient).

### Scene types

**text** — title/subtitle card
`title`, `subtitle` (or `text`), `duration` (3), `animation` (`fade` | `slide_up` |
`typewriter` | `none`), `background`, `color`, `subcolor`, `scale` (text size multiplier),
`position` (`center` | `top` | `bottom`), `background_image` (path; cover-fitted with a slow zoom),
`dim` (0..1 darkening of that image for legibility, default 0.3), `bg_zoom` (default 1.08).

**image** — still with smooth Ken Burns zoom
`path`, `duration` (4), `zoom` (1.15 end zoom; 1.0 = static), `pan` (`[x, y]`, 0..1 drift),
`caption`.

**clip** — video file
`path`, `start` (s), `duration` (default: whole clip), `speed` (2.0 = twice as fast),
`fit` (`cover` crops to fill | `contain` letterboxes), `caption`.

Any scene may also carry `"sfx": [{"type": "impact", "at": 0.2, "volume": 0.7}]` (see Sound generator).

Any scene may override the transition **into** it: `"transition": {"type": "wipeleft", "duration": 0.5}`.
Useful types: `fade`, `dissolve`, `wipeleft`, `wiperight`, `slideleft`, `slideright`,
`circleopen`, `fadeblack`, `cut` (any other ffmpeg `xfade` name also works).


## Sound generator (synthesized, not TTS)

`scripts/make_audio.py` synthesizes audio from scratch with numpy: no samples, no
speech. It is used automatically by `make_video.py`, and can also run standalone.

**In a storyboard**
- `audio.generate` — background music: `style` (`ambient` | `upbeat` | `cinematic` |
  `chiptune`), `key` (C, C#, D ... B), `scale` (`minor` | `major` | `dorian` | `lydian`),
  `bpm`, `intensity` (0..1.5). `audio.seed` changes the variation; same seed = same music.
  `audio.volume` is the music level (default 0.5), `audio.fade_out` the closing fade.
- Per-scene `sfx`: list of `{"type", "at", "volume", "freq", "duration", "pan"}` where
  `at` is seconds from the start of that scene. A bare string (`"sfx": ["pop"]`) means `at: 0`.
- `transition_sfx`: a sound placed automatically on every transition (e.g. `"whoosh"`).
  Optional `lead` (default 0.15 s) starts it slightly before the cut.
- `sfx_volume` (top level, default 0.7) scales all effects.
- `audio.file` can be combined with `audio.generate`; they are mixed.

**Effects:** `whoosh`, `whoosh_down`, `riser`, `impact`, `chime`, `pop`, `click`, `tick`,
`beep`, `success`, `error`, `typing` (a run of key clicks; set `duration` to match a
`typewriter` scene).

**Which sound where:** `impact` on a title reveal; `whoosh` on transitions; `typing`
on `typewriter` text; `success` / `chime` on the closing card; `riser` right before a big
reveal; `pop`/`click` for small UI-like moments. Don't stack many effects: a few well
placed ones sound better than constant noise.

**Standalone usage**
```bash
python scripts/make_audio.py list
python scripts/make_audio.py music -s ambient -d 30 -k D --scale minor --bpm 66 --seed 3 -o music.wav
python scripts/make_audio.py sfx whoosh -o whoosh.wav
python scripts/make_audio.py spec sound.json -o out.wav
```
`sound.json` = `{"duration": 12, "music": {"style": "upbeat"}, "sfx": [{"type": "pop", "at": 2.0}]}`.
Deliver standalone audio as `.wav` via `present_files`.

**Honest limits:** this is a synthesizer, so results are clean and generic rather than
like a produced track; there is no vocals and no real instruments. You cannot listen to
the result: verify with `ffmpeg -i out.mp4 -af volumedetect -vn -f null -` (levels) and
tell the user what to expect rather than claiming it sounds great.

## Notes and gotchas

- **Fonts/Cyrillic:** the default font Inter supports Latin and Cyrillic. Other
  installed families work via `"font"` (check with `fc-list | grep -i name`). For CJK
  or Arabic pick a font that has those glyphs, otherwise you get empty boxes.
- **Clip audio is dropped.** Only the top-level `audio` track is used. If the user needs
  the original sound of a clip, mux it afterwards with ffmpeg.
- **Music:** use the user's own file, or generate it with the sound generator above. Never
  invent a download link.
- **Length of captions:** keep text short; it wraps at ~84% of the width but long
  paragraphs read badly in video. Roughly 1 s per 3 words minimum on screen.
- **Speed:** text/image scenes render roughly in real time at 720p. For videos longer
  than ~2 minutes use `--preview` while iterating and keep the final render for last.
- Transitions shorten the total length (overlap), so total ≈ sum of durations − sum of transitions.
- `assets/example_storyboard.json` uses every scene type; `assets/example_sound_storyboard.json`
  adds generated music and sound effects (replace its `photo.jpg` paths with real images).
